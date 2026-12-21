#!/usr/bin/env python3
"""Stage 1: voyage plan -> the input files every later stage uses.

Reads a plan (YAML, filled in on land before departure) and the assay registry, and writes:
  <id>_project_values.tsv   project and assay values for the FAIRe workbook
  <id>_sample_defaults.tsv  sample values shared by all samples
  <id>_filter_map.csv       sample name and Wilderlab kit/UID barcode for every Quokka filter position
  <id>_plan_check.txt       what is still missing before the workbook can validate
"""
import argparse, sys
from pathlib import Path
import pandas as pd, yaml

PROJECT_REQUIRED = ["project_name", "project_contact", "recordedBy"]
PROJECT_ADVISED = ["institution", "license", "study_factor", "sterilise_method", "neg_cont_0_1", "pos_cont_0_1"]
SAMPLE_REQUIRED = ["samp_category", "geo_loc_name", "env_broad_scale", "env_local_scale", "env_medium"]
SAMPLE_ADVISED = ["minimumDepthInMeters", "maximumDepthInMeters", "samp_store_temp", "samp_store_sol", "size_frac", "filter_material", "samp_collect_device"]
ASSAY_REQUIRED = ["targetTaxonomicAssay", "pcr_primer_forward", "pcr_primer_reverse"]

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("plan"); ap.add_argument("--registry", required=True); ap.add_argument("--outdir", required=True)
a = ap.parse_args()
p = yaml.safe_load(Path(a.plan).read_text()) or {}
vid = str(p.get("voyage_id") or "").strip()
if not vid: sys.exit("ERROR: the plan needs a voyage_id")
out = Path(a.outdir); out.mkdir(parents=True, exist_ok=True)
E, W = [], []
blank = lambda v: v is None or str(v).strip() == ""

proj = {k: str(v).strip() for k, v in (p.get("project") or {}).items() if not blank(v)}
samp = {k: str(v).strip() for k, v in (p.get("sample_defaults") or {}).items() if not blank(v)}
assays = [str(x).strip() for x in (p.get("assays") or [])]
E += [f"project: '{t}' is missing (FAIRe mandatory)" for t in PROJECT_REQUIRED if t not in proj]
W += [f"project: '{t}' not given (recommended)" for t in PROJECT_ADVISED if t not in proj]
E += [f"sample_defaults: '{t}' is missing (FAIRe mandatory)" for t in SAMPLE_REQUIRED if t not in samp]
W += [f"sample_defaults: '{t}' not given (recommended)" for t in SAMPLE_ADVISED if t not in samp]
g = samp.get("geo_loc_name", "")
if g and ":" not in g: E.append(f"sample_defaults: geo_loc_name must be 'Country: region', got '{g}'")
for t in ("env_broad_scale", "env_local_scale", "env_medium"):
    if t in samp and "[" not in samp[t]: E.append(f"sample_defaults: {t} needs an ontology ID in brackets, e.g. 'marine biome [ENVO:00000447]'")

reg = pd.read_csv(a.registry, sep="\t", dtype=str).fillna("")
if not assays: E.append("assays: choose at least one assay")
rows = [{"term": k, "value": v, "assay": ""} for k, v in proj.items()]
for x in assays:
    r = reg[reg.assay == x]
    if r.empty: E.append(f"assays: '{x}' is not in the registry (known: {', '.join(sorted(reg.assay.unique()))})"); continue
    have = set(r.term)
    E += [f"assay {x}: registry lacks '{t}' (FAIRe mandatory)" for t in ASSAY_REQUIRED if t not in have]
    W += [f"assay {x}: registry lacks '{t}'" for t in ("target_gene", "pcr_cond") if t not in have]
    rows += r[r.term != "assay_comment"].to_dict("records")
pd.DataFrame(rows, columns=["term", "value", "assay"]).to_csv(out / f"{vid}_project_values.tsv", sep="\t", index=False)
pd.DataFrame(sorted(samp.items()), columns=["term", "value"]).to_csv(out / f"{vid}_sample_defaults.tsv", sep="\t", index=False)

f = p.get("filters") or {}
names = [str(x).strip() for x in (f.get("sample_names") or [])]
if not names and f.get("count"):
    first, width = int(f.get("first_number", 1)), int(f.get("digits", 3))
    names = [f"{f.get('prefix', vid + '-')}{first + i:0{width}d}" for i in range(int(f["count"]))]
if not names: W.append("filters: no sample names planned, so no filter map was written; Stage 2 will need one for Quokka logs")
else:
    if len(set(names)) != len(names): E.append("filters: sample names are not unique")
    pos0 = int(f.get("first_filter_no", 1))
    uids = [str(x).strip() for x in (f.get("wilderlab_uids") or [])]
    if uids and len(uids) != len(names): E.append(f"filters: {len(uids)} wilderlab_uids given for {len(names)} filters")
    if len(set(uids)) != len(uids): E.append("filters: wilderlab_uids are not unique")
    if not uids: W.append("filters: no wilderlab_uids yet; type each filter's kit/UID barcode into the wilderlab_uid column of the filter map when the filters are loaded")
    uids = uids if len(uids) == len(names) else [""] * len(names)
    pd.DataFrame({"filter_no": range(pos0, pos0 + len(names)), "samp_name": names, "wilderlab_uid": uids}).to_csv(out / f"{vid}_filter_map.csv", index=False)
lines = [f"Plan check for {vid}", f"assays: {', '.join(assays) or '-'}; planned samples: {len(names)}",
         f"RESULT: {'NOT READY' if E else 'ready'} ({len(E)} errors, {len(W)} warnings)", ""] + [f"ERROR  {x}" for x in E] + [f"WARN   {x}" for x in W]
(out / f"{vid}_plan_check.txt").write_text("\n".join(lines) + "\n"); print("\n".join(lines), file=sys.stderr)
sys.exit(2 if E else 0)
