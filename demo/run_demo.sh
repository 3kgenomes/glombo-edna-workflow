#!/usr/bin/env bash
# SYNTHETIC demo that starts from the files downloaded from the clickable front end.
#   bash run_demo.sh STEP        STEP, in order:  check  1  2  3  3b  4a  4b  5  6  7      (db is optional, last)
# Between 3b and 4a the lab's files must be in received_from_lab/. For this demo only:  bash demo_only_pretend_lab_delivery.sh
# Paths are set in demo_settings.sh. The stage commands follow tests/mock/run_mock.sh.
# Everything this writes is synthetic: never submit it to NCBI or OBIS.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; source "$HERE/demo_settings.sh"
step="${1:?give a step: check 1 2 3 3b 4a 4b 5 6 7 (db)}"
run=1361; job=615159; bin="$WF/bin"; assets="$WF/assets"
mkdir -p "$OUT"; out="$(cd "$OUT" && pwd)"; prep="$out/prep"
need() { for f in "$@"; do [ -e "$f" ] || { echo "ERROR: not found: $f  (run the earlier steps first, or check demo_settings.sh)"; exit 1; }; done; }
need "$bin/plan_voyage.py" "$ARCHIVE"
read_front_end() { python3 "$HERE/front_end_to_inputs.py" --from-dir "$FROM_FRONT_END" --archive "$ARCHIVE" --registry "$assets/assay_registry_wilderlab.tsv" --outdir "$prep" "$@"; }
if [ "$step" = check ]; then echo "== check. reading the files from the front end"; rm -rf "$out"; mkdir -p "$out"; read_front_end; echo "== step check finished"; exit 0; fi
[ -s "$prep/vars.sh" ] || { echo "ERROR: run 'bash run_demo.sh check' first"; exit 1; }
source "$prep/vars.sh"; plan="$prep/plan.yaml"
pv="$out/s1_plan/${id}_project_values.tsv"; sd="$out/s1_plan/${id}_sample_defaults.tsv"
trk="$out/s3b_tracking/${id}_sample_tracking.csv"
faire() { python3 "$bin/build_faire_workbook.py" --samples "$out/s2_samples.csv" --sample-defaults "$sd" --project-values "$pv" --project-id "$id" \
            --mapper-dir "$UPSTREAM/FAIRe-Galaxy/tools/faire_mapper" --fairefier-dir "$UPSTREAM/FAIRe-fier" --checklist-dir "$UPSTREAM/FAIRe_checklist" "$@"; }

case "$step" in
1)  echo "== 1. voyage plan -> project values, sample defaults"
    python3 "$bin/plan_voyage.py" "$plan" --registry "$assets/assay_registry_wilderlab.tsv" --outdir "$out/s1_plan" ;;
2)  echo "== 2. sample table (sampler log + vessel track)"
    if [ "$HAS_MANUAL" = 1 ]; then man=(--manual-samples "$prep/manual_samples.csv"); else man=(); fi
    python3 "$bin/standardise_samples.py" --quokka-log "$prep/quokka.log" --filter-map "$prep/filter_map.csv" "${man[@]}" \
        --track "$prep/track.gpx" --deployment-id "$id" --out "$out/s2_samples.csv"
    python3 - "$out/s2_samples.csv" "$TRACKING_FE" <<'PY'
import sys, pandas as pd
s = pd.read_csv(sys.argv[1], dtype=str).fillna("").set_index("samp_name"); f = pd.read_csv(sys.argv[2], dtype=str).fillna("").set_index("samp_name"); bad = []
for n, r in f.iterrows():
    if n not in s.index: bad.append(f"{n}: missing from the sample table"); continue
    x = s.loc[n]
    if x.eventDate != r.eventDate and r.sample_type == "sample": bad.append(f"{n}: time {x.eventDate} vs front end {r.eventDate}")
    if r.decimalLatitude and (abs(float(x.decimalLatitude) - float(r.decimalLatitude)) > 1e-4 or abs(float(x.decimalLongitude) - float(r.decimalLongitude)) > 1e-4):
        bad.append(f"{n}: position {x.decimalLatitude}, {x.decimalLongitude} vs front end {r.decimalLatitude}, {r.decimalLongitude}")
    if r.samp_size and x.samp_size and abs(float(x.samp_size) - float(r.samp_size)) > 0.5: bad.append(f"{n}: volume {x.samp_size} vs front end {r.samp_size}")
print("CHECK: " + ("times, positions and volumes are the ones shown in the front end" if not bad else "DIFFERENT from the front end:\n  - " + "\n  - ".join(bad)))
PY
    ;;
3)  echo "== 3. FAIRe workbook before the lab"; need "$out/s2_samples.csv" "$pv" "$UPSTREAM/FAIRe-fier"
    faire --outdir "$out/s3_faire" ;;
3b) echo "== 3b. sample tracking table and Wilderlab submission sheet (Wilderlab's Excel template)"; need "$out/s2_samples.csv" "$WILDERLAB_TEMPLATE"
    mkdir -p "$out/s3b_tracking"; tpl="$out/s3b_tracking/template_copy.xlsx"; cp "$WILDERLAB_TEMPLATE" "$tpl"; chmod u+w "$tpl"
    python3 "$bin/make_wilderlab_submission.py" --samples "$out/s2_samples.csv" --uids "$prep/uids.csv" --plan "$plan" --template "$tpl" \
        --register "$out/s3b_tracking/sample_tracking_all_voyages.csv" ${DATE_SENT:+--date-sent "$DATE_SENT"} --outdir "$out/s3b_tracking"
    rm -f "$tpl" ;;
4a) echo "== 4a. lab files received: unpack the FASTQ archive, read the file names, match them to samples by lab barcode"
    need "$trk" "$RECEIVED"; shopt -s nullglob
    reports=("$RECEIVED"/*.xlsx); archives=("$RECEIVED"/*.zip)
    [ ${#reports[@]} = 1 ] || { echo "ERROR: expected exactly one results report (.xlsx) in $RECEIVED, found ${#reports[@]}"; exit 1; }
    [ ${#archives[@]} = 1 ] || { echo "ERROR: expected exactly one FASTQ archive (.zip) in $RECEIVED, found ${#archives[@]}"; exit 1; }
    echo "   report:  $(basename "${reports[0]}")"; echo "   archive: $(basename "${archives[0]}")"
    store="$out/s4a_received/fastq_archive"; rm -rf "$out/s4a_received"; mkdir -p "$store"; unzip -q -o "${archives[0]}" -d "$store"
    cp "${reports[0]}" "$out/s4a_received/"; echo "   archive unpacked to $store"
    python3 "$bin/wilderlab_report_to_tables.py" "${reports[0]}" --tracking "$trk" --prefix "$out/s4_wilderlab"
    python3 "$bin/wilderlab_archive_to_library.py" "$store" --tracking "$trk" --expect-run $run --prefix "$out/s4_wilderlab"
    python3 - "$out" "$store" "$ASSAYS" "$trk" <<'PY'
import sys, os, pandas as pd
from pathlib import Path
o, store, keep, trk = sys.argv[1], Path(sys.argv[2]), sys.argv[3].split(","), sys.argv[4]
f = f"{o}/s4_wilderlab_library.csv"; d = pd.read_csv(f, dtype=str, keep_default_na=False); k = d[d.assay_name.isin(keep)].copy()
if len(k) < len(d): k.to_csv(f, index=False); print(f"NOTE: {len(d) - len(k)} read files of assays that were not planned ({', '.join(sorted(set(d.assay_name) - set(keep)))}) left out")
where = {p.name: p for p in store.rglob("*.gz")}; uid = dict(pd.read_csv(trk, dtype=str, keep_default_na=False)[["samp_name", "wilderlab_uid"]].values)
k["wilderlab_uid"] = k.samp_name.map(uid); k["path"] = [str(where.get(n, "")) for n in k.filename]
missing = k[k.path == ""]
if len(missing): sys.exit(f"ERROR: read files listed by the lab but not in the archive: {missing.filename.tolist()[:5]}")
up = Path(o) / "s4a_received" / "fastq_for_ncbi"; up.mkdir(exist_ok=True)
for n, p in zip(k.filename, k.path):
    if not (up / n).exists(): os.symlink(p, up / n)
cols = ["samp_name", "wilderlab_uid", "assay_name", "filename", "input_read_count", "checksum_filename", "path"]
k[cols].sort_values(["samp_name", "assay_name", "filename"]).to_csv(f"{o}/s4a_received/read_files_matched_to_samples.csv", index=False)
print(f"\n{'sample':<22}{'barcode':<9}{'assay':<7}{'reads':>9}  file")
for r in k.sort_values(["samp_name", "assay_name", "filename"]).itertuples(): print(f"{r.samp_name:<22}{r.wilderlab_uid:<9}{r.assay_name:<7}{int(r.input_read_count):>9}  {r.filename}")
print(f"\n{len(k)} read files matched to {k.samp_name.nunique()} sample(s), {int(k.input_read_count.astype(int).sum())} reads; every file found and checksummed")
print(f"   table:             {o}/s4a_received/read_files_matched_to_samples.csv")
print(f"   files for NCBI:    {up}/   (links to the files of our samples only)")
PY
    ;;
4b) echo "== 4b. lab results into the FAIRe workbook"; need "$out/s4_wilderlab_otu.csv" "$out/s4_wilderlab_library.csv"
    faire --otu "$out/s4_wilderlab_otu.csv" --otu-run $run --library "$out/s4_wilderlab_library.csv" --lab-job "$out/s4_wilderlab_job.tsv" --outdir "$out/s4_faire" ;;
5)  echo "== 5. NCBI tables for the matched read files, then made-up accessions written back"; need "$out/s4_faire/${id}_FAIRe.xlsx" "$out/s4a_received/read_files_matched_to_samples.csv"; mkdir -p "$out/s5_ncbi"
    if [ "$RUN_NCBI" = 1 ]; then
        python3 "$bin/run_faire2ncbi.py" BioSample --faire2ncbi-dir "$UPSTREAM/FAIRe2NCBI" --workbook "$out/s4_faire/${id}_FAIRe.xlsx" \
            --answers "$assets/ncbi_answer_rules.yaml" --bioproject PRJNA0000000 --out "$out/s5_ncbi/SYNTHETIC_biosample.tsv"
        python3 "$bin/run_faire2ncbi.py" SRA --faire2ncbi-dir "$UPSTREAM/FAIRe2NCBI" --workbook "$out/s4_faire/${id}_FAIRe.xlsx" \
            --answers "$assets/ncbi_answer_rules.yaml" --out "$out/s5_ncbi/SYNTHETIC_sra.tsv"
    else echo "   (BioSample and SRA tables skipped: RUN_NCBI=0 in demo_settings.sh)"; fi
    python3 - "$out" <<'PY'
import sys, pandas as pd
o = sys.argv[1]; r = pd.read_csv(f"{o}/s4_wilderlab_library.csv", dtype=str); n = {s: i + 1 for i, s in enumerate(sorted(r.samp_name.unique()))}
pd.DataFrame({"accession": [f"SRR{i + 1:07d}" for i in range(len(r))], "biosample_accession": [f"SAMN{n[s]:08d}" for s in r.samp_name],
              "bioproject_accession": "PRJNA0000000", "filename": r.filename}).to_csv(f"{o}/s5_ncbi/SYNTHETIC_sra_attributes.tsv", sep="\t", index=False)
print(f"   made-up accessions written for {len(r)} read files (NCBI would send the real ones after submission)")
PY
    python3 "$UPSTREAM/FAIRe2NCBI/scripts/update_FAIRe_associatedSequences.py" --FAIReMetadata "$out/s4_faire/${id}_FAIRe.xlsx" \
        --SRA-attributes "$out/s5_ncbi/SYNTHETIC_sra_attributes.tsv" --output "$out/s5_ncbi/${id}_FAIRe.xlsx" ;;
6)  echo "== 6. WoRMS AphiaIDs"; need "$out/s5_ncbi/${id}_FAIRe.xlsx"
    if [ "$WORMS_ONLINE" = 1 ]; then
        python3 "$bin/match_worms.py" "$out/s5_ncbi/${id}_FAIRe.xlsx" -o "$out/s6_taxa_worms.tsv"
    else
        python3 - "$out" <<'PY'
import sys, pandas as pd
o = pd.read_csv(f"{sys.argv[1]}/s4_wilderlab_otu.csv", dtype=str)
t = o[["TaxID", "ScientificName"]].drop_duplicates("TaxID"); t = t[t.TaxID != "1"].reset_index(drop=True)
pd.DataFrame({"taxonID": t.TaxID, "AphiaID": [str(99900001 + i) for i in range(len(t))], "worms_name": t.ScientificName, "status": "accepted",
              "valid_AphiaID": "", "valid_name": "", "isMarine": "1"}).to_csv(f"{sys.argv[1]}/SYNTHETIC_worms_lookup.tsv", sep="\t", index=False)
PY
        python3 "$bin/match_worms.py" "$out/s5_ncbi/${id}_FAIRe.xlsx" --lookup-table "$out/SYNTHETIC_worms_lookup.tsv" --offline -o "$out/s6_taxa_worms.tsv"
    fi ;;
7)  echo "== 7. Darwin Core archive and OBIS readiness check"; need "$out/s5_ncbi/${id}_FAIRe.xlsx" "$out/s6_taxa_worms.tsv"
    [ -d "$FAIRE2DWC/faire2dwc" ] || { echo "ERROR: FAIRE2DWC must be the folder that contains pyproject.toml and the faire2dwc folder: $FAIRE2DWC"; exit 1; }
    python3 "$bin/prepare_for_faire2dwc.py" "$out/s5_ncbi/${id}_FAIRe.xlsx" --worms "$out/s6_taxa_worms.tsv" --outdir "$out/s7_dwc_input"
    PYTHONPATH="$FAIRE2DWC" python3 -c "from faire2dwc.runtime import main_dwc; main_dwc()" "$out/s7_dwc_input/${id}_FAIRe.xlsx" \
        --core event --report html --zip --mapping-dir "$assets/faire2dwc_mapping_glombo" -o "$out/s7_dwc"
    python3 "$bin/check_obis_ready.py" "$out/s7_dwc" -o "$out/s7_dwc/OBIS_readiness_check.txt" || true
    python3 - "$out" <<'PY'
import sys, pandas as pd
o = sys.argv[1]
otu = pd.read_csv(f"{o}/s4_wilderlab_otu.csv"); occ = pd.read_csv(f"{o}/s7_dwc/occurrence.csv", dtype=str).fillna(""); ev = pd.read_csv(f"{o}/s7_dwc/event.csv", dtype=str).fillna("")
reads = int(otu.iloc[:, 7:].sum().sum()); q = int(occ.organismQuantity.astype(float).sum())
print(f"CHECK: {len(ev)} events, {len(occ)} occurrences ({len(otu)} sequences in the report), {q} reads in occurrences ({reads} in the report), "
      f"{(occ.scientificNameID != '').sum()} with scientificNameID, {int(occ.associatedSequences.str.contains('SRR').sum())} with an SRA link, "
      f"occurrenceID unique: {occ.occurrenceID.is_unique}")
PY
    ;;
db) echo "== database (optional): everything written so far"
    [ -n "${PGHOST:-}" ] && psql -X -q -At -c "SELECT 1" >/dev/null 2>&1 || { echo "ERROR: no database connection. First run:  source $WF/db/start_test_db.sh $HERE/testdb"; exit 1; }
    need "$pv" "$out/s2_samples.csv" "$trk"
    PGOPTIONS="-c client_min_messages=warning" psql -X -q -v ON_ERROR_STOP=1 -f "$WF/db/schema.sql" >/dev/null
    python3 "$bin/db_load.py" --voyage-id "$id" --project-values "$pv" --samples "$out/s2_samples.csv" --tracking "$trk"
    if [ -e "$out/s4_wilderlab_otu.csv" ]; then
        python3 "$bin/db_load.py" --voyage-id "$id" --lab-prefix "$out/s4_wilderlab" --seq-run-id $run \
            $([ -e "$out/s5_ncbi/SYNTHETIC_sra_attributes.tsv" ] && echo --sra-attributes "$out/s5_ncbi/SYNTHETIC_sra_attributes.tsv") \
            $([ -e "$out/s6_taxa_worms.tsv" ] && echo --worms "$out/s6_taxa_worms.tsv")
    fi
    psql -X -q -At -c "SELECT 'status: ' || v::text FROM v_voyage_status v WHERE voyage_id = '$id'" ;;
*)  echo "unknown step '$step'. Steps, in order: check 1 2 3 3b 4a 4b 5 6 7 (db)"; exit 1 ;;
esac
echo "== step $step finished"
