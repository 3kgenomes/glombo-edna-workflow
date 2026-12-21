#!/usr/bin/env python3
"""Pull project- and assay-level values out of an existing FAIRe-style workbook into the
term/value/assay table that the FAIRe mapper's 'apply mapping' step takes. Template
placeholders are left out and listed on stderr."""
import argparse, re, sys, warnings
import pandas as pd
warnings.simplefilter("ignore")
PLACEHOLDER = re.compile(r"^(enter (text|value) here|optional|if performed.*enter details.*|link to sop.*|n/?a|none|tbc|tbd)\s*\.?$", re.I)
SKIP = {"checkls_ver", "mod_date"}          # written by the mapper itself

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("workbook"); ap.add_argument("-o", "--out", required=True)
ap.add_argument("--sheet", default="projectMetadata")
a = ap.parse_args()
df = pd.read_excel(a.workbook, sheet_name=a.sheet, dtype=str).fillna("")
df.columns = [c.strip() for c in df.columns]
assay_cols = list(df.columns[df.columns.get_loc("project_level") + 1:])
names = {c: df.loc[df.term_name == "assay_name", c].iloc[0].strip() for c in assay_cols}
rows, dropped = [], []
for _, r in df.iterrows():
    t = r.term_name.strip()
    if not t or t in SKIP or t == "assay_name": continue
    for col, assay in [("project_level", "")] + [(c, names[c]) for c in assay_cols if names[c]]:
        v = str(r[col]).strip()
        if not v: continue
        if PLACEHOLDER.match(v): dropped.append(f"{t}={v!r}"); continue
        rows.append({"term": t, "value": v, "assay": assay})
pd.DataFrame(rows).to_csv(a.out, sep="\t", index=False)
print(f"{len(rows)} values written; assays: {[n for n in names.values() if n]}", file=sys.stderr)
if dropped: print("placeholders left out: " + "; ".join(dropped), file=sys.stderr)
