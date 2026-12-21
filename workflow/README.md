# eDNA publication workflow — Stages 2 (samples) and 3 (FAIRe workbook)

Turns a sampler record plus a vessel track into one standardised sample table, the input for the
FAIRe `sampleMetadata` sheet.

## Run without Nextflow (quickest test)
    python3 bin/standardise_samples.py --sample-log IN2026_T02_sample_log.csv \
        --track IN2026_T02_uwy_data.csv --out IN2026_T02_samples_standardised.csv

    python3 bin/standardise_samples.py --quokka-log edna_sampler_log_example.log \
        --filter-map filter_map.csv --track VoyageLog.csv --out samples.csv

    python3 tests/test_stage2.py

## Run with Nextflow
    nextflow run main.nf --entry samples --input samplesheet.csv
    nextflow run main.nf --entry faire   --input samplesheet.csv --upstream /path/upstream
    nextflow run main.nf --entry full    --input samplesheet.csv --upstream /path/upstream --faire2dwc /path/faire2dwc

`samples` = Stage 2; `faire` = Stages 2-3 (before the lab); `full` = Stages 2-7 (to the Darwin Core archive).
The samplesheet has one row per voyage; its columns are listed at the top of `main.nf`. Options: `--ncbi_tables true`
(also write BioSample and SRA tables), `--worms_offline true` (use only the `worms_lookup` table), `--bioproject PRJNA...`.
Results go to `--outdir` (default `results/<id>/`), in folders numbered by stage.
`tests/mock/run_mock_nextflow.sh OUTDIR` runs the mock dataset through `--entry full`.

## Inputs
| Input | Formats read |
|---|---|
| Sampler record | Quokka/eMuS `.log`; manual sample log CSV (`sample_no,start_time_utc,end_time_utc,date_utc`) |
| Vessel track | RV Investigator underway CSV; GPX with `<time>`; bridge voyage log CSV (degrees + decimal minutes); generic CSV with time/lat/lon. KML is refused: it has no timestamps. |
| Filter map (Quokka only) | CSV `filter_no,samp_name` linking each filter position to its tube ID |

## Output columns
FAIRe / Darwin Core terms: `samp_name, eventDate (start/end interval), decimalLatitude, decimalLongitude,
coordinateUncertaintyInMeters, geodeticDatum, footprintWKT, samp_size, samp_size_unit, samp_collect_device,
tot_depth_water_col, temp, salinity, georeferenceRemarks`.
Working columns: start/end times and positions, `track_distance_m`, Quokka filter/valve number, mean flow,
firmware, `qc_flags`.

## Rules
- Position = ship position at the time midpoint of filtration, interpolated along the track.
- Uncertainty = greatest distance from that midpoint to the track during filtration, plus 30 m.
- Quokka sampling interval = `Filtration Routine Start` to `Filtration Routine End`; volume = `Volume actually sampled`.
- Environmental values = nearest underway record to the midpoint; sensor no-data codes (-999.9) become blank.
- Nothing is silently dropped: every problem is written to `qc_flags`.

## qc_flags
`end_date_rolled_past_midnight`, `position_interpolated_across_<n>s_gap`, `no_position:...`,
`samp_name_placeholder:no_tube_id_for_filter`, `sampler_error=...`, `filtration_incomplete`,
`duration_<x>min_vs_target_<y>`, `volume_missing`, `filter_no_used_more_than_once`,
`start_earlier_than_previous_sample`.

# Upstream tools

The workflow calls each community tool from a checkout of its own GitHub repository, unchanged.
`assets/upstream_tools.tsv` lists the repositories, the commits tested and what each needs. Clone them into one folder:

    mkdir upstream && cd upstream
    for r in FAIR-eDNA/FAIRe_checklist FAIR-eDNA/FAIRe-Galaxy csiro/FAIRe-fier aomlomics/FAIRe2NCBI; do git clone https://github.com/$r; done

The FAIRe mapper exists only in FAIRe-Galaxy (`tools/faire_mapper`), so that repository is its original home.

# Stage 3 — FAIRe workbook, and Stage 4 — lab results

    python3 bin/build_faire_workbook.py --samples samples.csv --sample-defaults defaults.tsv \
        --project-values project_values.tsv --project-id ID --mapper-dir upstream/FAIRe-Galaxy/tools/faire_mapper \
        --fairefier-dir upstream/FAIRe-fier --checklist-dir upstream/FAIRe_checklist --outdir stage3
    # after the lab: add  --otu <prefix>_otu.csv --otu-run RUN_ID --library <prefix>_library.csv

| Script | Stage | What it does |
|---|---|---|
| `plan_voyage.py` | 1 | voyage plan (YAML) + assay registry -> project values, sample defaults, filter map, plan check |
| `standardise_samples.py` | 2 | Quokka log or sample log + vessel track -> sample table |
| `build_faire_workbook.py` | 3, 4b | FAIRe mapper writes the workbook (with lab results when given); FAIRe-fier checks it. Exit 0 valid, 2 errors found |
| `make_wilderlab_submission.py` | 3b | sample tracking table (sample name <-> Wilderlab kit/UID barcode) and Wilderlab's filter submission sheet, filled in |
| `wilderlab_report_to_tables.py` | 4a | Wilderlab report -> OTU table keyed by our sample names, matched by UID through the tracking table; Wilderlab's own controls are set aside |
| `wilderlab_archive_to_library.py` | 4a | Wilderlab FASTQ archive (folder or zip) -> library sheet: read file, checksum and read counts per sample and assay |
| `run_faire2ncbi.py` | 5a | runs the original FAIRe2NCBI unattended, answering its questions from `assets/ncbi_answer_rules.yaml` |
| `update_FAIRe_associatedSequences.py` (upstream, FAIRe2NCBI) | 5c | writes SRA, BioSample and BioProject links into the workbook |
| `match_worms.py` | 6 | NCBI taxon ID -> AphiaID via WoRMS, with a review table |
| `prepare_for_faire2dwc.py` | 7a | renames result tables to what FAIRe2DwC expects, makes seq_id unique across assays, adds scientificNameID |
| FAIRe2DwC with `--mapping-dir assets/faire2dwc_mapping_glombo` | 7b | Darwin Core archive |
| `check_obis_ready.py` | 7c | checks the archive against OBIS requirements before it goes into the IPT |

Inputs for Stage 3: `--project-values` is a TSV `term,value,assay` (blank assay = whole project;
`bin/project_values_from_workbook.py` extracts one from an existing workbook); `--sample-defaults` is a TSV
`term,value` of sample-level values shared by every sample. The library sheet has the columns
`lib_id,samp_name,assay_name,seq_run_id,filename,checksum_filename[,input_read_count]`.

Samples with blocking QC flags stop Stage 3 unless `--allow-flagged`.

# Stage 1 — voyage plan

Copy `assets/voyage_plan_example.yaml`, fill it in before departure, and run:

    python3 bin/plan_voyage.py my_plan.yaml --registry assets/assay_registry_wilderlab.tsv --outdir plan

It writes the three input files later stages need and `<id>_plan_check.txt`, which lists anything missing.
The filter map gives the sample name for each Quokka filter position; print labels from it.

`assets/assay_registry_wilderlab.tsv` holds the FAIRe values for each Wilderlab assay. It was built with
`bin/build_assay_registry.py` from Wilderlab's assay details workbook plus the curated SEA-MES values in FAIRe-Galaxy.
Nine assays are fully described (WV RV CI BU BE UM HD BX GD); the other 18 have primers only and need
target_gene and pcr_cond added before use. Rebuild it when Wilderlab changes an assay.

# Hand-entered samples and field controls

Samples that did not go through the Quokka (a field control filtered by hand, a Niskin bottle sample) are typed
into one small table and added in Stage 2 with `--manual-samples` (Nextflow samplesheet column `manual_samples`).
Copy `assets/manual_samples_example.csv`. Columns:

| Column | Needed | Meaning |
|---|---|---|
| `samp_name` | yes | sample name, unique in the voyage |
| `sample_type` | yes | `sample`, `field negative control` or `positive control` |
| `sampling_start_utc` | yes | `YYYY-MM-DDTHH:MM:SSZ` |
| `sampling_end_utc`, `samp_size`, `samp_size_unit` | no | end time (default = start), volume, unit (default mL) |
| `wilderlab_uid` | no | the kit/UID barcode; can be given here instead of in the `--uids` file |
| `decimalLatitude`, `decimalLongitude` | no | only for a `sample` whose position you know; otherwise it is taken from the vessel track |
| `samp_collect_device`, `notes` | no | e.g. syringe, Niskin bottle; free text |

Rows can be added at any time; rerun from Stage 2. A control gets no position. In the FAIRe workbook it is
written as `samp_category = negative control`, `neg_cont_type = field negative`, with place and environment
terms set to `not applicable: control sample`, and the project's `neg_cont_0_1` is set to 1. On the Wilderlab
sheet its environment type is `Control`. Its reads are kept in the FAIRe workbook and the database, but
FAIRe2DwC leaves controls out of the Darwin Core archive, so they are not published as occurrences.

# Stage 5 — notes from the NCBI portal test

The BioSample and SRA tables written by `run_faire2ncbi.py` were uploaded to a draft submission in the NCBI Submission
Portal (never submitted) and accepted. The portal refuses a made-up BioProject accession and collection dates in the
future, so mock tables need those two things changed before they can be tried there. For samples not yet registered
the SRA table links read files to samples by `sample_name`; once BioSample accessions exist, pass them with
`--accessions` and the table carries `biosample_accession` instead.

# Stage 3b — sample tracking and the Wilderlab submission sheet

Wilderlab reports results under the **kit/UID barcode number** of each filter, not under our sample names.
So before the filters are posted, every sample name must be tied to its UID and that record kept.

1. Type each filter's UID into the `wilderlab_uid` column of the filter map from Stage 1
   (or list them under `filters: wilderlab_uids:` in the plan before running Stage 1).
2. Run:

    python3 bin/make_wilderlab_submission.py --samples samples.csv --uids plan/<id>_filter_map.csv --plan my_plan.yaml \
        --template Wilderlab_SampleSubmissionTemplate.xlsx --register sample_tracking_all_voyages.csv \
        --date-sent 2027-01-20 --outdir tracking

It writes `<id>_sample_tracking.csv` (keep it: Stage 4 cannot read the results without it) and
`<id>_Wilderlab_SampleSubmission.xlsx`, Wilderlab's own filter template filled in, to upload at
wilderlab.co/submit-samples. Our sample name goes in the `Reference` column and the voyage ID in `Site ID`.
`--register` adds the rows to one running table for all voyages and stops if a UID was already used.
The run stops if a UID is missing, repeated, or not a 5 or 6 digit number.

# Stage 4a — reading what Wilderlab sends back

    python3 bin/wilderlab_report_to_tables.py Results.xlsx --tracking tracking/<id>_sample_tracking.csv --prefix lab/<id>_wilderlab
    python3 bin/wilderlab_archive_to_library.py WLM000000_000000.zip --tracking tracking/<id>_sample_tracking.csv --prefix lab/<id>_wilderlab

The first renames each UID column of the report to our sample name. The second reads the FASTQ archive
(`Sample_metadata.csv`, `QAQC.csv`, `FASTQ/`) into the library sheet. Columns for Wilderlab's own controls
(e.g. UID 100000) go to separate `_lab_controls` files. A UID that is neither ours nor a control stops the
run; if a job is shared with another voyage add `--allow-other-uids`. In the Nextflow samplesheet these
inputs are the columns `sample_tracking`, `lab_report` and `lab_archive`.

# Stage 8 — database (PostgreSQL)

`db/schema.sql` creates the tables; `bin/db_load.py` loads a voyage's files into them. Load whatever exists so
far and run it again as later stages finish: loading a file twice changes nothing, and each load is all-or-nothing.

    psql -f db/schema.sql
    python3 bin/db_load.py --voyage-id ID --project-values plan/ID_project_values.tsv --samples samples.csv \
        --tracking tracking/ID_sample_tracking.csv                                   # before the lab
    python3 bin/db_load.py --voyage-id ID --lab-prefix lab/ID_wilderlab --seq-run-id RUN \
        --sra-attributes accessions.tsv --worms taxa_worms.tsv                         # after the lab

| Table | One row per | Filled from |
|---|---|---|
| `voyage`, `project_value` | voyage; FAIRe project or assay value | Stage 1 project values |
| `sample` | filter: name, type, Quokka position, Wilderlab UID, time, position, volume, date sent | Stage 2 sample table, Stage 3b tracking |
| `lab_job`, `sample_lab_job` | lab job; sample in a job | Stage 4a job details |
| `library` | read file, with checksum, read counts and (later) NCBI accessions | Stage 4a library sheet, Stage 5 accessions |
| `asv`, `identification`, `read_count` | distinct sequence per assay; the lab's name for it in a job; reads per sample | Stage 4a results table |
| `taxon_worms` | NCBI taxon with its WoRMS match (shared by all voyages; `reviewed` rows are never overwritten) | Stage 6 |
| `publication` | published identifier (BioProject, OBIS dataset) | Stage 5 accessions; by hand |

Views: `v_sample_tracking` (the Stage 3b tracking table, for all voyages), `v_worms_lookup` (the table
`match_worms.py --lookup-table` takes), `v_voyage_status` (how far each voyage has got), `v_detection`
(one row per sequence found in a sample, with names and WoRMS IDs).

The connection is taken from the standard PostgreSQL settings (`PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`).
To try it without a database server of your own: `source db/start_test_db.sh FOLDER` starts a private test
server in a folder you own, then `tests/mock/run_mock_db.sh MOCK_OUTDIR` loads a finished mock run and checks it.
A test server like that is for testing only: it is not backed up and stops when the machine restarts.

# Demo front end

`app/edna_app.py` is a small web app on top of the database, for demonstration: one user, no logins. It needs only
standard Python and `psql`. Screens: voyages and how far each has got; samples with a map; scanning kit barcodes
against samples (a USB scanner works as a keyboard); adding a hand-entered sample or control; lab results, read
files, accessions and publications. What is entered can be downloaded in the layouts the pipeline reads.

    source db/start_test_db.sh FOLDER            # database running, schema loaded (tests/mock/run_mock_db.sh does both)
    psql -f app/demo_data.sql                    # optional: a fictional voyage with six samples waiting for barcodes
    python3 app/edna_app.py --port 8050

It listens on its own machine only. From a laptop, open a tunnel in a new terminal and browse to http://localhost:8050 :

    ssh -L 8050:localhost:8050 USER@MACHINE_THE_APP_RUNS_ON

The map is a plain position chart drawn in the page (no map tiles, no internet needed). Not for real use: no accounts, no permissions, no backups.

# Mock end-to-end test

`tests/mock/run_mock.sh OUTDIR` makes a 2-sample, 2-assay MOCK dataset (Quokka log, GPX track, Wilderlab-style
report, single-end fastq files) and runs every stage on it, then checks that the reads in the Darwin Core
archive equal the reads in the fastq files. Mock accessions and mock AphiaIDs (999...) are invented: never submit
the mock outputs. Not exercised by the mock run unless switched on: FAIRe2NCBI tables (`RUN_NCBI=1`, needs
pandas 2.2 and rapidfuzz) and the live WoRMS lookup (`WORMS_ONLINE=1`). Actual submission to NCBI and upload to
an IPT are not built yet.
