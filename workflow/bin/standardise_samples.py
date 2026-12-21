#!/usr/bin/env python3
"""Stage 2: sampler record + vessel track -> standardised eDNA sample table (CSV).

  standardise_samples.py --quokka-log X.log --filter-map map.csv --track uwy.csv --out samples.csv
  standardise_samples.py --sample-log voyage_sample_log.csv --track uwy.csv --out samples.csv
"""
import argparse, sys
import pandas as pd
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import edna_lib as L

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
g = ap.add_mutually_exclusive_group()
g.add_argument("--quokka-log"); g.add_argument("--sample-log")
ap.add_argument("--manual-samples", help="CSV of hand-entered samples and controls, added to those from the log (see assets/manual_samples_example.csv)")
ap.add_argument("--filter-map", help="CSV: filter_no,samp_name (links Quokka filter positions to tube IDs)")
ap.add_argument("--deployment-id", default="QUOKKA", help="prefix for placeholder names when no --filter-map")
ap.add_argument("--quokka-date-order", choices=["dmy", "mdy"], default="dmy")
ap.add_argument("--quokka-tz", default="UTC"); ap.add_argument("--track-tz", default="UTC")
ap.add_argument("--track", required=True); ap.add_argument("--track-format", default="auto",
                choices=["auto", "underway", "gpx", "voyagelog", "generic", "kml"])
ap.add_argument("--max-gap-s", type=int, default=300, help="flag positions interpolated across a larger fix gap")
ap.add_argument("--device", default="Quokka (eDNA autosampler)")
ap.add_argument("--out", required=True)
a = ap.parse_args()

if not (a.quokka_log or a.sample_log or a.manual_samples): sys.exit("ERROR: give --quokka-log, --sample-log or --manual-samples")
if a.quokka_log:
    s, info = L.parse_quokka_log(a.quokka_log, a.quokka_date_order, a.quokka_tz)
    if s.empty: sys.exit("ERROR: no samples found in Quokka log")
    if a.filter_map:
        m = pd.read_csv(a.filter_map, dtype={"samp_name": str})
        dup = m.filter_no[m.filter_no.duplicated()].tolist()
        if dup: sys.exit(f"ERROR: filter map lists filter(s) {dup} more than once")
        s = s.merge(m[["filter_no", "samp_name"]], on="filter_no", how="left")
    else:
        s["samp_name"] = pd.NA
    for i in s.index[s.samp_name.isna()]:
        s.at[i, "samp_name"] = f"{a.deployment_id}_F{int(s.at[i, 'filter_no']):02d}"
        s.at[i, "flags"].append("samp_name_placeholder:no_tube_id_for_filter")
    for f in s.filter_no[s.filter_no.duplicated()].unique():
        for i in s.index[s.filter_no == f]: s.at[i, "flags"].append("filter_no_used_more_than_once")
elif a.sample_log:
    s = L.read_sample_log(a.sample_log)
else:
    s = pd.DataFrame()
if len(s): s["samp_collect_device"] = a.device
if a.manual_samples:
    try: m = L.read_manual_samples(a.manual_samples)
    except ValueError as e: sys.exit(f"ERROR: {e}")
    m["samp_collect_device"] = m.pop("manual_device").replace("", "manual filtration")
    s = pd.concat([s, m], ignore_index=True)
    s["flags"] = s["flags"].map(lambda f: f if isinstance(f, list) else [])
if s.samp_name.duplicated().any():
    sys.exit(f"ERROR: duplicate samp_name: {s.samp_name[s.samp_name.duplicated()].tolist()}")
track = L.read_track(a.track, a.track_format, a.track_tz)
out = L.assign_positions(s, track, a.max_gap_s, Path(a.track).name)
L.write_table(out, a.out)
n, bad = len(out), int((out.qc_flags != "").sum())
nc = int((out.sample_type != "sample").sum())
print(f"{n} samples written to {a.out}" + (f" ({nc} of them controls)" if nc else "") + f"; {n - bad} clean, {bad} flagged; "
      f"{int((out.decimalLatitude.isna() & (out.sample_type == 'sample')).sum())} without position", file=sys.stderr)
