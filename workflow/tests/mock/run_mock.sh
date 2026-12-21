#!/usr/bin/env bash
# End-to-end MOCK run: Quokka log + track -> FAIRe -> lab results -> accessions -> WoRMS IDs -> Darwin Core.
# Needs checkouts of the upstream tools (see assets/upstream_tools.tsv):
#   UPSTREAM=/path/with/FAIRe_checklist,FAIRe-Galaxy,FAIRe-fier,FAIRe2NCBI   FAIRE2DWC=/path/to/faire2dwc
#   WILDERLAB_EXAMPLE=/path/Wilder_lab_Example_Aquatic_Results.xlsx   tests/mock/run_mock.sh OUTDIR
# Set WILDERLAB_TEMPLATE=/path/Wilderlab_SampleSubmissionTemplate.xlsx (the FILTER template) to also fill the lab submission sheet.
# Set RUN_NCBI=1 to also run the original FAIRe2NCBI (needs pandas 2.2 and rapidfuzz).
# Set WORMS_ONLINE=1 to match taxa against the live WoRMS service instead of the mock lookup table.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"; bin="$here/../../bin"; assets="$here/../../assets"
mkdir -p "${1:?give an output folder}"; out="$(cd "$1" && pwd)"; in="$out/inputs"; id=MOCK2027_V01; mkdir -p "$out"
: "${UPSTREAM:?}" "${FAIRE2DWC:?}" "${WILDERLAB_EXAMPLE:?}"

echo "== 0. mock inputs"
python3 "$here/make_mock_data.py" --wilderlab-example "$WILDERLAB_EXAMPLE" \
    --assay-values "$UPSTREAM/FAIRe-Galaxy/dev/faire_mapper_seames/project_values_WL.tsv" --outdir "$in"
echo "== 1. voyage plan (project values, sample defaults, filter map)"
python3 "$bin/plan_voyage.py" "$assets/voyage_plan_example.yaml" --registry "$assets/assay_registry_wilderlab.tsv" --outdir "$out/s1_plan"
pv="$out/s1_plan/${id}_project_values.tsv"; sd="$out/s1_plan/${id}_sample_defaults.tsv"; fm="$out/s1_plan/${id}_filter_map.csv"
echo "== 2. sample table (Quokka log + track)"
python3 "$bin/standardise_samples.py" --quokka-log "$in/MOCK_quokka.log" --filter-map "$fm" \
    --manual-samples "$in/MOCK_manual_samples.csv" \
    --track "$in/MOCK_track.gpx" --deployment-id $id --out "$out/s2_samples.csv"
echo "== 3. FAIRe workbook before the lab (planning and sampling only)"
python3 "$bin/build_faire_workbook.py" --samples "$out/s2_samples.csv" --sample-defaults "$sd" \
    --project-values "$pv" --project-id $id --mapper-dir "$UPSTREAM/FAIRe-Galaxy/tools/faire_mapper" \
    --fairefier-dir "$UPSTREAM/FAIRe-fier" --checklist-dir "$UPSTREAM/FAIRe_checklist" --outdir "$out/s3_faire"
echo "== 3b. sample tracking (sample name <-> Wilderlab UID) and submission sheet"
python3 "$bin/make_wilderlab_submission.py" --samples "$out/s2_samples.csv" --uids "$fm" --plan "$assets/voyage_plan_example.yaml" \
    ${WILDERLAB_TEMPLATE:+--template "$WILDERLAB_TEMPLATE"} --register "$out/s3b_tracking/sample_tracking_all_voyages.csv" \
    --date-sent 2027-01-20 --outdir "$out/s3b_tracking"
trk="$out/s3b_tracking/${id}_sample_tracking.csv"
echo "== 4. lab results into the workbook (matched by Wilderlab UID)"
python3 "$bin/wilderlab_report_to_tables.py" "$in/MOCK_wilderlab_results.xlsx" --tracking "$trk" --prefix "$out/s4_wilderlab"
python3 "$bin/wilderlab_archive_to_library.py" "$in/MOCK_wilderlab_archive" --tracking "$trk" --expect-run 9001 --prefix "$out/s4_wilderlab"
python3 - "$out/s4_wilderlab_library.csv" "$in/MOCK_library_sheet.csv" <<'PY'
import sys, pandas as pd
a, b = (pd.read_csv(f, dtype=str).sort_values("lib_id").reset_index(drop=True) for f in sys.argv[1:3])
assert a[b.columns].equals(b), "library sheet derived from the archive differs from the expected one"
PY
python3 "$bin/build_faire_workbook.py" --samples "$out/s2_samples.csv" --sample-defaults "$sd" \
    --project-values "$pv" --project-id $id --mapper-dir "$UPSTREAM/FAIRe-Galaxy/tools/faire_mapper" \
    --fairefier-dir "$UPSTREAM/FAIRe-fier" --checklist-dir "$UPSTREAM/FAIRe_checklist" \
    --otu "$out/s4_wilderlab_otu.csv" --otu-run 9001 --library "$out/s4_wilderlab_library.csv" --lab-job "$out/s4_wilderlab_job.tsv" --outdir "$out/s4_faire"
echo "== 5. NCBI"
mkdir -p "$out/s5_ncbi"
if [ "${RUN_NCBI:-0}" = 1 ]; then
  python3 "$bin/run_faire2ncbi.py" BioSample --faire2ncbi-dir "$UPSTREAM/FAIRe2NCBI" --workbook "$out/s4_faire/${id}_FAIRe.xlsx" \
      --answers "$assets/ncbi_answer_rules.yaml" --bioproject PRJNA0000000 --out "$out/s5_ncbi/biosample.tsv"
  python3 "$bin/run_faire2ncbi.py" SRA --faire2ncbi-dir "$UPSTREAM/FAIRe2NCBI" --workbook "$out/s4_faire/${id}_FAIRe.xlsx" \
      --answers "$assets/ncbi_answer_rules.yaml" --out "$out/s5_ncbi/sra.tsv"
else echo "   (FAIRe2NCBI tables skipped; set RUN_NCBI=1)"; fi
python3 - "$in" <<'PY'
import sys, pandas as pd
d = sys.argv[1]; r = pd.read_csv(f"{d}/MOCK_library_sheet.csv", dtype=str)
pd.DataFrame({"accession": [f"SRR000000{i + 1}" for i in range(len(r))],
              "biosample_accession": ["SAMN0000000" + s[-1] for s in r.samp_name],
              "bioproject_accession": "PRJNA0000000", "filename": r.filename}).to_csv(f"{d}/MOCK_sra_attributes.tsv", sep="\t", index=False)
PY
python3 "$UPSTREAM/FAIRe2NCBI/scripts/update_FAIRe_associatedSequences.py" --FAIReMetadata "$out/s4_faire/${id}_FAIRe.xlsx" \
    --SRA-attributes "$in/MOCK_sra_attributes.tsv" --output "$out/s5_ncbi/${id}_FAIRe.xlsx"
echo "== 6. WoRMS identifiers"
if [ "${WORMS_ONLINE:-0}" = 1 ]; then
  python3 "$bin/match_worms.py" "$out/s5_ncbi/${id}_FAIRe.xlsx" -o "$out/s6_taxa_worms.tsv"
else
  python3 - "$out" "$in" <<'PY'
import sys, pandas as pd
o = pd.read_csv(f"{sys.argv[1]}/s4_wilderlab_otu.csv", dtype=str)
t = o[["TaxID", "ScientificName"]].drop_duplicates("TaxID"); t = t[t.TaxID != "1"].reset_index(drop=True).iloc[:-2]   # two left unmatched on purpose
pd.DataFrame({"taxonID": t.TaxID, "AphiaID": [str(99900001 + i) for i in range(len(t))], "worms_name": t.ScientificName, "status": "accepted",
              "valid_AphiaID": "", "valid_name": "", "isMarine": "1"}).to_csv(f"{sys.argv[2]}/MOCK_worms_lookup.tsv", sep="\t", index=False)
PY
  python3 "$bin/match_worms.py" "$out/s5_ncbi/${id}_FAIRe.xlsx" --lookup-table "$in/MOCK_worms_lookup.tsv" --offline -o "$out/s6_taxa_worms.tsv"
fi
echo "== 7. Darwin Core archive"
python3 "$bin/prepare_for_faire2dwc.py" "$out/s5_ncbi/${id}_FAIRe.xlsx" --worms "$out/s6_taxa_worms.tsv" --outdir "$out/s7_dwc_input"
[ -d "$FAIRE2DWC/faire2dwc" ] || { echo "ERROR: FAIRE2DWC must be the folder that contains pyproject.toml and the faire2dwc folder: $FAIRE2DWC"; exit 1; }
PYTHONPATH="$FAIRE2DWC" python3 -c "from faire2dwc.runtime import main_dwc; main_dwc()" "$out/s7_dwc_input/${id}_FAIRe.xlsx" \
    --core event --report html --zip --mapping-dir "$assets/faire2dwc_mapping_glombo" -o "$out/s7_dwc"
python3 "$bin/check_obis_ready.py" "$out/s7_dwc" -o "$out/s7_dwc/OBIS_readiness_check.txt"
echo "== checks"
python3 - "$out" <<'PY'
import sys, pandas as pd
o = sys.argv[1]
lib = pd.read_csv(f"{o}/s4_wilderlab_library.csv"); occ = pd.read_csv(f"{o}/s7_dwc/occurrence.csv", dtype=str).fillna("")
ev = pd.read_csv(f"{o}/s7_dwc/event.csv", dtype=str).fillna("")
assert occ.occurrenceID.is_unique, "duplicate occurrenceID"
real = lib[~lib.samp_name.str.contains("-C")]                                    # the field control is in the FAIRe file but must not be an occurrence
assert len(real) < len(lib), "the mock field control has no read files"
assert occ.organismQuantity.astype(float).sum() == real.input_read_count.sum(), "reads in archive differ from reads in the fastq files of the real samples"
assert (occ.associatedSequences.str.contains("SRR")).all(), "an occurrence has no SRA link"
assert set(occ.eventID) <= set(ev.eventID) and (ev.decimalLatitude != "").sum() == 2
assert not occ.eventID.str.contains("MOCK2027-C01").any() and not ev.eventID.str.contains("MOCK2027-C01").any(), "the field control reached the Darwin Core archive"
print(f"OK: {len(ev) - 1} sample events, {len(occ)} occurrences, {int(occ.organismQuantity.astype(float).sum())} reads = reads in fastq files, "
      f"{(occ.scientificNameID != '').sum()} with scientificNameID, {(occ.scientificNameID == '').sum()} without (unmatched taxa)")
PY
