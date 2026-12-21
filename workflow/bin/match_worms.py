#!/usr/bin/env python3
"""Stage 6: NCBI taxon IDs in the FAIRe taxa sheets -> WoRMS AphiaIDs.

For each distinct taxon in the taxaFinal sheets: look up the NCBI taxon ID in WoRMS
(AphiaRecordByExternalID, type=ncbi); if that finds nothing, match the scientific name
(AphiaRecordsByMatchNames). Writes one row per taxon for review. Nothing is guessed:
unmatched, unaccepted and non-marine taxa are flagged.

--lookup-table (taxonID, AphiaID[, worms_name, status, valid_AphiaID, valid_name, isMarine])
is used first, so reviewed decisions and offline runs need no web call.
"""
import argparse, json, sys, time, urllib.parse, urllib.request, warnings
import pandas as pd
warnings.simplefilter("ignore")
API = "https://www.marinespecies.org/rest"
LSID = "urn:lsid:marinespecies.org:taxname:{}"


def get(url):
    for wait in (0, 2, 5):
        time.sleep(wait)
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return json.loads(r.read().decode()) if r.status == 200 else None
        except urllib.error.HTTPError as e:
            if e.code in (204, 400, 404): return None
        except Exception as e:
            err = e
    raise SystemExit(f"ERROR: WoRMS not reachable ({err}). Rerun later, or give --lookup-table / --offline.")


def rec(d, how):
    return {"AphiaID": d.get("AphiaID"), "worms_name": d.get("scientificname"), "status": d.get("status"),
            "valid_AphiaID": d.get("valid_AphiaID"), "valid_name": d.get("valid_name"),
            "isMarine": d.get("isMarine"), "match_method": how}


ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("workbook"); ap.add_argument("-o", "--out", required=True)
ap.add_argument("--lookup-table"); ap.add_argument("--offline", action="store_true", help="never call WoRMS")
ap.add_argument("--unidentified-ids", default="1,32644,12908", help="NCBI IDs meaning 'no identification' (root, unidentified, unclassified sequences)")
a = ap.parse_args()
xl = pd.ExcelFile(a.workbook); frames = []
for s in [s for s in xl.sheet_names if s.startswith("taxaFinal")]:
    raw = xl.parse(s, header=None, dtype=str).fillna("")
    h = next(i for i in range(len(raw)) if not raw.iat[i, 0].startswith("#"))
    d = raw.iloc[h + 1:].copy(); d.columns = list(raw.iloc[h])
    frames.append(d[[c for c in ("taxonID", "scientificName", "taxonRank") if c in d.columns]].reset_index(drop=True))
if not frames: sys.exit("ERROR: workbook has no taxaFinal sheets")
taxa = pd.concat(frames, ignore_index=True)
taxa = taxa[taxa.taxonID != ""].drop_duplicates("taxonID")
known = {}
if a.lookup_table:
    lt = pd.read_csv(a.lookup_table, sep="\t", dtype=str).fillna("")
    known = {r.taxonID: r for _, r in lt.iterrows() if r.AphiaID}
unid = set(a.unidentified_ids.split(",")); rows = []
for _, t in taxa.iterrows():
    r = {"taxonID": t.taxonID, "scientificName": t.get("scientificName", ""), "taxonRank": t.get("taxonRank", "")}
    if t.taxonID in unid:
        r.update({"match_method": "none", "flag": "unidentified_sequence"})
    elif t.taxonID in known:
        k = known[t.taxonID]
        r.update({c: k.get(c, "") for c in ("AphiaID", "worms_name", "status", "valid_AphiaID", "valid_name", "isMarine")}); r["match_method"] = "lookup_table"
    elif not a.offline:
        d = get(f"{API}/AphiaRecordByExternalID/{urllib.parse.quote(t.taxonID)}?type=ncbi")
        if d: r.update(rec(d, "ncbi_id"))
        elif r["scientificName"]:
            m = get(f"{API}/AphiaRecordsByMatchNames?scientificnames[]={urllib.parse.quote(r['scientificName'])}&marine_only=false")
            hits = (m or [[]])[0]
            if len(hits) == 1: r.update(rec(hits[0], "name:" + str(hits[0].get("match_type"))))
            elif len(hits) > 1: r.update({"match_method": "none", "flag": f"ambiguous_name_{len(hits)}_matches"})
        time.sleep(0.2)
    r.setdefault("match_method", "none")
    if not r.get("AphiaID") and "flag" not in r: r["flag"] = "no_worms_match"
    if r.get("AphiaID"):
        fl = []
        st = str(r.get("status", "")).lower()             # 'unassessed' = not yet reviewed by a WoRMS editor; usable
        if st not in ("accepted", "unassessed", ""): fl.append(f"status_{r['status']}_use_{r.get('valid_AphiaID')}")
        if str(r.get("isMarine")) in ("0", "0.0", "False"): fl.append("not_marine")
        if r["match_method"].startswith("name:") and r["match_method"] != "name:exact": fl.append("inexact_name_match")
        use = r["valid_AphiaID"] if str(r.get("valid_AphiaID", "")) not in ("", "None", "nan") else r["AphiaID"]
        r["scientificNameID"] = LSID.format(str(use).replace(".0", "")); r["flag"] = "; ".join(fl)
    rows.append(r)
cols = ["taxonID", "scientificName", "taxonRank", "AphiaID", "scientificNameID", "worms_name", "status", "valid_AphiaID", "valid_name", "isMarine", "match_method", "flag"]
out = pd.DataFrame(rows).reindex(columns=cols).fillna("")
out.to_csv(a.out, sep="\t", index=False)
print(f"{len(out)} taxa: {(out.AphiaID != '').sum()} matched, {(out.flag == 'unidentified_sequence').sum()} unidentified, "
      f"{(out.flag == 'no_worms_match').sum()} unmatched, {((out.flag != '') & (out.AphiaID != '')).sum()} matched with flags", file=sys.stderr)
