#!/usr/bin/env bash
# The same MOCK run as run_mock.sh, but as one Nextflow pipeline (--entry full).
#   UPSTREAM=... FAIRE2DWC=... WILDERLAB_EXAMPLE=... tests/mock/run_mock_nextflow.sh OUTDIR [extra nextflow options]
# e.g. add  --ncbi_tables true   or   --worms_offline false  (default here is offline with a mock lookup table)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"; root="$(cd "$here/../.." && pwd)"
mkdir -p "${1:?give an output folder}"; out="$(cd "$1" && pwd)"; shift; in="$out/inputs"
: "${UPSTREAM:?}" "${FAIRE2DWC:?}" "${WILDERLAB_EXAMPLE:?}"
python3 "$here/make_mock_data.py" --wilderlab-example "$WILDERLAB_EXAMPLE" \
    --assay-values "$UPSTREAM/FAIRe-Galaxy/dev/faire_mapper_seames/project_values_WL.tsv" --outdir "$in"
python3 "$root/bin/plan_voyage.py" "$root/assets/voyage_plan_example.yaml" --registry "$root/assets/assay_registry_wilderlab.tsv" --outdir "$out/plan"
# before the lab: sample table (Nextflow), then tracking table and submission sheet (script)
printf 'id,sampler_type,sampler_record,track,filter_map,manual_samples\nMOCK2027_V01,quokka_log,%s,%s,%s,%s\n' \
    "$in/MOCK_quokka.log" "$in/MOCK_track.gpx" "$out/plan/MOCK2027_V01_filter_map.csv" "$in/MOCK_manual_samples.csv" > "$in/samplesheet_before_lab.csv"
(cd "$out" && nextflow run "$root/main.nf" --entry samples --input "$in/samplesheet_before_lab.csv" --outdir "$out/results" -work-dir "$out/work")
python3 "$root/bin/make_wilderlab_submission.py" --samples "$out/results/MOCK2027_V01/2_samples/MOCK2027_V01_samples.csv" \
    --uids "$out/plan/MOCK2027_V01_filter_map.csv" --plan "$root/assets/voyage_plan_example.yaml" \
    ${WILDERLAB_TEMPLATE:+--template "$WILDERLAB_TEMPLATE"} --outdir "$out/plan"
python3 - "$in" "$out/plan" <<'PY'
import sys, pandas as pd
d = sys.argv[1]
r = pd.read_csv(f"{d}/MOCK_library_sheet.csv", dtype=str)
pd.DataFrame({"accession": [f"SRR000000{i + 1}" for i in range(len(r))], "biosample_accession": ["SAMN0000000" + s[-1] for s in r.samp_name],
              "bioproject_accession": "PRJNA0000000", "filename": r.filename}).to_csv(f"{d}/MOCK_sra_attributes.tsv", sep="\t", index=False)
o = pd.read_excel(f"{d}/MOCK_wilderlab_results.xlsx", sheet_name="full", dtype=str)
t = o[["TaxID", "ScientificName"]].drop_duplicates("TaxID"); t = t[t.TaxID != "1"].reset_index(drop=True).iloc[:-2]
pd.DataFrame({"taxonID": t.TaxID, "AphiaID": [str(99900001 + i) for i in range(len(t))], "worms_name": t.ScientificName, "status": "accepted",
              "valid_AphiaID": "", "valid_name": "", "isMarine": "1"}).to_csv(f"{d}/MOCK_worms_lookup.tsv", sep="\t", index=False)
pd.DataFrame([{"id": "MOCK2027_V01", "sampler_type": "quokka_log", "sampler_record": f"{d}/MOCK_quokka.log", "track": f"{d}/MOCK_track.gpx",
               "filter_map": f"{sys.argv[2]}/MOCK2027_V01_filter_map.csv", "manual_samples": f"{d}/MOCK_manual_samples.csv", "project_values": f"{sys.argv[2]}/MOCK2027_V01_project_values.tsv",
               "sample_defaults": f"{sys.argv[2]}/MOCK2027_V01_sample_defaults.tsv", "lab_report": f"{d}/MOCK_wilderlab_results.xlsx",
               "sample_tracking": f"{sys.argv[2]}/MOCK2027_V01_sample_tracking.csv", "lab_archive": f"{d}/MOCK_wilderlab_archive", "seq_run_id": "9001",
               "sra_attributes": f"{d}/MOCK_sra_attributes.tsv", "worms_lookup": f"{d}/MOCK_worms_lookup.tsv"}]).to_csv(f"{d}/samplesheet.csv", index=False)
PY
cd "$out"
nextflow run "$root/main.nf" --entry full --input "$in/samplesheet.csv" --upstream "$UPSTREAM" --faire2dwc "$FAIRE2DWC" \
    --outdir "$out/results" --worms_offline true --bioproject PRJNA0000000 -work-dir "$out/work" "$@"
python3 - "$out" <<'PY'
import sys, zipfile, io, pandas as pd
o = sys.argv[1]; lib = pd.read_csv(f"{o}/results/MOCK2027_V01/4_lab_results/MOCK2027_V01_wilderlab_library.csv")
occ = pd.read_csv(f"{o}/results/MOCK2027_V01/7_darwin_core/occurrence.csv", dtype=str).fillna("")
lib = lib[~lib.samp_name.str.contains("-C")]            # the field control must not be an occurrence
assert occ.occurrenceID.is_unique and occ.organismQuantity.astype(float).sum() == lib.input_read_count.sum()
assert occ.associatedSequences.str.contains("SRR").all()
print(f"OK: {len(occ)} occurrences, {int(occ.organismQuantity.astype(float).sum())} reads = reads in fastq files, "
      f"{(occ.scientificNameID != '').sum()} with scientificNameID")
PY
