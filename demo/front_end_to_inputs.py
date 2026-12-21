#!/usr/bin/env python3
"""Turn the files downloaded from the clickable front-end preview into inputs the workflow reads.

  python3 front_end_to_inputs.py --from-dir from_front_end --archive WLM615159_260913.zip --outdir demo_out/prep

Reads (from --from-dir):
  *_plan.yaml              "Voyage plan (YAML)"           stage 1, Plan
  *_sample_tracking.csv    "Sample tracking table"        stage 5, Send to lab
  *_lab_submission.csv     "Submission sheet (CSV)"       stage 5, Send to lab

Writes (to --outdir):
  plan.yaml            voyage plan in the layout bin/plan_voyage.py reads
  quokka.log           SYNTHETIC sampler log rebuilt from the times and volumes in the tracking table
  track.gpx            SYNTHETIC vessel track that passes through each sample's position at its time
  filter_map.csv       filter position, sample name, lab barcode
  uids.csv             sample name, lab barcode
  manual_samples.csv   controls and hand-entered samples (only if there are any)
  vars.sh              values run_demo.sh needs

The preview has no real sampler log or vessel record behind it, so the log and track are built
backwards from what was entered. That way the back end arrives at the times, volumes and positions
the audience saw on screen. Everything is synthetic.
"""
import argparse, csv, re, sys, zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
import yaml

# FAIRe terms the preview does not ask for. Demo defaults, the same as the workflow's example plan.
SAMPLE_DEFAULTS = {"samp_category": "sample", "env_broad_scale": "marine biome [ENVO:00000447]",
                   "env_local_scale": "sea surface layer [ENVO:01001581]", "env_medium": "sea water [ENVO:00002149]",
                   "samp_store_temp": -80, "samp_store_sol": "other: CTAB buffer", "size_frac": 0.45, "filter_material": "polyethersulfone"}
PROJECT_DEFAULTS = {"checksum_method": "MD5", "platform": "ILLUMINA", "instrument": "Illumina NextSeq 1000 [OBI_0003606]"}

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--from-dir", required=True); ap.add_argument("--archive", required=True); ap.add_argument("--outdir", required=True)
ap.add_argument("--registry", help="assets/assay_registry_wilderlab.tsv, to check the assay codes")
ap.add_argument("--quiet", action="store_true")
a = ap.parse_args()
src, out = Path(a.from_dir), Path(a.outdir); out.mkdir(parents=True, exist_ok=True)
E, W, N = [], [], []
say = lambda *x: None if a.quiet else print(*x)


def one(pattern, what):
    hits = sorted(src.glob(pattern))
    if not hits: sys.exit(f"ERROR: no {pattern} in {src}/  (download '{what}' from the front end and put it there)")
    if len(hits) > 1: sys.exit(f"ERROR: more than one {pattern} in {src}/: keep only the one for this demo")
    return hits[0]


plan_f = one("*_plan.yaml", "Voyage plan (YAML)"); trk_f = one("*_sample_tracking.csv", "Sample tracking table")
lab_f = one("*_lab_submission.csv", "Submission sheet (CSV)")

# ---- plan ----------------------------------------------------------------------------------------
text = re.sub(r"^planned_dates:.*$", lambda m: m.group(0) if re.search(r"\d", m.group(0)) else "planned_dates: []", plan_f.read_text(), flags=re.M)
text = re.sub(r"\[\s*,", "[", text); text = re.sub(r",\s*\]", "]", text)
try: fp = yaml.safe_load(text) or {}
except yaml.YAMLError as e: sys.exit(f"ERROR: cannot read {plan_f.name}: {e}")
vid = str(fp.get("voyage_id") or "").strip()
if not vid: sys.exit(f"ERROR: {plan_f.name} has no voyage_id")
proj = {k: v for k, v in (fp.get("project") or {}).items() if v not in (None, "")}
name = str(proj.get("project_name", "")).strip()
if name and "synthetic" not in name.lower():
    proj["project_name"] = "SYNTHETIC demo: " + name; N.append(f"project name did not say it is synthetic; written as '{proj['project_name']}'")
assays = [str(x).strip() for x in (fp.get("assays") or []) if str(x).strip()]
sd = {k: v for k, v in (fp.get("sample_defaults") or {}).items() if v not in (None, "")}
region = str(sd.get("geo_loc_name", "")).strip()
if not region: sd["geo_loc_name"] = "Australia: Tasman Sea"; N.append("no region entered; 'Australia: Tasman Sea' used")
elif ":" not in region: sd["geo_loc_name"] = "Australia: " + region; N.append(f"region must be 'Country: area'; written as '{sd['geo_loc_name']}'")
for k, v in SAMPLE_DEFAULTS.items(): sd.setdefault(k, v)

# ---- tracking table ------------------------------------------------------------------------------
with open(trk_f, newline="", encoding="utf-8-sig") as fh: rows = list(csv.DictReader(fh))
rows = [r for r in rows if (r.get("voyage_id") or "").strip() == vid]
if not rows: sys.exit(f"ERROR: {trk_f.name} has no rows for voyage {vid} (the plan and the tracking table must come from the same voyage)")
T = lambda s: datetime.strptime(s.strip(), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
S = []
for r in rows:
    n, typ, uid = r["samp_name"].strip(), (r.get("sample_type") or "sample").strip(), (r.get("wilderlab_uid") or "").strip()
    if not re.fullmatch(r"\d{5,6}", uid): E.append(f"{n}: no lab barcode (front end stage 3, Lab barcodes)")
    ev = (r.get("eventDate") or "").strip()
    if "/" not in ev: E.append(f"{n}: no sampling time (front end stage 4, Sampler log and positions: import the sampler log)"); continue
    t0, t1 = (T(x) for x in ev.split("/"))
    lat, lon = (r.get("decimalLatitude") or "").strip(), (r.get("decimalLongitude") or "").strip()
    fno = (r.get("filter_no") or "").strip()
    quokka = typ == "sample" and fno != ""
    if typ == "sample" and quokka and not (lat and lon): E.append(f"{n}: no position (front end stage 4, Sampler log and positions: import matched positions)")
    S.append(dict(name=n, type=typ, uid=uid, t0=t0, t1=t1, lat=float(lat) if lat else None, lon=float(lon) if lon else None,
                  vol=(r.get("samp_size") or "").strip(), fno=int(float(fno)) if fno else None, quokka=quokka, sent=(r.get("date_sent") or "").strip()))
if E: sys.exit("ERROR: the tracking table is not complete:\n  - " + "\n  - ".join(E))
Q = sorted([s for s in S if s["quokka"]], key=lambda s: s["t0"]); M = [s for s in S if not s["quokka"]]
if not Q: sys.exit("ERROR: no sample with a sampler filter position; this demo needs at least one")
if len({s["uid"] for s in S}) != len(S): sys.exit("ERROR: a lab barcode is used twice in the tracking table")

# ---- what the archive holds ----------------------------------------------------------------------
pat = re.compile(r"^[^_]+_([^_]+)_(\d{5,6})_\d+\.f(?:ast)?q\.gz$"); have = {}
names = zipfile.ZipFile(a.archive).namelist() if Path(a.archive).is_file() else [p.name for p in Path(a.archive).rglob("*.gz")]
for nme in names:
    m = pat.match(nme.split("/")[-1])
    if m: have.setdefault(m.group(2), set()).add(m.group(1))
with_reads = [s for s in S if s["uid"] in have]
if not with_reads: E.append(f"none of the barcodes ({', '.join(s['uid'] for s in S)}) has read files in the archive; the archive holds {', '.join(u for u in sorted(have) if u != '100000')}")
for s in S:
    if s["uid"] not in have: W.append(f"{s['name']} (barcode {s['uid']}) has no read files in the archive, so it will have no results")
arch = set().union(*[have[s["uid"]] for s in with_reads]) if with_reads else set()
if not assays: E.append("no assays chosen in the plan")
use = [x for x in assays if x in arch]
if assays and not use: E.append(f"none of the planned assays ({', '.join(assays)}) is in the archive ({', '.join(sorted(arch))})")
if [x for x in assays if x not in arch]: W.append(f"planned assays with no read files in the archive: {', '.join(x for x in assays if x not in arch)} (they stay in the plan, with no results)")
if sorted(arch - set(assays)): N.append(f"assays in the archive that were not planned are left out of the report and read-file list: {', '.join(sorted(arch - set(assays)))}")
if a.registry:
    reg = {}
    for line in Path(a.registry).read_text().splitlines()[1:]:
        c = line.split("\t")
        if len(c) >= 3: reg.setdefault(c[2], set()).add(c[0])
    for x in assays:
        if x not in reg: E.append(f"assay {x} is not in the workflow's assay registry")
        elif {"target_gene", "pcr_cond"} - reg[x]: W.append(f"assay {x}: the registry has no target_gene or pcr_cond; the FAIRe check may report it")
if E: sys.exit("ERROR: these files cannot be used for the demo:\n  - " + "\n  - ".join(E))

# ---- plan in the workflow's layout ---------------------------------------------------------------
lead, email = str(proj.get("recordedBy", "")).strip(), str(proj.get("project_contact", "")).strip()
project = dict(proj); project.update(PROJECT_DEFAULTS)
project["neg_cont_0_1"] = int(any(s["type"] == "field negative control" for s in S)); project["pos_cont_0_1"] = int(any(s["type"] == "positive control" for s in S))
plan = {"voyage_id": vid, "project": project, "assays": assays,
        "filters": {"sample_names": [s["name"] for s in sorted(Q, key=lambda s: s["fno"])], "first_filter_no": min(s["fno"] for s in Q)},
        "sample_defaults": sd,
        "wilderlab": {"ContactName": lead or "SYNTHETIC contact", "ContactEmail": email or "synthetic.demo@example.org", "Country": sd["geo_loc_name"].split(":")[0].strip(),
                      "AssayPanel": "Comprehensive marine panel", "DataOwner": str(proj.get("institution", "")) or "SYNTHETIC DEMO", "DataAvailability": "Private",
                      "EnvironmentType": "Marine", "BillingName": lead or "SYNTHETIC contact", "BillingEmail": email or "synthetic.demo@example.org",
                      "BillingAddress": "1 Synthetic Street", "ContactPhone": "0000 000 000"}}
(out / "plan.yaml").write_text("# Written by front_end_to_inputs.py from " + plan_f.name + ". SYNTHETIC demo: never submit its outputs.\n"
                               + yaml.safe_dump(plan, sort_keys=False, allow_unicode=True, default_flow_style=None, width=200))
with open(out / "filter_map.csv", "w", newline="") as fh:
    w = csv.writer(fh); w.writerow(["filter_no", "samp_name", "wilderlab_uid"]); w.writerows([s["fno"], s["name"], ""] for s in sorted(Q, key=lambda s: s["fno"]))
with open(out / "uids.csv", "w", newline="") as fh:
    w = csv.writer(fh); w.writerow(["samp_name", "wilderlab_uid"]); w.writerows([s["name"], s["uid"]] for s in S)
mf = out / "manual_samples.csv"
if M:
    with open(mf, "w", newline="") as fh:
        w = csv.writer(fh); w.writerow(["samp_name", "sample_type", "sampling_start_utc", "sampling_end_utc", "samp_size", "samp_size_unit", "wilderlab_uid", "decimalLatitude", "decimalLongitude", "samp_collect_device", "notes"])
        for s in M: w.writerow([s["name"], s["type"], f"{s['t0']:%Y-%m-%dT%H:%M:%SZ}", f"{s['t1']:%Y-%m-%dT%H:%M:%SZ}", s["vol"], "mL", "", "", "", "", "SYNTHETIC demo"])
elif mf.exists(): mf.unlink()

# ---- sampler log: one filtration per filter, at the times and volume shown in the front end -------
ts = lambda t: t.strftime(">%d-%m-%Y_%H-%M-%S:")
L = [f"{ts(Q[0]['t0'] - timedelta(hours=1))}  [3:INFO]         eMuS Controller", f"{ts(Q[0]['t0'] - timedelta(hours=1))}  [3:INFO]         Version 1.083_R"]
for s in Q:
    f, t1, t2 = s["fno"], s["t0"], s["t1"]; t0 = t1 - timedelta(seconds=34); secs = max(int((t2 - t1).total_seconds()), 60); mins = round(secs / 60)
    vol = float(s["vol"]) if s["vol"] else 4200.0; steps = max(secs // 20, 2)
    L += [f"{ts(t0)}  [4:SAMPLING_DBG] F: {f:2d}       - Extract Single Sample Start",
          f"{ts(t0)}  [4:SAMPLING_DBG]               DoInit: 0, Time(min): {mins}, Mode: Mission Sequenced",
          f"{ts(t0)}  [3:INFO]               V:  1 - Flush Routine Start",
          f"{ts(t1)}  [3:INFO]               V:  1 - Flush Routine End. Error: 0",
          f"{ts(t1)}  [3:INFO]               F: {f:2d} V:  1 - Filtration Routine Start",
          f"{ts(t1)}  [4:SAMPLING_DBG]               Target Time(min): {mins}"]
    for k in range(1, steps):
        t = t1 + timedelta(seconds=20 * k)
        L.append(f"{ts(t)}  [3:INFO]         Current Volume Measured: {vol * k / steps:.2f} ml, Average Flow Rate: {vol / secs * 60:.2f} ml/min")
        if k % 6 == 0: L.append(f"{ts(t)}  [3:INFO]         Inlet Fluid Pressure: 6.80 psi, 469.00 mbar, 15.{k % 10}0 degC")
    L += [f"{ts(t2)}  [3:INFO]         Final Volume: {vol:.2f} ml",
          f"{ts(t2)}  [4:SAMPLING_DBG] F: {f:2d} V:  1 - Volume actually sampled: {vol:g}mL",
          f"{ts(t2)}  [3:INFO]               F: {f:2d} V:  1 - Filtration Routine End. Error: 0",
          f"{ts(t2)}  [3:INFO]         F: {f:2d} V:  1 - Preservative Routine Start",
          f"{ts(t2 + timedelta(seconds=9))}  [3:INFO]         F: {f:2d} V:  1 - Preservative Routine End. Error: 0",
          f"{ts(t2 + timedelta(seconds=20))}  [4:SAMPLING_DBG] F: {f:2d}       - Extract Single Sample End. Error: 0"]
(out / "quokka.log").write_text("\n".join(L) + "\n")

# ---- vessel track: through each sample's position at the midpoint of its filtration ---------------
wp = sorted((s["t0"] + (s["t1"] - s["t0"]) / 2, s["lat"], s["lon"]) for s in S if s["lat"] is not None)
DLAT, DLON = -0.00125 / 30, 0.00020 / 30          # degrees per second when steaming south at about 9 knots


def pos(t):
    if t <= wp[0][0]: d = (t - wp[0][0]).total_seconds(); return wp[0][1] + DLAT * d, wp[0][2] + DLON * d
    if t >= wp[-1][0]: d = (t - wp[-1][0]).total_seconds(); return wp[-1][1] + DLAT * d, wp[-1][2] + DLON * d
    for (ta, la, lo), (tb, lb, lob) in zip(wp, wp[1:]):
        if ta <= t <= tb:
            f = (t - ta).total_seconds() / (tb - ta).total_seconds(); return la + (lb - la) * f, lo + (lob - lo) * f


first, last = min(s["t0"] for s in S) - timedelta(minutes=30), max(s["t1"] for s in S) + timedelta(minutes=30)
times = {first + timedelta(seconds=30 * i) for i in range(int((last - first).total_seconds() // 30) + 1)} | {w[0] for w in wp}
pts = "".join('<trkpt lat="%.6f" lon="%.6f"><time>%s</time></trkpt>' % (*pos(t), t.strftime("%Y-%m-%dT%H:%M:%SZ")) for t in sorted(times))
(out / "track.gpx").write_text('<?xml version="1.0"?><gpx xmlns="http://www.topografix.com/GPX/1/1" creator="SYNTHETIC DEMO"><trk><name>SYNTHETIC DEMO track</name><trkseg>'
                               + pts + "</trkseg></trk></gpx>\n")

sent = sorted({s["sent"] for s in S if s["sent"]})
(out / "vars.sh").write_text(f"id='{vid}'\nASSAYS='{','.join(use)}'\nDATE_SENT='{sent[0] if sent else ''}'\nHAS_MANUAL={'1' if M else '0'}\n"
                             f"LABSHEET='{lab_f.resolve()}'\nTRACKING_FE='{trk_f.resolve()}'\n")
say(f"Voyage {vid}: {proj.get('project_name', '')}")
say(f"Samples: {len(Q)} from the sampler, {len(M)} entered by hand or controls; {len(with_reads)} with read files in the archive")
for s in S: say(f"  {s['name']:<22} {s['type']:<24} barcode {s['uid']}  {s['t0']:%Y-%m-%d %H:%M}-{s['t1']:%H:%M} UTC  "
                + (f"{s['lat']:.5f}, {s['lon']:.5f}" if s["lat"] is not None else "no position") + (f"  {s['vol']} mL" if s["vol"] else ""))
say(f"Assays planned: {', '.join(assays)}; with reads in the archive: {', '.join(use)}")
say(f"Posted to the lab: {sent[0] if sent else 'not recorded in the front end'}")
for x in N: say("NOTE:", x)
for x in W: say("WARNING:", x)
say(f"Inputs for the workflow written to {out}/")
