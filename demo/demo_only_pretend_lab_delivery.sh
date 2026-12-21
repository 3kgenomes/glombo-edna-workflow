#!/usr/bin/env bash
# DEMO ONLY. Not a step of the workflow.
# Plays the part of Wilderlab: puts a results report and the FASTQ archive into received_from_lab/,
# as if the lab had sent them. In real use Wilderlab sends both and this script is never run.
#   bash demo_only_pretend_lab_delivery.sh          (after step 3b)
# The report is SYNTHETIC: built from the reads in the archive and the submission sheet from step 3b.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; source "$HERE/demo_settings.sh"
out="$(cd "$OUT" && pwd)"; [ -s "$out/prep/vars.sh" ] || { echo "ERROR: run 'bash run_demo.sh check' first"; exit 1; }
source "$out/prep/vars.sh"
sheet="$out/s3b_tracking/${id}_Wilderlab_SampleSubmission.xlsx"
[ -e "$sheet" ] || { echo "ERROR: no submission sheet yet: run steps 1, 2, 3 and 3b first"; exit 1; }
for f in "$ARCHIVE" "$WILDERLAB_EXAMPLE"; do [ -e "$f" ] || { echo "ERROR: not found: $f"; exit 1; }; done
echo "== DEMO ONLY: playing the lab. Submission sheet received: $(basename "$sheet")"
mkdir -p "$RECEIVED" "$out/demo_only_lab"; rm -f "$RECEIVED"/*.xlsx "$RECEIVED"/*.zip
python3 "$HERE/make_wilderlab_report.py" --archive "$ARCHIVE" --taxonomy-ref "$WILDERLAB_EXAMPLE" --job-id 615159 --assays "$ASSAYS" \
    --submission "$sheet" --submission-date "$DATE_SENT" --out-dir "$out/demo_only_lab" | grep -v "^  read \|^Wrote "
cp "$out/demo_only_lab/SYNTHETIC_DEMO_Wilderlab_results_job615159.xlsx" "$RECEIVED/"
cp "$ARCHIVE" "$RECEIVED/"; chmod u+w "$RECEIVED"/*
echo "== the lab has 'sent' two files to $RECEIVED/:"; ls "$RECEIVED" | grep -v "^PUT_" | sed 's/^/   /'
