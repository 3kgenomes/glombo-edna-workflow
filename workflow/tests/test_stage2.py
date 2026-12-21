"""Run: python3 tests/test_stage2.py   (no test framework needed)"""
import sys, tempfile
from pathlib import Path
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
import edna_lib as L

T = lambda s: pd.Timestamp(s, tz="UTC")
track = pd.DataFrame({"time": [T("2026-01-01T23:00Z"), T("2026-01-02T00:00Z"), T("2026-01-02T01:00Z")],
                      "lat": [-10.0, -10.0, -10.0], "lon": [179.0, 179.8, -179.4]})   # crosses antimeridian
d = Path(tempfile.mkdtemp())

# 1. midnight rollover in a manual sample log
(d / "log.csv").write_text("sample_no,start_time_utc,end_time_utc,date_utc\nA1,23:45,0:15,1/1/2026\n")
s = L.read_sample_log(d / "log.csv")
assert s.sampling_end_utc[0] == T("2026-01-02T00:15Z") and "end_date_rolled_past_midnight" in s["flags"][0]

# 2. midpoint, uncertainty and antimeridian handling
o = L.assign_positions(s, track, max_gap_s=7200).iloc[0]
assert abs(o.decimalLongitude - 179.8) < 1e-6 and abs(o.decimalLatitude + 10) < 1e-9
assert abs(o.end_longitude - 180.0) < 1e-6 or abs(o.end_longitude + 180.0) < 1e-6
half = L.haversine_m(-10, 179.6, -10, 179.8)
assert abs(o.coordinateUncertaintyInMeters - (half + 30)) < 2, o.coordinateUncertaintyInMeters
assert o.eventDate == "2026-01-01T23:45:00Z/2026-01-02T00:15:00Z" and o.qc_flags == "end_date_rolled_past_midnight"

# 3. gap flag and out-of-range sample
assert "position_interpolated_across_3600s_gap" in L.assign_positions(s, track, max_gap_s=300).iloc[0].qc_flags
s2 = s.copy(); s2["sampling_start_utc"] = T("2026-02-01T00:00Z"); s2["sampling_end_utc"] = T("2026-02-01T00:30Z")
o2 = L.assign_positions(s2, track).iloc[0]
assert pd.isna(o2.decimalLatitude) and "no_position:sample_outside_track_time_range" in o2.qc_flags

# 4. Quokka log: complete sample, failed sample, unfinished sample
q = """>04-07-2026_00-00-00:  [3:INFO]         Version 1.083_R
>04-07-2026_00-00-00:  [4:SAMPLING_DBG] F:  5       - Extract Single Sample Start
>04-07-2026_00-00-34:  [3:INFO]               F:  5 V:  1 - Filtration Routine Start
>04-07-2026_00-00-34:  [4:SAMPLING_DBG]               Target Time(min): 30
>04-07-2026_00-00-36:  [3:INFO]         Current Volume Measured: 1.90 ml, Average Flow Rate: 122771816448.00 ml/min
>04-07-2026_00-00-56:  [3:INFO]         Current Volume Measured: 34.68 ml, Average Flow Rate: 100.00 ml/min
>04-07-2026_00-30-32:  [4:SAMPLING_DBG] F:  5 V:  1 - Volume actually sampled: 4370mL
>04-07-2026_00-30-32:  [3:INFO]               F:  5 V:  1 - Filtration Routine End. Error: 0
>04-07-2026_00-30-53:  [4:SAMPLING_DBG] F:  5       - Extract Single Sample End. Error: 0
>04-07-2026_02-00-01:  [4:SAMPLING_DBG] F:  6       - Extract Single Sample Start
>04-07-2026_02-00-34:  [3:INFO]               F:  6 V:  1 - Filtration Routine Start
>04-07-2026_02-00-34:  [4:SAMPLING_DBG]               Target Time(min): 30
>04-07-2026_02-10-00:  [4:SAMPLING_DBG] F:  6 V:  1 - Volume actually sampled: 900mL
>04-07-2026_02-10-00:  [3:INFO]               F:  6 V:  1 - Filtration Routine End. Error: 3
>04-07-2026_02-10-20:  [4:SAMPLING_DBG] F:  6       - Extract Single Sample End. Error: 3
>04-07-2026_04-00-01:  [4:SAMPLING_DBG] F:  7       - Extract Single Sample Start
>04-07-2026_04-00-34:  [3:INFO]               F:  7 V:  1 - Filtration Routine Start
"""
(d / "q.log").write_text(q)
qs, info = L.parse_quokka_log(d / "q.log")
assert len(qs) == 3 and info["firmware"] == "1.083_R"
assert qs.sampling_start_utc[0] == T("2026-07-04T00:00:34Z") and qs.samp_size[0] == 4370 and qs.mean_flow_ml_min[0] == 100
assert qs["flags"][0] == []
assert any("sampler_error" in f for f in qs["flags"][1]) and any("duration" in f for f in qs["flags"][1])
assert "filtration_incomplete" in qs["flags"][2]
assert L.parse_quokka_log(d / "q.log", date_order="mdy")[0].sampling_start_utc[0] == T("2026-04-07T00:00:34Z")

# 5. track readers
assert abs(L._dm_to_dd("24 02.349 S") + 24.03915) < 1e-6 and abs(L._dm_to_dd("113 06.358 E") - 113.105967) < 1e-6
(d / "t.kml").write_text("<kml/>")
try: L.read_track(d / "t.kml"); raise SystemExit("KML should be rejected")
except ValueError: pass
(d / "t.gpx").write_text('<gpx xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>'
    '<trkpt lat="-43.0" lon="147.2"><time>2026-06-11T23:39:43Z</time></trkpt>'
    '<trkpt lat="-43.1" lon="147.3"><time>2026-06-11T23:49:43Z</time></trkpt></trkseg></trk></gpx>')
g = L.read_track(d / "t.gpx"); assert len(g) == 2 and g.time[0] == T("2026-06-11T23:39:43Z")
print("all Stage 2 tests passed")
