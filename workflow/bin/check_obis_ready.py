#!/usr/bin/env python3
"""Stage 7c: check a Darwin Core archive folder against what OBIS needs, before loading it into the IPT.

Reads event.csv and occurrence.csv (and dna.csv, emof.csv if present) and writes a short report.
ERROR = OBIS requires it; WARN = recommended. Exit code 2 if there are errors and --strict is given.
"""
import argparse, re, sys
from pathlib import Path
import pandas as pd

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("folder"); ap.add_argument("-o", "--out", required=True); ap.add_argument("--strict", action="store_true")
a = ap.parse_args()
d = Path(a.folder); rd = lambda n: pd.read_csv(d / n, dtype=str).fillna("") if (d / n).exists() else None
ev, occ, dna, emof = rd("event.csv"), rd("occurrence.csv"), rd("dna.csv"), rd("emof.csv")
E, W = [], []
if ev is None or occ is None: sys.exit("ERROR: event.csv and occurrence.csv are both needed")
col = lambda df, c: df[c] if c in df.columns else pd.Series([""] * len(df), index=df.index)

# IDs
for name, df, c in (("event", ev, "eventID"), ("occurrence", occ, "occurrenceID")):
    if (col(df, c) == "").any(): E.append(f"{name}.csv: {(col(df, c) == '').sum()} rows without {c}")
    if col(df, c).duplicated().any(): E.append(f"{name}.csv: duplicate {c}")
orphans = sorted(set(occ.eventID) - set(ev.eventID))
if orphans: E.append(f"occurrence.csv: {len(orphans)} eventID values not in event.csv, e.g. {orphans[:3]}")
par = col(ev, "parentEventID"); bad = sorted(set(par[par != ""]) - set(ev.eventID))
if bad: E.append(f"event.csv: parentEventID not found: {bad[:3]}")

# where and when: every event that has occurrences needs a date and a position (its own or its parent's)
evx = ev.set_index("eventID")
def inherited(eid, c):
    seen = set()
    while eid and eid in evx.index and eid not in seen:
        seen.add(eid); v = evx.at[eid, c] if c in evx.columns else ""
        if v: return v
        eid = evx.at[eid, "parentEventID"] if "parentEventID" in evx.columns else ""
    return ""
ISO = re.compile(r"^\d{4}(-\d\d(-\d\d(T\d\d:\d\d(:\d\d)?(Z|[+-]\d\d:?\d\d)?)?)?)?(/\d{4}(-\d\d(-\d\d(T\d\d:\d\d(:\d\d)?(Z|[+-]\d\d:?\d\d)?)?)?)?)?$")
for eid in sorted(set(occ.eventID) & set(ev.eventID)):
    dt, la, lo = inherited(eid, "eventDate"), inherited(eid, "decimalLatitude"), inherited(eid, "decimalLongitude")
    if not dt: E.append(f"event {eid}: no eventDate")
    elif not ISO.match(dt): E.append(f"event {eid}: eventDate not ISO 8601: {dt}")
    try:
        if not (-90 <= float(la) <= 90 and -180 <= float(lo) <= 180): E.append(f"event {eid}: coordinates out of range ({la}, {lo})")
        elif float(la) == 0 and float(lo) == 0: E.append(f"event {eid}: coordinates are 0, 0")
    except ValueError: E.append(f"event {eid}: missing or non-numeric coordinates ({la!r}, {lo!r})")
    if not inherited(eid, "coordinateUncertaintyInMeters"): W.append(f"event {eid}: no coordinateUncertaintyInMeters")
    if not (inherited(eid, "minimumDepthInMeters") or inherited(eid, "maximumDepthInMeters")): W.append(f"event {eid}: no sampling depth")

# what
for c, vals in (("occurrenceStatus", {"present", "absent"}), ("basisOfRecord", None), ("scientificName", None)):
    v = col(occ, c)
    if (v == "").any(): E.append(f"occurrence.csv: {(v == '').sum()} rows without {c}")
    if vals and (~v[v != ""].str.lower().isin(vals)).any(): E.append(f"occurrence.csv: {c} must be present or absent")
sid = col(occ, "scientificNameID"); lsid = sid.str.match(r"^urn:lsid:marinespecies\.org:taxname:\d+$")
if (sid == "").any():
    names = occ.loc[sid == "", "scientificName"].value_counts()
    E.append(f"occurrence.csv: {(sid == '').sum()} rows without scientificNameID (no WoRMS match): " + "; ".join(f"{n} ({k})" for n, k in names.head(8).items()))
if (~lsid & (sid != "")).any(): E.append(f"occurrence.csv: {(~lsid & (sid != '')).sum()} scientificNameID values are not WoRMS LSIDs")
mock = sid.str.contains(r"taxname:999\d{5}$")
if mock.any(): E.append(f"occurrence.csv: {mock.sum()} rows carry MOCK AphiaIDs (999...). Test data: do not publish")
if "organismQuantity" in occ.columns and (col(occ, "organismQuantityType") == "").any(): W.append("occurrence.csv: organismQuantity without organismQuantityType")
if (col(occ, "sampleSizeValue") == "").any(): W.append("occurrence.csv: no sampleSizeValue (total reads per sample), so relative abundance cannot be derived")

# DNA extension
if dna is None: W.append("no dna.csv: OBIS expects the DNA derived data extension for eDNA datasets")
else:
    missing = sorted(set(occ.occurrenceID) - set(dna.occurrenceID))
    if missing: W.append(f"dna.csv: {len(missing)} occurrences have no DNA row")
    for c in ("DNA_sequence", "target_gene", "pcr_primer_forward", "pcr_primer_reverse"):
        if (col(dna, c) == "").any(): W.append(f"dna.csv: {(col(dna, c) == '').sum()} rows without {c}")

lines = [f"OBIS readiness check: {d}", f"events {len(ev)}, occurrences {len(occ)}, dna rows {0 if dna is None else len(dna)}, emof rows {0 if emof is None else len(emof)}",
         f"RESULT: {'NOT READY' if E else 'ready to load into the IPT'} ({len(E)} errors, {len(W)} warnings)", ""]
lines += [f"ERROR  {x}" for x in E] + [f"WARN   {x}" for x in W]
Path(a.out).write_text("\n".join(lines) + "\n"); print("\n".join(lines[:3]), file=sys.stderr)
sys.exit(2 if (E and a.strict) else 0)
