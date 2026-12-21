#!/usr/bin/env bash
# Load the MOCK run into PostgreSQL and check it.   tests/mock/run_mock_db.sh MOCK_OUTDIR
# MOCK_OUTDIR is the folder a finished tests/mock/run_mock.sh wrote. Needs a database connection in the
# environment (PGHOST, PGPORT, PGDATABASE, PGUSER); for a private test server:  source db/start_test_db.sh FOLDER
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"; root="$(cd "$here/../.." && pwd)"; o="$(cd "${1:?give the mock output folder}" && pwd)"; id=MOCK2027_V01
P() { PGOPTIONS="-c client_min_messages=warning" psql -X -q -At -v ON_ERROR_STOP=1 "$@"; }
echo "== schema"; P -f "$root/db/schema.sql" >/dev/null; P -f "$root/db/schema.sql" >/dev/null     # twice: must be repeatable
P -c "DELETE FROM sample WHERE voyage_id = '$id'" >/dev/null                                   # start clean: remove an earlier mock load
echo "== before the lab: plan, samples, tracking"
python3 "$root/bin/db_load.py" --voyage-id $id --project-values "$o/s1_plan/${id}_project_values.tsv" --samples "$o/s2_samples.csv" \
    --tracking "$o/s3b_tracking/${id}_sample_tracking.csv"
P -c "SELECT * FROM v_voyage_status" | sed 's/^/   status: /'
echo "== after the lab: results, read files, accessions, WoRMS matches (loaded twice: must give the same result)"
for n in 1 2; do
  python3 "$root/bin/db_load.py" --voyage-id $id --lab-prefix "$o/s4_wilderlab" --seq-run-id 9001 \
      --sra-attributes "$o/inputs/MOCK_sra_attributes.tsv" --worms "$o/s6_taxa_worms.tsv"
done
P -c "SELECT * FROM v_voyage_status" | sed 's/^/   status: /'
echo "== a bad file must change nothing"
printf 'voyage_id,samp_name,wilderlab_uid,date_sent\n%s,MOCK2027-001,900002,\n' $id > "$o/bad_tracking.csv"      # UID already on the other sample
if python3 "$root/bin/db_load.py" --voyage-id $id --tracking "$o/bad_tracking.csv" 2>"$o/bad_tracking.log"; then echo "FAIL: duplicate UID was accepted"; exit 1; fi
grep -q "sample_wilderlab_uid_key" "$o/bad_tracking.log" && echo "   duplicate UID refused, as it should be"
echo "== checks"
P -c "\copy (SELECT * FROM v_sample_tracking WHERE voyage_id = '$id' ORDER BY samp_name) TO '$o/db_tracking.csv' WITH (FORMAT csv, HEADER true)"
P -c "\copy (SELECT * FROM v_worms_lookup ORDER BY 1) TO '$o/db_worms_lookup.tsv' WITH (FORMAT csv, HEADER true, DELIMITER E'\t')"
python3 - "$o" "$(P -c "SELECT sum(reads) FROM v_detection WHERE voyage_id = '$id' AND sample_type = 'sample'")" "$(P -c "SELECT count(*) FROM v_detection WHERE voyage_id = '$id' AND sample_type = 'sample'")" \
    "$(P -c "SELECT count(*) FROM library JOIN sample USING (sample_id) WHERE voyage_id = '$id' AND sra_accession IS NOT NULL")" <<'PY'
import sys, pandas as pd
o, reads, n, acc = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
lib = pd.read_csv(f"{o}/s4_wilderlab_library.csv"); nlib = len(lib); lib = lib[~lib.samp_name.str.contains("-C")]; occ = pd.read_csv(f"{o}/s7_dwc/occurrence.csv")
assert reads == lib.input_read_count.sum(), f"reads in database {reads} differ from reads in fastq files {lib.input_read_count.sum()}"
assert n == len(occ), f"detections in database {n} differ from occurrences in the Darwin Core archive {len(occ)}"
assert acc == nlib, "not every read file has its accession"
a = pd.read_csv(f"{o}/db_tracking.csv", dtype=str).fillna(""); b = pd.read_csv(f"{o}/s3b_tracking/MOCK2027_V01_sample_tracking.csv", dtype=str).fillna("")
for c in ("voyage_id", "samp_name", "filter_no", "wilderlab_uid", "eventDate", "date_sent"): assert list(a[c]) == list(b[c]), f"tracking column {c} differs"
assert (a.wilderlab_job_id == "999001").all()
w = pd.read_csv(f"{o}/db_worms_lookup.tsv", sep="\t", dtype=str); assert len(w) == 7
print(f"OK: database holds {n} detections in real samples and {reads} reads = Darwin Core archive and fastq files; {acc} read files with accessions; "
      f"tracking table and {len(w)} WoRMS matches exported back out")
PY
