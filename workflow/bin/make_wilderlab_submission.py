#!/usr/bin/env python3
"""Stage 3b: sample tracking table and Wilderlab sample submission sheet (filters).

The Wilderlab kit/UID barcode on each filter is the key Wilderlab reports results under, so this
step ties every sample name to its UID and keeps that record.

Writes to --outdir:
  <id>_sample_tracking.csv            one row per filter: voyage, sample name, Quokka position, Wilderlab UID,
                                      date, position, volume. KEEP THIS FILE: Stage 4 needs it to read the results.
  <id>_Wilderlab_SampleSubmission.xlsx   Wilderlab's own template, filled in (only with --template)
With --register FILE the rows are also added to one running table for all voyages, and a UID that
was already used for a different sample stops the run.

--uids is a CSV with columns samp_name,wilderlab_uid (the filter map from Stage 1 works as it is).
"""
import argparse, shutil, sys, warnings
from datetime import date
from pathlib import Path
import pandas as pd, yaml
warnings.simplefilter("ignore")
COLS = ["voyage_id", "samp_name", "sample_type", "filter_no", "wilderlab_uid", "eventDate", "decimalLatitude", "decimalLongitude",
        "samp_size", "samp_size_unit", "qc_flags", "date_sent", "wilderlab_job_id"]

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--samples", required=True, help="Stage 2 sample table")
ap.add_argument("--uids", help="CSV with samp_name,wilderlab_uid (not needed for samples whose UID is already in the sample table)")
ap.add_argument("--plan", required=True, help="voyage plan YAML (voyage_id and the 'wilderlab' job section)")
ap.add_argument("--template", help="Wilderlab_SampleSubmissionTemplate.xlsx")
ap.add_argument("--register", help="running tracking table for all voyages (created if absent)")
ap.add_argument("--date-sent", default="", help="YYYY-MM-DD the filters were posted (can be added later by re-running)")
ap.add_argument("--outdir", required=True)
a = ap.parse_args()
p = yaml.safe_load(Path(a.plan).read_text()) or {}; vid = str(p["voyage_id"]); job = p.get("wilderlab") or {}
s = pd.read_csv(a.samples, dtype=str).fillna("")
if "sample_type" not in s.columns: s["sample_type"] = "sample"
u = pd.read_csv(a.uids, dtype=str).fillna("") if a.uids else pd.DataFrame(columns=["samp_name", "wilderlab_uid"])
if not {"samp_name", "wilderlab_uid"} <= set(u.columns): sys.exit("ERROR: --uids needs columns samp_name and wilderlab_uid")
u = u[["samp_name", "wilderlab_uid"]]
if "wilderlab_uid" in s.columns:                 # hand-entered samples and controls bring their own UID
    own = s.loc[s.wilderlab_uid != "", ["samp_name", "wilderlab_uid"]]
    both = sorted(set(own.samp_name) & set(u.samp_name[u.wilderlab_uid != ""]))
    if both: sys.exit(f"ERROR: UID given both in the sample table and in --uids for {both}")
    u = pd.concat([u[~u.samp_name.isin(own.samp_name)], own], ignore_index=True)
    s = s.drop(columns="wilderlab_uid")
u["wilderlab_uid"] = u.wilderlab_uid.str.strip().str.replace(r"\.0$", "", regex=True)
E = []
blank = sorted(u.samp_name[u.wilderlab_uid == ""])
if blank: E.append(f"{len(blank)} samples have no wilderlab_uid yet: {blank[:8]}")
bad = sorted(x for x in u.wilderlab_uid if x and not (x.isdigit() and len(x) in (5, 6)))
if bad: E.append(f"UIDs must be the 5 or 6 digit number on the kit: {bad[:8]}")
filled = u[u.wilderlab_uid != ""]
dup = sorted(filled.wilderlab_uid[filled.wilderlab_uid.duplicated(keep=False)].unique())
if dup: E.append(f"UID entered for more than one sample: {dup}")
if u.samp_name.duplicated().any(): E.append(f"sample listed twice in --uids: {sorted(u.samp_name[u.samp_name.duplicated()].unique())}")
unknown = sorted(set(u.samp_name) - set(s.samp_name)); nouid = sorted(set(s.samp_name) - set(u.samp_name))
if unknown: E.append(f"samples in --uids that are not in the sample table: {unknown[:8]}")
if nouid: E.append(f"samples in the sample table with no row in --uids: {nouid[:8]}")
nopos = (s.decimalLatitude == "") & (s.sample_type == "sample")
if nopos.any(): E.append(f"{int(nopos.sum())} samples have no position; fix Stage 2 first")
if a.date_sent:
    try: date.fromisoformat(a.date_sent)
    except ValueError: E.append(f"--date-sent must be YYYY-MM-DD, got '{a.date_sent}'")
if E: sys.exit("ERROR: sample tracking cannot be written:\n  - " + "\n  - ".join(E))

t = s.merge(u[["samp_name", "wilderlab_uid"]], on="samp_name")
t["voyage_id"] = vid; t["date_sent"] = a.date_sent; t["wilderlab_job_id"] = ""
for c in COLS:
    if c not in t.columns: t[c] = ""
t = t[COLS]
out = Path(a.outdir); out.mkdir(parents=True, exist_ok=True)
if a.register:
    reg = pd.read_csv(a.register, dtype=str).fillna("") if Path(a.register).exists() else pd.DataFrame(columns=COLS)
    other = reg[~((reg.voyage_id == vid) & reg.samp_name.isin(t.samp_name))]
    clash = other[other.wilderlab_uid.isin(t.wilderlab_uid)]
    if len(clash):
        sys.exit("ERROR: these UIDs are already in the register for other samples:\n" + clash[["voyage_id", "samp_name", "wilderlab_uid"]].to_string(index=False))
    old = reg[(reg.voyage_id == vid)].set_index("samp_name")
    for c in ("date_sent", "wilderlab_job_id"):          # keep what was recorded earlier unless given again
        keep = t.samp_name.map(old[c]) if len(old) else pd.Series("", index=t.index)
        t[c] = t[c].where(t[c] != "", keep.fillna(""))
    pd.concat([other, t]).sort_values(["voyage_id", "samp_name"]).to_csv(a.register, index=False)
t.to_csv(out / f"{vid}_sample_tracking.csv", index=False)
msg = f"{len(t)} samples tracked for {vid}"

if a.template:
    import openpyxl
    miss = [k for k in ("ContactName", "ContactEmail", "Country", "AssayPanel") if not str(job.get(k) or "").strip()]
    if miss: sys.exit(f"ERROR: plan section 'wilderlab' lacks required fields: {miss}")
    f = out / f"{vid}_Wilderlab_SampleSubmission.xlsx"; shutil.copy(a.template, f)
    wb = openpyxl.load_workbook(f)
    need = {"Job metadata", "Sample metadata", "Extra metadata"} - set(wb.sheetnames)
    if need: sys.exit(f"ERROR: template lacks sheets {sorted(need)}; is this the filter (not extract) submission template?")
    jm = wb["Job metadata"]; vals = dict(job); vals.setdefault("JobReference", vid)
    for row in jm.iter_rows(min_row=1, max_row=jm.max_row, max_col=2):
        key = str(row[0].value or "").strip()
        if key in vals and str(vals[key]).strip(): row[1].value = vals[key]
        elif isinstance(row[1].value, str) and row[1].value.strip() in ("Required", "Optional", "If known"): row[1].value = None
    sm = wb["Sample metadata"]; head = {str(c.value).strip(): c.column for c in sm[1] if c.value}
    want = ["Kit or UID number", "Site ID", "Reference", "Collector", "Date collected", "Latitude", "Longitude", "Sample amount",
            "Sampling depth", "Environment type", "Extra notes"]
    if [h for h in want if h not in head]: sys.exit(f"ERROR: template 'Sample metadata' lacks columns {[h for h in want if h not in head]}")
    depth = (p.get("sample_defaults") or {}).get("minimumDepthInMeters", 0)
    collector = job.get("Collector") or (p.get("project") or {}).get("recordedBy", "")
    for i, x in enumerate(t.itertuples(index=False), start=2):       # row 2 holds the template's example text
        vol = f"{float(x.samp_size):g} {x.samp_size_unit or 'mL'}" if x.samp_size else ""
        ctrl = x.sample_type != "sample"
        put = {"Kit or UID number": int(x.wilderlab_uid), "Site ID": vid, "Reference": x.samp_name, "Collector": collector,
               "Date collected": date.fromisoformat(x.eventDate[:10]), "Latitude": None if ctrl else float(x.decimalLatitude),
               "Longitude": None if ctrl else float(x.decimalLongitude), "Sample amount": vol, "Sampling depth": 0 if ctrl else float(depth),
               "Environment type": "Control" if ctrl else job.get("EnvironmentType", "Marine"),
               "Extra notes": "; ".join(v for v in (x.sample_type if ctrl else "", x.qc_flags) if v)}
        for name, v in put.items(): sm.cell(i, head[name]).value = v
        sm.cell(i, head["Date collected"]).number_format = "yyyy-mm-dd"
    em = wb["Extra metadata"]; r = 2                                   # our own identifiers travel with each UID
    for x in t.itertuples(index=False):
        for k, v in (("voyage_id", vid), ("sample_type", x.sample_type), ("quokka_filter_no", x.filter_no), ("sampling_interval_utc", x.eventDate)):
            if str(v) != "":
                em.cell(r, 1).value = int(x.wilderlab_uid); em.cell(r, 2).value = k; em.cell(r, 3).value = str(v); r += 1
    for rr in range(r, 3): [setattr(em.cell(rr, c), "value", None) for c in (1, 2, 3)]
    wb.save(f); msg += f"; submission sheet {f.name}"
print(msg + (f"; register {a.register}" if a.register else ""), file=sys.stderr)
