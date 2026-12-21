"""Stage 2 library: sampler logs + vessel track -> standardised eDNA sample table.

All times are handled as timezone-aware UTC. Positions are WGS84 decimal degrees.
"""
from __future__ import annotations
import math, re
import xml.etree.ElementTree as ET
from pathlib import Path
import numpy as np
import pandas as pd

GPS_BASE_UNCERTAINTY_M = 30.0
SENTINELS = (-999.9, -999.0, -9999.0)

# ----------------------------------------------------------------------------
# Sampler inputs
# ----------------------------------------------------------------------------
_QLINE = re.compile(r"^>(\d\d)-(\d\d)-(\d{4})_(\d\d)-(\d\d)-(\d\d):\s+\[(\d):(\w+)\]\s*(.*)$")


def parse_quokka_log(path, date_order="dmy", tz="UTC"):
    """Parse a Quokka (eMuS controller) log into one row per filter sample.

    Sampling interval = 'Filtration Routine Start' -> 'Filtration Routine End'.
    Returns (samples DataFrame, info dict).
    """
    samples, cur, info, unparsed = [], None, {"firmware": None, "unparsed_lines": 0}, 0
    for raw in Path(path).read_text(errors="replace").splitlines():
        m = _QLINE.match(raw)
        if not m:
            if raw.strip():
                unparsed += 1
            continue
        a, b, y, hh, mm, ss, _lvl, _cls, msg = m.groups()
        d, mo = (a, b) if date_order == "dmy" else (b, a)
        t = pd.Timestamp(f"{y}-{mo}-{d}T{hh}:{mm}:{ss}", tz=tz).tz_convert("UTC")
        msg = msg.strip()
        if msg.startswith("Version"):
            info["firmware"] = msg.replace("Version", "").strip()
        x = re.match(r"F:\s*(\d+)\s+- Extract Single Sample Start", msg)
        if x:
            if cur is not None:
                cur["flags"].append("sample_block_not_closed"); samples.append(cur)
            cur = {"filter_no": int(x[1]), "valve_no": None, "block_start": t, "start": None, "end": None,
                   "volume_ml": None, "target_min": None, "errors": [], "flags": [], "flow": [],
                   "press_mbar": [], "temp_c": []}
            continue
        if cur is None:
            continue
        x = re.match(r"F:\s*(\d+)\s+V:\s*(\d+)\s+- Filtration Routine Start", msg)
        if x:
            cur["valve_no"], cur["start"] = int(x[2]), t; continue
        x = re.match(r"F:\s*\d+\s+V:\s*\d+\s+- Filtration Routine End\. Error: (-?\d+)", msg)
        if x:
            cur["end"] = t
            if x[1] != "0": cur["errors"].append(f"filtration:{x[1]}")
            continue
        x = re.search(r"Volume actually sampled:\s*([\d.]+)\s*mL", msg)
        if x:
            cur["volume_ml"] = float(x[1]); continue
        x = re.match(r"Target Time\(min\):\s*(\d+)", msg)
        if x:
            cur["target_min"] = int(x[1]); continue
        x = re.search(r"Average Flow Rate:\s*([\d.]+)\s*ml/min", msg)
        if x and cur["start"] is not None and cur["end"] is None:
            f = float(x[1])
            if f < 1e5: cur["flow"].append(f)       # firmware emits garbage on first reading
            continue
        x = re.search(r"Inlet Fluid Pressure:\s*(-?[\d.]+) psi,\s*(-?[\d.]+) mbar,\s*(-?[\d.]+) degC", msg)
        if x and cur["start"] is not None and cur["end"] is None:
            cur["press_mbar"].append(float(x[2])); cur["temp_c"].append(float(x[3])); continue
        x = re.search(r"- (\w[\w ]*?) Routine End\. Error: (-?\d+)", msg)
        if x and x[2] != "0":
            cur["errors"].append(f"{x[1].strip().lower()}:{x[2]}"); continue
        x = re.match(r"F:\s*\d+\s+- Extract Single Sample End\. Error: (-?\d+)", msg)
        if x:
            if x[1] != "0": cur["errors"].append(f"sample:{x[1]}")
            samples.append(cur); cur = None
    if cur is not None:
        cur["flags"].append("sample_block_not_closed"); samples.append(cur)
    info["unparsed_lines"] = unparsed
    rows = []
    for s in samples:
        fl = list(s["flags"])
        if s["start"] is None or s["end"] is None: fl.append("filtration_incomplete")
        if s["errors"]: fl.append("sampler_error=" + ",".join(s["errors"]))
        if s["volume_ml"] is None: fl.append("volume_missing")
        if s["start"] is not None and s["end"] is not None and s["target_min"]:
            dur = (s["end"] - s["start"]).total_seconds() / 60
            if abs(dur - s["target_min"]) > 1: fl.append(f"duration_{dur:.1f}min_vs_target_{s['target_min']}")
        rows.append({
            "filter_no": s["filter_no"], "valve_no": s["valve_no"],
            "sampling_start_utc": s["start"], "sampling_end_utc": s["end"],
            "samp_size": s["volume_ml"], "samp_size_unit": "mL",
            "mean_flow_ml_min": round(float(np.mean(s["flow"])), 1) if s["flow"] else np.nan,
            "sampler_inlet_temp_c": round(float(np.mean(s["temp_c"])), 2) if s["temp_c"] else np.nan,
            "sampler_firmware": info["firmware"], "source_record": "quokka_log", "flags": fl})
    return pd.DataFrame(rows), info


SAMPLE_TYPES = ("sample", "field negative control", "positive control")


def read_manual_samples(path):
    """Hand-entered samples and controls. Columns: samp_name, sample_type, sampling_start_utc (YYYY-MM-DDTHH:MM:SSZ);
    optional sampling_end_utc, samp_size, samp_size_unit, wilderlab_uid, decimalLatitude, decimalLongitude,
    samp_collect_device, notes."""
    df = pd.read_csv(path, dtype=str).fillna("").rename(columns=lambda c: c.strip()).apply(lambda c: c.str.strip())
    need = {"samp_name", "sample_type", "sampling_start_utc"}
    if need - set(df.columns): raise ValueError(f"manual samples file missing columns: {sorted(need - set(df.columns))}")
    bad = sorted(set(df.sample_type) - set(SAMPLE_TYPES))
    if bad: raise ValueError(f"manual samples: sample_type must be one of {SAMPLE_TYPES}, got {bad}")
    if (df.samp_name == "").any() or (df.sampling_start_utc == "").any(): raise ValueError("manual samples: samp_name and sampling_start_utc are required on every row")
    for c in ("sampling_end_utc", "samp_size", "samp_size_unit", "wilderlab_uid", "decimalLatitude", "decimalLongitude", "samp_collect_device", "notes"):
        if c not in df.columns: df[c] = ""
    start = pd.to_datetime(df.sampling_start_utc, utc=True); end = pd.to_datetime(df.sampling_end_utc.where(df.sampling_end_utc != "", df.sampling_start_utc), utc=True)
    if (end < start).any(): raise ValueError(f"manual samples: end before start for {df.samp_name[end < start].tolist()}")
    half = (df.decimalLatitude == "") != (df.decimalLongitude == "")
    if half.any(): raise ValueError(f"manual samples: give both latitude and longitude or neither: {df.samp_name[half].tolist()}")
    out = pd.DataFrame({"samp_name": df.samp_name, "sample_type": df.sample_type, "sampling_start_utc": start, "sampling_end_utc": end,
                        "samp_size": pd.to_numeric(df.samp_size.replace("", np.nan)), "samp_size_unit": df.samp_size_unit.replace("", "mL"),
                        "source_record": "manual", "wilderlab_uid": df.wilderlab_uid, "manual_latitude": df.decimalLatitude,
                        "manual_longitude": df.decimalLongitude, "manual_device": df.samp_collect_device, "notes": df.notes})
    out["flags"] = [[] for _ in range(len(out))]
    return out


def read_sample_log(path):
    """Manual sample log CSV (sample_no, start_time_utc, end_time_utc, date_utc d/m/Y ...)."""
    df = pd.read_csv(path, dtype=str).rename(columns=lambda c: c.strip())
    need = {"sample_no", "start_time_utc", "end_time_utc", "date_utc"}
    if need - set(df.columns):
        raise ValueError(f"sample log missing columns: {sorted(need - set(df.columns))}")
    clean = lambda s: s.str.replace("1899-12-31", "", regex=False).str.strip()   # Excel time artefact
    start = pd.to_datetime(df.date_utc.str.strip() + " " + clean(df.start_time_utc), dayfirst=True, utc=True)
    end = pd.to_datetime(df.date_utc.str.strip() + " " + clean(df.end_time_utc), dayfirst=True, utc=True)
    rolled = end < start
    end = end.where(~rolled, end + pd.Timedelta(days=1))
    out = pd.DataFrame({"samp_name": df.sample_no.str.strip(), "sampling_start_utc": start, "sampling_end_utc": end,
                        "samp_size": np.nan, "samp_size_unit": "mL", "source_record": "sample_log"})
    out["flags"] = [["end_date_rolled_past_midnight"] if r else [] for r in rolled]
    for src, dst in [("Project", "project_name"), ("Voyage", "project_id"), ("Vessel", "vessel"),
                     ("Sample", "sample_seq"), ("Inside EEZ (Y/N)", "inside_eez")]:
        if src in df.columns: out[dst] = df[src].str.strip()
    back = start.diff().dt.total_seconds() < 0
    for i in np.where(back)[0]: out.at[i, "flags"].append("start_earlier_than_previous_sample")
    return out

# ----------------------------------------------------------------------------
# Vessel track readers -> columns: time (UTC), lat, lon, + optional env columns
# ----------------------------------------------------------------------------
ENV_MAP = {  # underway column -> FAIRe term
    "Depth (m)": "tot_depth_water_col", "Water Temperature (degC)": "temp", "salinity (PSU)": "salinity"}


def _dm_to_dd(s):
    m = re.match(r"^\s*(\d+)\s+([\d.]+)\s*([NSEW])\s*$", str(s))
    if not m: return np.nan
    v = int(m[1]) + float(m[2]) / 60
    return -v if m[3] in "SW" else v


def read_track(path, fmt="auto", tz="UTC"):
    p = Path(path)
    if fmt == "auto":
        ext = p.suffix.lower()
        if ext == ".gpx": fmt = "gpx"
        elif ext == ".kml": fmt = "kml"
        else:
            head = p.open(errors="replace").readline()
            fmt = "underway" if "Latitude (degree_north)" in head else "voyagelog" if head.startswith("No.,Date,Time") else "generic"
    if fmt == "kml":
        raise ValueError("KML LineString tracks carry no timestamps, so samples cannot be positioned from them. "
                         "Export GPX (with <time>) or a timestamped CSV instead.")
    if fmt == "gpx":
        rows = []
        for el in ET.parse(p).iter():
            if el.tag.endswith("}trkpt") or el.tag == "trkpt":
                t = next((c.text for c in el if c.tag.endswith("time")), None)
                if t: rows.append((t, float(el.get("lat")), float(el.get("lon"))))
        df = pd.DataFrame(rows, columns=["time", "lat", "lon"]); df["time"] = pd.to_datetime(df.time, utc=True)
    elif fmt == "underway":
        raw = pd.read_csv(p, low_memory=False)
        t = pd.to_datetime(raw["Date/Time"], format="mixed", dayfirst=False)
        if t.isna().any(): raise ValueError("unparseable Date/Time values in underway file")
        df = pd.DataFrame({"time": t.dt.tz_localize(tz).dt.tz_convert("UTC"),
                           "lat": pd.to_numeric(raw["Latitude (degree_north)"], errors="coerce"),
                           "lon": pd.to_numeric(raw["Longitude (degree_east)"], errors="coerce")})
        for src, dst in ENV_MAP.items():
            if src in raw.columns:
                v = pd.to_numeric(raw[src], errors="coerce")
                df[dst] = v.where(~v.isin(SENTINELS))
    elif fmt == "voyagelog":
        raw = pd.read_csv(p, dtype=str, low_memory=False)
        df = pd.DataFrame({"time": pd.to_datetime(raw.Date + " " + raw.Time, errors="coerce"),
                           "lat": raw.LAT.map(_dm_to_dd), "lon": raw.LON.map(_dm_to_dd)})
        df = df.dropna()
        df["time"] = df.time.dt.tz_localize(tz).dt.tz_convert("UTC")
        df = df.groupby("time", as_index=False)[["lat", "lon"]].median()    # several bridge units log each fix
    else:
        raw = pd.read_csv(p)
        cols = {c.lower(): c for c in raw.columns}
        tcol = next(cols[k] for k in ("time", "timestamp", "time_utc", "datetime") if k in cols)
        la = next(cols[k] for k in ("lat", "latitude", "decimallatitude") if k in cols)
        lo = next(cols[k] for k in ("lon", "longitude", "decimallongitude") if k in cols)
        df = pd.DataFrame({"time": pd.to_datetime(raw[tcol], utc=True), "lat": raw[la], "lon": raw[lo]})
    df = df.dropna(subset=["time", "lat", "lon"])
    df = df[df.lat.between(-90, 90) & df.lon.between(-180, 180)]
    df = df.sort_values("time").drop_duplicates("time").reset_index(drop=True)
    if df.empty: raise ValueError(f"no usable position fixes in {p.name}")
    return df

# ----------------------------------------------------------------------------
# Positioning
# ----------------------------------------------------------------------------
def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


class Track:
    def __init__(self, df):
        self.df = df
        self.t = (df.time - pd.Timestamp(0, tz="UTC")).dt.total_seconds().to_numpy(float)
        self.lat = df.lat.to_numpy(float)
        self.lon = np.degrees(np.unwrap(np.radians(df.lon.to_numpy(float))))   # safe across the antimeridian
        self.env = [c for c in df.columns if c not in ("time", "lat", "lon")]

    def at(self, ts):
        """Linear interpolation at ts. Returns (lat, lon, gap_s) where gap_s is the spacing of the
        two fixes used; (nan, nan, nan) outside the track."""
        x = ts.timestamp()
        if x < self.t[0] or x > self.t[-1]: return (np.nan, np.nan, np.nan)
        i = int(np.searchsorted(self.t, x))
        if self.t[min(i, len(self.t) - 1)] == x:
            i = min(i, len(self.t) - 1); return (self.lat[i], ((self.lon[i] + 180) % 360) - 180, 0.0)
        t0, t1 = self.t[i - 1], self.t[i]; w = (x - t0) / (t1 - t0)
        lon = self.lon[i - 1] + w * (self.lon[i] - self.lon[i - 1])
        return (self.lat[i - 1] + w * (self.lat[i] - self.lat[i - 1]), ((lon + 180) % 360) - 180, t1 - t0)

    def between(self, a, b):
        m = (self.t > a.timestamp()) & (self.t < b.timestamp())
        return list(zip(self.lat[m], ((self.lon[m] + 180) % 360) - 180))

    def env_at(self, ts, max_gap_s):
        x = ts.timestamp(); out = {}
        for c in self.env:
            v = self.df[c].to_numpy(float); ok = ~np.isnan(v)
            if not ok.any(): out[c] = np.nan; continue
            j = np.argmin(np.abs(self.t[ok] - x))
            out[c] = v[ok][j] if abs(self.t[ok][j] - x) <= max_gap_s else np.nan
        return out


def assign_positions(samples, track_df, max_gap_s=300, track_name="vessel track"):
    """Add midpoint position, start/end positions, uncertainty, footprint and QC flags."""
    tr = Track(track_df); rows = []
    for _, s in samples.iterrows():
        r = s.to_dict(); fl = list(r.get("flags") or [])
        a, b = r["sampling_start_utc"], r["sampling_end_utc"]
        blank = {k: np.nan for k in ("decimalLatitude", "decimalLongitude", "start_latitude", "start_longitude",
                                     "end_latitude", "end_longitude", "coordinateUncertaintyInMeters", "track_distance_m")}
        r.update(blank); r["footprintWKT"] = ""; r["eventDate"] = ""
        if pd.isna(a) or pd.isna(b):
            fl.append("no_position:sampling_time_missing")
        else:
            mid = a + (b - a) / 2
            r["eventDate"] = f"{a:%Y-%m-%dT%H:%M:%SZ}/{b:%Y-%m-%dT%H:%M:%SZ}"
            (la0, lo0, g0), (la1, lo1, g1), (lam, lom, gm) = tr.at(a), tr.at(b), tr.at(mid)
            if any(np.isnan(v) for v in (la0, la1, lam)):
                fl.append("no_position:sample_outside_track_time_range")
            else:
                pts = [(la0, lo0)] + tr.between(a, b) + [(la1, lo1)]
                dist = sum(haversine_m(*pts[i], *pts[i + 1]) for i in range(len(pts) - 1))
                unc = max(haversine_m(lam, lom, *p) for p in pts) + GPS_BASE_UNCERTAINTY_M
                gap = max(g0, g1, gm)
                if gap > max_gap_s:
                    fl.append(f"position_interpolated_across_{int(gap)}s_gap")
                step = max(1, len(pts) // 20)
                wpts = pts[::step] + ([pts[-1]] if (len(pts) - 1) % step else [])
                r.update({"decimalLatitude": round(lam, 6), "decimalLongitude": round(lom, 6),
                          "start_latitude": round(la0, 6), "start_longitude": round(lo0, 6),
                          "end_latitude": round(la1, 6), "end_longitude": round(lo1, 6),
                          "coordinateUncertaintyInMeters": int(math.ceil(unc)), "track_distance_m": int(round(dist)),
                          "footprintWKT": "LINESTRING (" + ", ".join(f"{lo:.5f} {la:.5f}" for la, lo in wpts) + ")"})
                for k, v in tr.env_at(mid, max(max_gap_s, 120)).items():
                    r[k] = v
        r["geodeticDatum"] = "WGS84"
        r["georeferenceRemarks"] = (f"Midpoint of sampling interval, interpolated in time along {track_name}; "
                                    "uncertainty = greatest distance from midpoint to the track during sampling + 30 m")
        r["flags"] = fl
        rows.append(r)
    out = pd.DataFrame(rows)
    if "sample_type" not in out.columns: out["sample_type"] = "sample"
    out["sample_type"] = out.sample_type.fillna("sample").replace("", "sample")
    pos = ["decimalLatitude", "decimalLongitude", "start_latitude", "start_longitude", "end_latitude", "end_longitude",
           "coordinateUncertaintyInMeters", "track_distance_m"]
    env = [c for c in ENV_MAP.values() if c in out.columns]
    for i in out.index:
        ctrl = out.at[i, "sample_type"] != "sample"
        given = str(out.at[i, "manual_latitude"]) not in ("", "nan") if "manual_latitude" in out.columns else False
        if ctrl:                                   # a control has no place in the sea: no position, no water properties
            out.loc[i, pos + env] = np.nan; out.at[i, "footprintWKT"] = ""; out.at[i, "geodeticDatum"] = ""
            out.at[i, "georeferenceRemarks"] = "Control sample: no position"
            out.at[i, "flags"] = [f for f in out.at[i, "flags"] if not f.startswith(("no_position", "position_interpolated"))]
        elif given:                                # position typed in by hand wins over the track
            out.loc[i, pos] = np.nan; out.at[i, "footprintWKT"] = ""
            out.at[i, "decimalLatitude"] = round(float(out.at[i, "manual_latitude"]), 6); out.at[i, "decimalLongitude"] = round(float(out.at[i, "manual_longitude"]), 6)
            out.at[i, "georeferenceRemarks"] = "Position entered by hand"
            out.at[i, "flags"] = [f for f in out.at[i, "flags"] if not f.startswith(("no_position", "position_interpolated"))]
    out = out.drop(columns=[c for c in ("manual_latitude", "manual_longitude") if c in out.columns])
    out["qc_flags"] = out.pop("flags").map(lambda f: "; ".join(f))
    return out


FIRST = ["samp_name", "eventDate", "decimalLatitude", "decimalLongitude", "coordinateUncertaintyInMeters",
         "geodeticDatum", "samp_size", "samp_size_unit", "sampling_start_utc", "sampling_end_utc",
         "start_latitude", "start_longitude", "end_latitude", "end_longitude", "track_distance_m", "footprintWKT"]


def write_table(df, path):
    df = df.copy()
    for c in ("sampling_start_utc", "sampling_end_utc"):
        df[c] = pd.to_datetime(df[c], utc=True).dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    for c in ("filter_no", "valve_no", "coordinateUncertaintyInMeters", "track_distance_m"):       # whole numbers stay whole when some rows are empty
        if c in df.columns: df[c] = pd.to_numeric(df[c], errors="coerce").astype("Int64")
    cols = [c for c in FIRST if c in df.columns] + [c for c in df.columns if c not in FIRST and c != "qc_flags"] + ["qc_flags"]
    df[cols].to_csv(path, index=False)
