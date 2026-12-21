-- eDNA publication workflow: database schema (PostgreSQL 13 or newer). Safe to run again: it only creates what is missing.
-- One row per real thing: a voyage, a sample (filter), a lab job, a read file, a sequence. FAIRe terms that the
-- workflow does not need as their own column are kept as term/value rows or in a JSON column, so a new FAIRe
-- version does not need a schema change.

CREATE TABLE IF NOT EXISTS voyage (
    voyage_id      text PRIMARY KEY CHECK (voyage_id ~ '^[A-Za-z0-9_-]+$'),
    project_name   text,
    contact        text,
    notes          text,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now()
);

-- FAIRe project-level and assay-level values for a voyage (assay = '' for project-level terms)
CREATE TABLE IF NOT EXISTS project_value (
    voyage_id  text NOT NULL REFERENCES voyage ON DELETE CASCADE,
    term       text NOT NULL,
    assay      text NOT NULL DEFAULT '',
    value      text NOT NULL,
    PRIMARY KEY (voyage_id, term, assay)
);

-- One row per filter. Filled in steps: planned -> sampled (time, position) -> barcode scanned -> sent -> results.
CREATE TABLE IF NOT EXISTS sample (
    sample_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    voyage_id      text NOT NULL REFERENCES voyage,
    samp_name      text NOT NULL,
    sample_type    text NOT NULL DEFAULT 'sample'
                   CHECK (sample_type IN ('sample', 'field negative control', 'extraction negative control',
                                          'PCR negative control', 'positive control')),
    entry_source   text NOT NULL DEFAULT 'manual',          -- quokka_log | sample_log | manual | scan
    filter_no      integer,                                 -- Quokka filter position
    wilderlab_uid  text UNIQUE CHECK (wilderlab_uid ~ '^[0-9]{5,6}$'),   -- kit/filter barcode; the key the lab reports under
    sampling_start timestamptz,
    sampling_end   timestamptz,
    decimal_latitude   double precision CHECK (decimal_latitude BETWEEN -90 AND 90),
    decimal_longitude  double precision CHECK (decimal_longitude BETWEEN -180 AND 180),
    coordinate_uncertainty_m double precision,
    footprint_wkt  text,
    samp_size      double precision,
    samp_size_unit text,
    qc_flags       text NOT NULL DEFAULT '',
    date_sent      date,                                    -- posted to the lab
    extra          jsonb NOT NULL DEFAULT '{}',             -- every other column of the sample table, by name
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (voyage_id, samp_name),
    CHECK (sampling_end IS NULL OR sampling_start IS NULL OR sampling_end >= sampling_start)
);

CREATE TABLE IF NOT EXISTS lab_job (
    lab_job_id      text PRIMARY KEY,                       -- the lab's job number, e.g. Wilderlab JobID
    lab             text NOT NULL DEFAULT 'Wilderlab',
    submission_date date,
    seq_run_id      text,
    details         jsonb NOT NULL DEFAULT '{}',            -- the job block of the report, as received
    loaded_at       timestamptz NOT NULL DEFAULT now()
);

-- which samples were in which lab job (a job can hold several voyages; a sample can be re-run in a later job)
CREATE TABLE IF NOT EXISTS sample_lab_job (
    sample_id   bigint NOT NULL REFERENCES sample ON DELETE CASCADE,
    lab_job_id  text NOT NULL REFERENCES lab_job ON DELETE CASCADE,
    PRIMARY KEY (sample_id, lab_job_id)
);

-- One row per read file (FASTQ). Accessions are added after the NCBI submission.
CREATE TABLE IF NOT EXISTS library (
    lib_id              text PRIMARY KEY,
    sample_id           bigint NOT NULL REFERENCES sample ON DELETE CASCADE,
    lab_job_id          text REFERENCES lab_job,
    assay               text NOT NULL,
    seq_run_id          text NOT NULL,
    filename            text NOT NULL UNIQUE,
    checksum_md5        text CHECK (checksum_md5 ~ '^[0-9a-f]{32}$'),
    input_read_count    bigint,
    output_read_count   bigint,
    sra_accession       text,
    biosample_accession text,
    bioproject_accession text
);

-- One row per distinct sequence per assay, shared by all voyages, so the same ASV can be followed over time.
CREATE TABLE IF NOT EXISTS asv (
    asv_id     bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    assay      text NOT NULL,
    seq_md5    text NOT NULL CHECK (seq_md5 ~ '^[0-9a-f]{32}$'),
    sequence   text NOT NULL,
    UNIQUE (assay, seq_md5)
);

-- The lab's identification of a sequence, kept per job because names change as reference databases grow.
CREATE TABLE IF NOT EXISTS identification (
    asv_id          bigint NOT NULL REFERENCES asv,
    lab_job_id      text NOT NULL REFERENCES lab_job ON DELETE CASCADE,
    scientific_name text,
    taxon_rank      text,
    ncbi_taxid      text,
    common_name     text,
    taxon_group     text,
    PRIMARY KEY (asv_id, lab_job_id)
);

CREATE TABLE IF NOT EXISTS read_count (
    sample_id   bigint NOT NULL REFERENCES sample ON DELETE CASCADE,
    asv_id      bigint NOT NULL REFERENCES asv,
    lab_job_id  text NOT NULL REFERENCES lab_job ON DELETE CASCADE,
    reads       integer NOT NULL CHECK (reads > 0),
    PRIMARY KEY (sample_id, asv_id, lab_job_id)
);
CREATE INDEX IF NOT EXISTS read_count_asv ON read_count (asv_id);

-- NCBI taxon -> WoRMS match, shared by all voyages. A row marked reviewed is never overwritten by the loader.
CREATE TABLE IF NOT EXISTS taxon_worms (
    ncbi_taxid      text PRIMARY KEY,
    scientific_name text,
    taxon_rank      text,
    aphia_id        text,
    worms_name      text,
    status          text,
    valid_aphia_id  text,
    valid_name      text,
    is_marine       text,
    match_method    text,
    flag            text,
    reviewed        boolean NOT NULL DEFAULT false,
    updated_at      timestamptz NOT NULL DEFAULT now()
);

-- What has been published where (NCBI BioProject, OBIS dataset ...)
CREATE TABLE IF NOT EXISTS publication (
    voyage_id   text NOT NULL REFERENCES voyage ON DELETE CASCADE,
    target      text NOT NULL,                              -- NCBI | OBIS | other
    identifier  text NOT NULL,                              -- accession, DOI or dataset key
    published   date,
    notes       text,
    PRIMARY KEY (voyage_id, target, identifier)
);

CREATE OR REPLACE FUNCTION touch_updated_at() RETURNS trigger LANGUAGE plpgsql AS
$$ BEGIN NEW.updated_at := now(); RETURN NEW; END $$;
DROP TRIGGER IF EXISTS sample_touch ON sample;
CREATE TRIGGER sample_touch BEFORE UPDATE ON sample FOR EACH ROW EXECUTE FUNCTION touch_updated_at();
DROP TRIGGER IF EXISTS voyage_touch ON voyage;
CREATE TRIGGER voyage_touch BEFORE UPDATE ON voyage FOR EACH ROW EXECUTE FUNCTION touch_updated_at();

-- The sample tracking table of Stage 3b, in the layout wilderlab_report_to_tables.py reads
CREATE OR REPLACE VIEW v_sample_tracking AS
SELECT s.voyage_id, s.samp_name, s.filter_no, s.wilderlab_uid,
       to_char(s.sampling_start AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') || '/' ||
       to_char(s.sampling_end   AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') AS "eventDate",
       s.decimal_latitude AS "decimalLatitude", s.decimal_longitude AS "decimalLongitude",
       s.samp_size, s.samp_size_unit, s.qc_flags, s.date_sent,
       (SELECT string_agg(j.lab_job_id, ';' ORDER BY j.lab_job_id) FROM sample_lab_job j WHERE j.sample_id = s.sample_id) AS wilderlab_job_id,
       s.sample_type                                  -- new columns go at the end so the view can be replaced in place
FROM sample s;

-- The lookup table match_worms.py takes with --lookup-table
CREATE OR REPLACE VIEW v_worms_lookup AS
SELECT ncbi_taxid AS "taxonID", aphia_id AS "AphiaID", worms_name, status, valid_aphia_id AS "valid_AphiaID", valid_name, is_marine AS "isMarine"
FROM taxon_worms WHERE aphia_id IS NOT NULL AND aphia_id <> '';

-- Where each voyage is up to
CREATE OR REPLACE VIEW v_voyage_status AS
SELECT v.voyage_id,
       count(s.sample_id)                                              AS samples,
       count(s.sample_id) FILTER (WHERE s.decimal_latitude IS NOT NULL) AS with_position,
       count(s.sample_id) FILTER (WHERE s.wilderlab_uid IS NOT NULL)    AS with_lab_barcode,
       count(s.sample_id) FILTER (WHERE s.date_sent IS NOT NULL)        AS sent_to_lab,
       count(s.sample_id) FILTER (WHERE EXISTS (SELECT 1 FROM read_count r WHERE r.sample_id = s.sample_id)) AS with_results,
       (SELECT count(*) FROM library l JOIN sample x USING (sample_id) WHERE x.voyage_id = v.voyage_id) AS read_files,
       (SELECT count(*) FROM library l JOIN sample x USING (sample_id) WHERE x.voyage_id = v.voyage_id AND l.sra_accession IS NOT NULL) AS read_files_with_accession,
       (SELECT count(*) FROM publication p WHERE p.voyage_id = v.voyage_id) AS publications
FROM voyage v LEFT JOIN sample s USING (voyage_id) GROUP BY v.voyage_id;

-- One row per sequence detected in a sample, with the lab's name and the WoRMS match
CREATE OR REPLACE VIEW v_detection AS
SELECT s.voyage_id, s.samp_name, s.sample_type, s.sampling_start, s.decimal_latitude, s.decimal_longitude,
       a.assay, a.seq_md5, r.lab_job_id, r.reads, i.scientific_name, i.taxon_rank, i.ncbi_taxid, i.taxon_group,
       w.aphia_id, w.worms_name, w.status AS worms_status
FROM read_count r
JOIN sample s USING (sample_id) JOIN asv a USING (asv_id)
LEFT JOIN identification i ON i.asv_id = r.asv_id AND i.lab_job_id = r.lab_job_id
LEFT JOIN taxon_worms w ON w.ncbi_taxid = i.ncbi_taxid;
