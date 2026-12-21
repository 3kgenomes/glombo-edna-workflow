#!/usr/bin/env python3
"""Stage 7a: get a FAIRe workbook ready for FAIRe2DwC, without changing either tool.

- The FAIRe mapper names result sheets otuFinal_<assay>; FAIRe2DwC matches libraries by
  <assay>_<seq_run_id>. This step writes the tables beside a copy of the workbook as
  otuFinal_<assay>_<run>.csv / taxaFinal_<assay>_<run>.csv, which FAIRe2DwC reads.
- seq_id is made unique across assays (<assay>_<seq_id>), so occurrence IDs cannot collide.
- With --worms the scientificNameID column from match_worms.py is added to the taxa tables,
  and taxonID_db is filled where empty.
"""
import argparse, shutil, sys, warnings
from pathlib import Path
import openpyxl, pandas as pd
warnings.simplefilter("ignore")

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("workbook"); ap.add_argument("--worms"); ap.add_argument("--taxon-db", default="NCBI Taxonomy")
ap.add_argument("--unidentified-name", default="Incertae sedis"); ap.add_argument("--unidentified-id", default="urn:lsid:marinespecies.org:taxname:12")
ap.add_argument("--outdir", required=True)
a = ap.parse_args()
out = Path(a.outdir); out.mkdir(parents=True, exist_ok=True)
wb_out = out / Path(a.workbook).name; shutil.copy(a.workbook, wb_out)
xl = pd.ExcelFile(a.workbook)


def table(sheet):
    raw = xl.parse(sheet, header=None, dtype=str).fillna("")
    h = next(i for i in range(len(raw)) if not raw.iat[i, 0].startswith("#"))
    d = raw.iloc[h + 1:].copy(); d.columns = list(raw.iloc[h]); return d.reset_index(drop=True)


runs = table("experimentRunMetadata")
worms = pd.read_csv(a.worms, sep="\t", dtype=str).fillna("").set_index("taxonID") if a.worms else None
wb = openpyxl.load_workbook(wb_out); n = 0
for s in [s for s in xl.sheet_names if s.startswith("otuFinal_")]:
    assay = s[len("otuFinal_"):]
    rset = sorted(set(runs.loc[runs.assay_name == assay, "seq_run_id"]))
    if len(rset) != 1: sys.exit(f"ERROR: assay {assay} has {len(rset)} sequencing runs in experimentRunMetadata; expected 1 for sheet {s}")
    key = f"{assay}_{rset[0]}"
    otu, tax = table(s), table(f"taxaFinal_{assay}")
    otu[otu.columns[0]] = assay + "_" + otu[otu.columns[0]]; tax["seq_id"] = assay + "_" + tax["seq_id"]
    if "taxonID_db" in tax.columns: tax.loc[(tax.taxonID != "") & (tax.taxonID_db == ""), "taxonID_db"] = a.taxon_db
    if worms is not None:
        tax["scientificNameID"] = tax.taxonID.map(lambda t: worms.scientificNameID.get(t, ""))
        un = tax.taxonID.map(lambda t: worms.flag.get(t, "") == "unidentified_sequence")
        tax.loc[un, "verbatimIdentification"] = tax.loc[un, "scientificName"].where(tax.loc[un, "scientificName"] != "", "Unidentified")
        tax.loc[un, "scientificName"] = a.unidentified_name; tax.loc[un, "scientificNameID"] = a.unidentified_id
    otu.to_csv(out / f"otuFinal_{key}.csv", index=False); tax.to_csv(out / f"taxaFinal_{key}.csv", index=False)
    for x in (s, f"taxaFinal_{assay}"): del wb[x]
    n += 1
wb.save(wb_out)
print(f"{wb_out.name}: {n} assay tables written beside the workbook in {out}", file=sys.stderr)
