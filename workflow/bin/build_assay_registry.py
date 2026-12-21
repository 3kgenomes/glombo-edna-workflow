#!/usr/bin/env python3
"""Build the assay registry (term, value, assay) from the Wilderlab assay details workbook.

Primer sequences, names, references and annealing temperature come from the workbook. Terms the
workbook does not hold (targetTaxonomicAssay, target_gene, pcr_cond ...) are taken from a curated
table when one is given (--curated: term,value,assay), and primers are cross-checked against it.
Assays with no curated entry get targetTaxonomicAssay from the workbook's Notes text and are
listed as 'needs curation' in the report.
"""
import argparse, sys, warnings
import pandas as pd
warnings.simplefilter("ignore")
ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("workbook"); ap.add_argument("--curated"); ap.add_argument("-o", "--out", required=True)
a = ap.parse_args()
w = pd.read_excel(a.workbook, sheet_name="assays", dtype=str).fillna("")
w.columns = [c.strip() for c in w.columns]
w["assay"] = w.AssayCode.where(w.AssayCode != "").ffill().str.strip()
cur = pd.read_csv(a.curated, sep="\t", dtype=str).fillna("") if a.curated else pd.DataFrame(columns=["term", "value", "assay"])
cur = cur[cur.assay != ""]
rows, report = [], []
for code, g in w.groupby("assay", sort=False):
    assay = code.rstrip("*"); stars = len(code) - len(assay)
    if len(g) != 2: report.append(f"{assay}: expected 2 primer rows, found {len(g)}; skipped"); continue
    f, r = g.iloc[0], g.iloc[1]
    ref = lambda x: x.Link.strip() or x.Reference.strip()
    own = {"pcr_primer_forward": f.Sequence.strip().upper(), "pcr_primer_reverse": r.Sequence.strip().upper(),
           "pcr_primer_name_forward": f.OriginalName.strip() or f.PrimerCode.strip(),
           "pcr_primer_name_reverse": r.OriginalName.strip() or r.PrimerCode.strip(),
           "pcr_primer_reference_forward": ref(f), "pcr_primer_reference_reverse": ref(r), "annealingTemp": f.AnnealingTemp.strip()}
    c = dict(cur.loc[cur.assay == assay, ["term", "value"]].values)
    notes = []
    for t in ("pcr_primer_forward", "pcr_primer_reverse"):
        if t in c and c[t].upper() != own[t]: notes.append(f"{t} differs: workbook {own[t]} vs curated {c[t]}")
    vals = {**c, **{k: v for k, v in own.items() if v}}                      # the workbook wins for what it holds
    if "targetTaxonomicAssay" not in vals:
        vals["targetTaxonomicAssay"] = f.Notes.strip(); notes.append("needs curation: targetTaxonomicAssay taken from Notes; no target_gene or pcr_cond")
    if stars: vals["assay_comment"] = f"Wilderlab: read in a single direction, trimmed at {150 if stars == 1 else 180} bp"
    rows += [{"term": t, "value": v, "assay": assay} for t, v in vals.items() if v]
    report.append(f"{assay}: {len(vals)} terms" + ("; " + "; ".join(notes) if notes else ""))
pd.DataFrame(rows).to_csv(a.out, sep="\t", index=False)
print(f"{len(set(r['assay'] for r in rows))} assays written to {a.out}\n" + "\n".join(report), file=sys.stderr)
