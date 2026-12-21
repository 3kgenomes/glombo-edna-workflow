#!/usr/bin/env python3
"""Stage 3: standardised sample table + project values -> validated FAIRe workbook.

Calls upstream tools unchanged, each from a checkout of its own repository:
  FAIRe mapper 'apply mapping' (FAIR-eDNA/FAIRe-Galaxy, tools/faire_mapper) writes the workbook
  FAIRe-fier command line (csiro/FAIRe-fier) checks it
  checklist and full template come from FAIR-eDNA/FAIRe_checklist
With --otu (and --library) the lab results are written into the same workbook (Stage 4b).
"""
import argparse, json, subprocess, sys, warnings
from pathlib import Path
import pandas as pd
warnings.simplefilter("ignore")

# Stage 2 working columns that are not published in sampleMetadata (they stay in the database)
WORKING = {"sampling_start_utc", "sampling_end_utc", "start_latitude", "start_longitude", "end_latitude",
           "end_longitude", "track_distance_m", "filter_no", "valve_no", "mean_flow_ml_min", "sampler_inlet_temp_c",
           "sampler_firmware", "source_record", "qc_flags", "project_name", "project_id", "vessel", "sample_seq",
           "inside_eez", "geodeticDatum", "sample_type", "wilderlab_uid", "notes"}
NA_CONTROL = "not applicable: control sample"
CONTROL = {"field negative control": ("negative control", "neg_cont_type", "field negative"), "positive control": ("positive control", "pos_cont_type", "field positive")}
# Darwin Core terms FAIRe lacks; kept as user-defined fields under their Darwin Core names
DWC_EXTRA = {"coordinateUncertaintyInMeters", "footprintWKT", "georeferenceRemarks"}
BLOCKING = ("no_position", "samp_name_placeholder", "filtration_incomplete", "sampler_error")
HEAD = """# curie_map:
#   FAIRe: https://github.com/FAIR-eDNA/FAIRe_checklist#
#   local: 'urn:faire-mapper:local:'
#   skos: http://www.w3.org/2004/02/skos/core#
#   semapv: https://w3id.org/semapv/vocab/
#   dwc: http://rs.tdwg.org/dwc/terms/
# mapping_set_id: urn:edna-workflow:stage2-sample-table
# comment: fixed crosswalk; the Stage 2 table already uses FAIRe term names
"""


def checklist_terms(path):
    raw = pd.read_excel(path, sheet_name="checklist", header=None, dtype=str)
    h = next(i for i in range(len(raw)) if "term_name" in raw.iloc[i].astype(str).tolist())
    return set(raw.iloc[h + 1:, raw.iloc[h].astype(str).tolist().index("term_name")].dropna().str.strip())


def run(cmd, log):
    p = subprocess.run(cmd, capture_output=True, text=True)
    Path(log).write_text(p.stdout + p.stderr)
    return p.returncode, p.stdout + p.stderr


ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("--samples", required=True, help="Stage 2 standardised sample table (CSV)")
ap.add_argument("--sample-defaults", help="TSV term,value: sample-level values that are the same for every sample")
ap.add_argument("--project-values", required=True, help="TSV term,value,assay")
ap.add_argument("--project-id", required=True)
ap.add_argument("--assay-type", default="metabarcoding", choices=["metabarcoding", "targeted"])
ap.add_argument("--sample-types", default="Water")
ap.add_argument("--mapper-dir", required=True, help="FAIRe-Galaxy checkout: its tools/faire_mapper folder")
ap.add_argument("--fairefier-dir", required=True, help="csiro/FAIRe-fier checkout")
ap.add_argument("--checklist-dir", required=True, help="FAIR-eDNA/FAIRe_checklist checkout")
ap.add_argument("--otu", help="OTU/ASV table with one column per samp_name (from wilderlab_report_to_tables.py)")
ap.add_argument("--otu-assay-column", default="Target"); ap.add_argument("--otu-run", help="seq_run_id of the OTU table")
ap.add_argument("--lab-job", help="<prefix>_job.tsv from Stage 4a: its MethodsLink fills nucl_acid_amp for every assay that has none")
ap.add_argument("--library", help="library sheet: lib_id,samp_name,assay_name,seq_run_id,filename,checksum_filename ...")
ap.add_argument("--checklist-version", default="v1.0.2")
ap.add_argument("--allow-flagged", action="store_true", help="write the workbook even if samples carry blocking QC flags")
ap.add_argument("--outdir", required=True)
a = ap.parse_args()

out = Path(a.outdir); out.mkdir(parents=True, exist_ok=True)
ck = Path(a.checklist_dir) / f"FAIRe_checklist_{a.checklist_version}.xlsx"
tpl = Path(a.checklist_dir) / f"FAIRe_checklist_{a.checklist_version}_FULLtemplate.xlsx"
apply_py, ff_py = Path(a.mapper_dir) / "faire_mapper_apply.py", Path(a.fairefier_dir) / "fairefier_cli.py"
for f in (ck, tpl, apply_py, ff_py):
    if not f.exists(): sys.exit(f"ERROR: upstream file not found: {f}")

s = pd.read_csv(a.samples, dtype=str).fillna("")
blocked = s[s.qc_flags.str.contains("|".join(BLOCKING))]
if len(blocked) and not a.allow_flagged:
    blocked[["samp_name", "qc_flags"]].to_csv(out / "blocked_samples.tsv", sep="\t", index=False)
    sys.exit(f"ERROR: {len(blocked)} sample(s) carry blocking QC flags (see blocked_samples.tsv). "
             "Fix them in Stage 2 or rerun with --allow-flagged.")
pub = s[[c for c in s.columns if c not in WORKING]].copy()
if a.sample_defaults:
    for _, r in pd.read_csv(a.sample_defaults, sep="\t", dtype=str).fillna("").iterrows():
        if r.term not in pub.columns or (pub[r.term] == "").all():
            pub[r.term] = r.value
        else:
            pub.loc[pub[r.term] == "", r.term] = r.value
stype = s.sample_type if "sample_type" in s.columns else pd.Series("sample", index=s.index)
is_ctrl = stype.isin(list(CONTROL)).values
if is_ctrl.any():                               # FAIRe: controls carry their category and type; place and environment do not apply
    for c in ("neg_cont_type", "pos_cont_type"):
        if c not in pub.columns: pub[c] = ""
    for i in pub.index[is_ctrl]:
        cat, term, val = CONTROL[stype[i]]; pub.at[i, "samp_category"] = cat; pub.at[i, term] = val
    for c in ("decimalLatitude", "decimalLongitude", "env_broad_scale", "env_local_scale", "env_medium", "minimumDepthInMeters", "maximumDepthInMeters"):
        if c in pub.columns: pub[c] = pub[c].astype(object); pub.loc[is_ctrl, c] = NA_CONTROL
    for c in pub.columns:                       # only terms this run fills for controls keep a column
        if (pub.loc[~is_ctrl, c] == "").all() and (pub.loc[is_ctrl, c] == "").all(): pub = pub.drop(columns=c)
pv = pd.read_csv(a.project_values, sep="\t", dtype=str).fillna("")
flag = {"negative control": "neg_cont_0_1", "positive control": "pos_cont_0_1"}
for cat, term in flag.items():                  # the project must say so when a control of that kind is present
    if is_ctrl.any() and (pub.samp_category == cat).any() and not ((pv.term == term) & (pv.value == "1")).any():
        pv = pd.concat([pv[pv.term != term], pd.DataFrame([{"term": term, "value": "1", "assay": ""}])], ignore_index=True)
        print(f"NOTE: {term} set to 1 because the sample table holds a {cat}", file=sys.stderr)
if a.lab_job and not Path(a.lab_job).name.startswith("NO_FILE"):       # the lab's methods document is the amplification protocol reference
    link = dict(pd.read_csv(a.lab_job, sep="\t", dtype=str).fillna("").values).get("MethodsLink", "").strip()
    todo = [x for x in dict.fromkeys(v for v in pv.assay if v) if not ((pv.term == "nucl_acid_amp") & (pv.assay == x) & (pv.value != "")).any()]
    if link and todo:
        pv = pd.concat([pv, pd.DataFrame([{"term": "nucl_acid_amp", "value": link, "assay": x} for x in todo])], ignore_index=True)
        print(f"NOTE: nucl_acid_amp set to the lab's methods link ({link}) for assays {todo}", file=sys.stderr)
    elif not link: print("NOTE: the lab job has no MethodsLink, so nucl_acid_amp was not filled", file=sys.stderr)
pvf = out / f"{a.project_id}_project_values_used.tsv"; pv.to_csv(pvf, sep="\t", index=False); a.project_values = str(pvf)
assays = list(dict.fromkeys(x for x in pv.get("assay", pd.Series(dtype=str)) if x))
if not assays: sys.exit("ERROR: project values name no assay (the 'assay' column is empty)")
if "assay_name" not in pub.columns or (pub.assay_name == "").all():
    pub["assay_name"] = " | ".join(assays)            # every sample run with every assay unless Stage 2 says otherwise
for c in ("decimalLatitude", "decimalLongitude"):     # keep trailing zeros: FAIRe asks for 5+ decimal places
    pub[c] = pub[c].map(lambda v: f"{float(v):.6f}" if v not in ("", NA_CONTROL) else v)
terms = checklist_terms(ck)
unknown = [c for c in pub.columns if c not in terms and c not in DWC_EXTRA]
if unknown: sys.exit(f"ERROR: columns that are neither FAIRe {a.checklist_version} terms nor allowed Darwin Core extras: {unknown}")
table, xw = out / f"{a.project_id}_sample_table_for_faire.csv", out / f"{a.project_id}_crosswalk.sssom.tsv"
pub.to_csv(table, index=False)
with open(xw, "w") as fh:
    fh.write(HEAD + "subject_id\tsubject_label\tpredicate_id\tobject_id\tobject_label\tmapping_justification\tconfidence\tcomment\tcombine_order\tvalue_part\n")
    for c in pub.columns:
        ns = "FAIRe" if c in terms else "dwc"
        fh.write(f"local:{c}\t{c}\tskos:exactMatch\t{ns}:{c}\t{c}\tsemapv:ManualMappingCuration\t1.0\tfixed\t\t\n")

wb = out / f"{a.project_id}_FAIRe.xlsx"
cmd = [sys.executable, str(apply_py), str(table), "--crosswalk", str(xw),
       "--checklist", str(ck), "--template", str(tpl), "--assay_type", a.assay_type, "--sample_types", a.sample_types,
       "--project_id", a.project_id, "--assay_name", ",".join(assays), "--project_values", a.project_values, "-o", str(wb),
       "--log", str(out / "faire_mapper_apply.log")]
if a.otu:
    cmd += ["--otu", a.otu, "--otu_assay_column", a.otu_assay_column, "--otu_name", Path(a.otu).name]
    if a.otu_run: cmd += ["--otu_run", a.otu_run]
if a.library:                      # the mapper takes one library table per assay
    lib = pd.read_csv(a.library, dtype=str).fillna("")
    if "assay_name" not in lib.columns: sys.exit("ERROR: library sheet needs an assay_name column")
    bad = sorted(set(lib.assay_name) - set(assays))
    if bad: sys.exit(f"ERROR: library sheet names assays not in the project values: {bad}")
    for assay, d in lib.groupby("assay_name", sort=False):
        f = out / f"library_{assay}.csv"; d.drop(columns="assay_name").to_csv(f, index=False)
        cmd += ["--library", str(f), "--library_name", f.name, "--library_assay", assay]
rc, txt = run(cmd, out / "faire_mapper_apply.stdout.log")
if rc or not wb.exists(): sys.exit("ERROR: FAIRe mapper 'apply mapping' failed:\n" + txt[-3000:])
ff = out / "fairefier"
rc, txt = run([sys.executable, str(ff_py), str(wb), "-o", str(ff),
               "--checklist_dir", str(a.checklist_dir), "--strict"], out / "fairefier.stdout.log")
summ = json.loads((ff / "fairefier_summary.json").read_text()) if (ff / "fairefier_summary.json").exists() else {}
p, sm = summ.get("projectMetadata", {}), summ.get("sampleMetadata", {})
print(f"{wb.name}: {len(pub)} samples; FAIRe-fier valid={summ.get('valid')}; "
      f"projectMetadata {p.get('errors', '?')} errors/{p.get('warnings', '?')} warnings; "
      f"sampleMetadata {sm.get('errors', '?')} errors/{sm.get('warnings', '?')} warnings", file=sys.stderr)
sys.exit(0 if summ.get("valid") else 2)
