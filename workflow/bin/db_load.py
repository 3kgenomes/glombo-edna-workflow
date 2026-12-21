#!/usr/bin/env python3
"""Stage 8: load a voyage's files into the PostgreSQL database (schema: db/schema.sql).

Give whichever files exist so far; run it again as later stages finish. Loading the same file twice
changes nothing, and a newer file updates the rows it describes. Everything is loaded in one
transaction: if any check fails, nothing is changed.

  db_load.py --voyage-id ID [--project-values F] [--samples F] [--tracking F]
             [--lab-prefix P --seq-run-id R]      P_job.tsv, P_otu.csv and (if present) P_library.csv from Stage 4a
             [--sra-attributes F] [--worms F]

The connection comes from the usual PostgreSQL settings: environment variables PGHOST, PGPORT, PGDATABASE,
PGUSER (and ~/.pgpass for the password), or --dsn. Needs the psql program; no Python database driver.
With --sql-only the load script is written but not run.
"""
import argparse, hashlib, json, subprocess, sys, tempfile
from pathlib import Path
import pandas as pd

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--voyage-id", required=True); ap.add_argument("--project-values"); ap.add_argument("--samples"); ap.add_argument("--tracking")
ap.add_argument("--lab-prefix"); ap.add_argument("--seq-run-id"); ap.add_argument("--sra-attributes"); ap.add_argument("--worms")
ap.add_argument("--dsn", help="e.g. postgresql://user@host:5432/edna"); ap.add_argument("--sql-only", metavar="DIR", help="write the load files here and stop")
a = ap.parse_args()
vid = a.voyage_id
work = Path(a.sql_only or tempfile.mkdtemp(prefix="edna_db_load_")); work.mkdir(parents=True, exist_ok=True)
read = lambda f, **k: pd.read_csv(f, dtype=str, keep_default_na=False, **k)
q = lambda v: "'" + str(v).replace("'", "''") + "'"
nul = lambda col: f"NULLIF({col}, '')"
SQL, done = ["\\set ON_ERROR_STOP on", "BEGIN;", f"INSERT INTO voyage (voyage_id) VALUES ({q(vid)}) ON CONFLICT DO NOTHING;"], []

def stage(name, df):
    """Write df to a file and load it into a temporary table of text columns with the same names."""
    f = work / f"{name}.csv"; df.to_csv(f, index=False)
    cols = ", ".join(f'"{c}" text' for c in df.columns)
    SQL.append(f"CREATE TEMP TABLE t_{name} ({cols}) ON COMMIT DROP;")
    SQL.append(f"\\copy t_{name} FROM {q(f)} WITH (FORMAT csv, HEADER true, NULL '\\N-never-used')")      # empty cells stay empty text

if a.project_values:
    pv = read(a.project_values, sep="\t"); pv = pv[pv.value != ""]
    for c in ("assay",):
        if c not in pv.columns: pv[c] = ""
    stage("pv", pv[["term", "assay", "value"]])
    SQL += [f"DELETE FROM project_value WHERE voyage_id = {q(vid)};",
            f"INSERT INTO project_value SELECT {q(vid)}, term, assay, value FROM t_pv;",
            f"UPDATE voyage SET project_name = (SELECT value FROM t_pv WHERE term = 'project_name' AND assay = ''), "
            f"contact = (SELECT value FROM t_pv WHERE term = 'project_contact' AND assay = '') WHERE voyage_id = {q(vid)};"]
    done.append(f"{len(pv)} project values")

if a.samples:
    s = read(a.samples)
    own = {"samp_name", "filter_no", "sampling_start_utc", "sampling_end_utc", "decimalLatitude", "decimalLongitude", "coordinateUncertaintyInMeters",
           "footprintWKT", "samp_size", "samp_size_unit", "qc_flags", "source_record", "sample_type"}
    for c in own:
        if c not in s.columns: s[c] = ""
    s["extra"] = [json.dumps({k: v for k, v in r.items() if k not in own and v != ""}) for r in s.to_dict("records")]
    stage("s", s[sorted(own) + ["extra"]])
    SQL.append(f"""INSERT INTO sample (voyage_id, samp_name, sample_type, entry_source, filter_no, sampling_start, sampling_end, decimal_latitude,
        decimal_longitude, coordinate_uncertainty_m, footprint_wkt, samp_size, samp_size_unit, qc_flags, extra)
    SELECT {q(vid)}, samp_name, COALESCE({nul('sample_type')}, 'sample'), COALESCE({nul('source_record')}, 'manual'), {nul('filter_no')}::numeric::int,
        {nul('sampling_start_utc')}::timestamptz, {nul('sampling_end_utc')}::timestamptz, {nul('"decimalLatitude"')}::float8, {nul('"decimalLongitude"')}::float8,
        {nul('"coordinateUncertaintyInMeters"')}::float8, {nul('"footprintWKT"')}, {nul('samp_size')}::float8, {nul('samp_size_unit')}, qc_flags, extra::jsonb
    FROM t_s
    ON CONFLICT (voyage_id, samp_name) DO UPDATE SET (sample_type, entry_source, filter_no, sampling_start, sampling_end, decimal_latitude,
        decimal_longitude, coordinate_uncertainty_m, footprint_wkt, samp_size, samp_size_unit, qc_flags, extra)
      = (EXCLUDED.sample_type, EXCLUDED.entry_source, EXCLUDED.filter_no, EXCLUDED.sampling_start, EXCLUDED.sampling_end, EXCLUDED.decimal_latitude,
        EXCLUDED.decimal_longitude, EXCLUDED.coordinate_uncertainty_m, EXCLUDED.footprint_wkt, EXCLUDED.samp_size, EXCLUDED.samp_size_unit, EXCLUDED.qc_flags, EXCLUDED.extra);""")
    done.append(f"{len(s)} samples")

def must_all_match(tmp, what):       # stop the whole load if a file names a sample the database does not have
    SQL.append(f"""DO $$ DECLARE missing text; BEGIN
      SELECT string_agg(DISTINCT t.samp_name, ', ') INTO missing FROM {tmp} t
        LEFT JOIN sample s ON s.voyage_id = {q(vid)} AND s.samp_name = t.samp_name WHERE s.sample_id IS NULL;
      IF missing IS NOT NULL THEN RAISE EXCEPTION '{what}: samples not in the database for voyage {vid}: %', missing; END IF; END $$;""")

if a.tracking:
    t = read(a.tracking); t = t[t.voyage_id == vid] if "voyage_id" in t.columns else t
    if t.empty: sys.exit(f"ERROR: tracking table has no rows for voyage {vid}")
    if "date_sent" not in t.columns: t["date_sent"] = ""
    stage("trk", t[["samp_name", "wilderlab_uid", "date_sent"]]); must_all_match("t_trk", "tracking table")
    SQL.append(f"""UPDATE sample s SET wilderlab_uid = {nul('t.wilderlab_uid')}, date_sent = COALESCE({nul('t.date_sent')}::date, s.date_sent)
      FROM t_trk t WHERE s.voyage_id = {q(vid)} AND s.samp_name = t.samp_name
        AND (s.wilderlab_uid, s.date_sent) IS DISTINCT FROM ({nul('t.wilderlab_uid')}, COALESCE({nul('t.date_sent')}::date, s.date_sent));""")
    done.append(f"{len(t)} tracking rows")

job_id = None
if a.lab_prefix:
    job = dict(read(f"{a.lab_prefix}_job.tsv", sep="\t").values)
    job_id = job.get("JobID", "").strip()
    if not job_id: sys.exit("ERROR: the lab job file has no JobID")
    SQL.append(f"""INSERT INTO lab_job (lab_job_id, submission_date, seq_run_id, details)
      VALUES ({q(job_id)}, NULLIF({q(job.get('SubmissionDate', ''))}, '')::date, NULLIF({q(a.seq_run_id or '')}, ''), {q(json.dumps(job))}::jsonb)
      ON CONFLICT (lab_job_id) DO UPDATE SET (submission_date, seq_run_id, details, loaded_at)
        = (EXCLUDED.submission_date, COALESCE(EXCLUDED.seq_run_id, lab_job.seq_run_id), EXCLUDED.details, now());""")
    otu = read(f"{a.lab_prefix}_otu.csv")
    desc = [c for c in ["Sequence", "Target", "ScientificName", "Rank", "TaxID", "CommonName", "Group"] if c in otu.columns]
    known = set(desc) | {"SeqID", "Domain", "Kingdom", "Phylum", "Class", "Order", "Family", "Genus", "AssignmentMethod", "PercentIdentity",
                         "PercentQueryCover", "ConfidenceScore", "ReferenceAccession", "ReferenceDB"}
    samp_cols = [c for c in otu.columns if c not in known]
    otu["seq_md5"] = [hashlib.md5(x.upper().encode()).hexdigest() for x in otu.Sequence]
    if otu.duplicated(["Target", "seq_md5"]).any(): sys.exit("ERROR: the same sequence appears twice for one assay in the results table")
    for c in ("ScientificName", "Rank", "TaxID", "CommonName", "Group"):
        if c not in otu.columns: otu[c] = ""
    stage("asv", otu[["Target", "seq_md5", "Sequence", "ScientificName", "Rank", "TaxID", "CommonName", "Group"]])
    long = otu.melt(id_vars=["Target", "seq_md5"], value_vars=samp_cols, var_name="samp_name", value_name="reads")
    long = long[pd.to_numeric(long.reads) > 0]
    stage("rc", long); must_all_match("t_rc", "results table")
    SQL += ["""INSERT INTO asv (assay, seq_md5, sequence) SELECT "Target", seq_md5, "Sequence" FROM t_asv ON CONFLICT (assay, seq_md5) DO NOTHING;""",
            f"""INSERT INTO identification SELECT a.asv_id, {q(job_id)}, {nul('t."ScientificName"')}, {nul('t."Rank"')}, {nul('t."TaxID"')}, {nul('t."CommonName"')}, {nul('t."Group"')}
      FROM t_asv t JOIN asv a ON a.assay = t."Target" AND a.seq_md5 = t.seq_md5
      ON CONFLICT (asv_id, lab_job_id) DO UPDATE SET (scientific_name, taxon_rank, ncbi_taxid, common_name, taxon_group)
        = (EXCLUDED.scientific_name, EXCLUDED.taxon_rank, EXCLUDED.ncbi_taxid, EXCLUDED.common_name, EXCLUDED.taxon_group);""",
            f"""DELETE FROM read_count r USING sample s WHERE r.sample_id = s.sample_id AND s.voyage_id = {q(vid)} AND r.lab_job_id = {q(job_id)};""",
            f"""INSERT INTO read_count SELECT s.sample_id, a.asv_id, {q(job_id)}, t.reads::int
      FROM t_rc t JOIN sample s ON s.voyage_id = {q(vid)} AND s.samp_name = t.samp_name JOIN asv a ON a.assay = t."Target" AND a.seq_md5 = t.seq_md5;""",
            f"""INSERT INTO sample_lab_job SELECT DISTINCT s.sample_id, {q(job_id)} FROM t_rc t JOIN sample s ON s.voyage_id = {q(vid)} AND s.samp_name = t.samp_name
      ON CONFLICT DO NOTHING;"""]
    done.append(f"job {job_id}: {len(otu)} sequences, {len(long)} read counts")
    libf = Path(f"{a.lab_prefix}_library.csv")
    if libf.exists():
        lib = read(libf)
        for c in ("checksum_filename", "input_read_count", "output_read_count"):
            if c not in lib.columns: lib[c] = ""
        stage("lib", lib); must_all_match("t_lib", "library sheet")
        SQL.append(f"""INSERT INTO library (lib_id, sample_id, lab_job_id, assay, seq_run_id, filename, checksum_md5, input_read_count, output_read_count)
      SELECT t.lib_id, s.sample_id, {q(job_id)}, t.assay_name, t.seq_run_id, t.filename, {nul('t.checksum_filename')}, {nul('t.input_read_count')}::bigint, {nul('t.output_read_count')}::bigint
      FROM t_lib t JOIN sample s ON s.voyage_id = {q(vid)} AND s.samp_name = t.samp_name
      ON CONFLICT (lib_id) DO UPDATE SET (sample_id, lab_job_id, assay, seq_run_id, filename, checksum_md5, input_read_count, output_read_count)
        = (EXCLUDED.sample_id, EXCLUDED.lab_job_id, EXCLUDED.assay, EXCLUDED.seq_run_id, EXCLUDED.filename, EXCLUDED.checksum_md5, EXCLUDED.input_read_count, EXCLUDED.output_read_count);""")
        done.append(f"{len(lib)} read files")

if a.sra_attributes:
    x = read(a.sra_attributes, sep="\t")
    for c in ("biosample_accession", "bioproject_accession"):
        if c not in x.columns: x[c] = ""
    stage("sra", x[["filename", "accession", "biosample_accession", "bioproject_accession"]])
    SQL += [f"""DO $$ DECLARE missing text; BEGIN
      SELECT string_agg(t.filename, ', ') INTO missing FROM t_sra t LEFT JOIN library l USING (filename) WHERE l.lib_id IS NULL;
      IF missing IS NOT NULL THEN RAISE EXCEPTION 'accession table: read files not in the database: %', missing; END IF; END $$;""",
            f"""UPDATE library l SET sra_accession = {nul('t.accession')}, biosample_accession = {nul('t.biosample_accession')}, bioproject_accession = {nul('t.bioproject_accession')}
      FROM t_sra t WHERE l.filename = t.filename;""",
            f"""INSERT INTO publication (voyage_id, target, identifier) SELECT DISTINCT {q(vid)}, 'NCBI', bioproject_accession FROM t_sra WHERE bioproject_accession <> ''
      ON CONFLICT DO NOTHING;"""]
    done.append(f"{len(x)} accessions")

if a.worms:
    w = read(a.worms, sep="\t"); w = w[w.taxonID != ""].drop_duplicates("taxonID")
    cols = ["taxonID", "scientificName", "taxonRank", "AphiaID", "worms_name", "status", "valid_AphiaID", "valid_name", "isMarine", "match_method", "flag"]
    for c in cols:
        if c not in w.columns: w[c] = ""
    stage("w", w[cols])
    SQL.append("INSERT INTO taxon_worms (ncbi_taxid, scientific_name, taxon_rank, aphia_id, worms_name, status, valid_aphia_id, valid_name, is_marine, match_method, flag)\n      SELECT "
               + ", ".join(nul(f'"{c}"') if c != "taxonID" else '"taxonID"' for c in cols) + """ FROM t_w
      ON CONFLICT (ncbi_taxid) DO UPDATE SET (scientific_name, taxon_rank, aphia_id, worms_name, status, valid_aphia_id, valid_name, is_marine, match_method, flag, updated_at)
        = (EXCLUDED.scientific_name, EXCLUDED.taxon_rank, EXCLUDED.aphia_id, EXCLUDED.worms_name, EXCLUDED.status, EXCLUDED.valid_aphia_id, EXCLUDED.valid_name,
           EXCLUDED.is_marine, EXCLUDED.match_method, EXCLUDED.flag, now())
        WHERE NOT taxon_worms.reviewed;""")
    done.append(f"{len(w)} taxon matches")

SQL.append("COMMIT;")
script = work / "load.sql"; script.write_text("\n".join(SQL) + "\n")
if a.sql_only: print(f"load script written to {script} (not run)", file=sys.stderr); sys.exit(0)
r = subprocess.run(["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1"] + ([a.dsn] if a.dsn else []) + ["-f", str(script)], capture_output=True, text=True)
if r.returncode:
    sys.exit("ERROR: nothing was loaded. The database said:\n" + (r.stderr.strip() or r.stdout.strip()))
print(f"{vid} loaded: " + "; ".join(done), file=sys.stderr)
