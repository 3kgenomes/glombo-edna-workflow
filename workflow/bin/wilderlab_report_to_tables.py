#!/usr/bin/env python3
"""Stage 4a: Wilderlab results report (.xlsx) -> tables keyed by OUR sample names.

Results come back in columns named by Wilderlab UID (the kit/filter barcode). This step uses the
sample tracking table from Stage 3b to rename each UID column to our sample name.

Writes <prefix>_otu.csv (the 'full' sheet with UID columns renamed; the layout the FAIRe mapper reads),
<prefix>_samples.csv (the report's sample table plus our sample name), <prefix>_job.tsv (job details)
and <prefix>_lab_controls.csv (read counts of Wilderlab's own controls, kept out of the main table).
Stops if a result column cannot be tied to a sample without guessing.

Reads today's report layout (sheets metadata/full) and the proposed GLOMBO layout (sheets job/samples/full).
"""
import argparse, sys, warnings
import pandas as pd
warnings.simplefilter("ignore")
clean = lambda v: str(v).strip().replace(".0", "") if str(v).strip().replace(".0", "").isdigit() else str(v).strip()

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("report"); ap.add_argument("--tracking", required=True, help="<id>_sample_tracking.csv from Stage 3b (or the register of all voyages)")
ap.add_argument("--voyage-id", help="use only this voyage's rows of the tracking table")
ap.add_argument("--allow-other-uids", action="store_true", help="drop result columns for UIDs that are not ours instead of stopping (job shared with another voyage)")
ap.add_argument("--prefix", required=True)
a = ap.parse_args()

tr = pd.read_csv(a.tracking, dtype=str).fillna("")
if a.voyage_id: tr = tr[tr.voyage_id == a.voyage_id]
if tr.empty or tr.wilderlab_uid.duplicated().any() or tr.samp_name.duplicated().any():
    sys.exit("ERROR: tracking table is empty for this voyage, or has a UID or sample name twice (use --voyage-id with a register)")
name = dict(zip(tr.wilderlab_uid.map(clean), tr.samp_name))

xl = pd.ExcelFile(a.report)
if "samples" in xl.sheet_names:                                   # proposed GLOMBO layout
    st = xl.parse("samples", dtype=str).fillna("")
    j = xl.parse("job", dtype=str).fillna("") if "job" in xl.sheet_names else pd.DataFrame(columns=["Field", "Value"])
    job = dict(zip(j.iloc[:, 0].str.strip(), j.iloc[:, 1].str.strip()))
else:                                                             # current layout: job lines, then the sample table
    m = xl.parse("metadata", header=None, dtype=str).fillna("")
    hdr = next((i for i in range(len(m)) if m.iat[i, 0].strip() == "UID"), None)
    if hdr is None: sys.exit("ERROR: no 'UID' sample table in the report's metadata sheet")
    job = {m.iat[i, 0].strip().rstrip(":"): m.iat[i, 1].strip() for i in range(hdr) if m.iat[i, 0].strip().endswith(":")}
    st = m.iloc[hdr + 1:].copy(); st.columns = [c.strip() for c in m.iloc[hdr]]
st = st.loc[st.UID.astype(str).str.strip() != "", [c for c in st.columns if str(c).strip()]].copy()
st["UID"] = st.UID.map(clean)
for c in ("ClientSampleID", "EnvironmentType", "SampleType"):
    if c not in st.columns: st[c] = ""
is_ctrl = lambda r: (r.EnvironmentType.lower() == "control" or "control" in r.SampleType.lower() or "control" in r.ClientSampleID.lower())
st["samp_name"] = st.UID.map(name).fillna("")
st["role"] = ["sample" if r.samp_name else ("lab control" if is_ctrl(r) else "unknown") for r in st.itertuples()]

full = xl.parse("full", dtype=str)
full.columns = [clean(c) for c in full.columns]
missing = [c for c in ["Sequence", "Target", "ScientificName", "Rank", "TaxID"] if c not in full.columns]
if missing: sys.exit(f"ERROR: 'full' sheet lacks columns {missing}")
uids = [c for c in full.columns if c.isdigit()]
role = dict(zip(st.UID, st.role))
P = []
norow = [x for x in uids if x not in role]
if norow: P.append(f"result columns with no row in the report's sample table: {norow}")
unknown = [x for x in uids if role.get(x) == "unknown"]
if unknown and not a.allow_other_uids:
    P.append(f"result columns for UIDs that are not in the tracking table: {unknown} (another voyage in the same job? then add --allow-other-uids)")
if P: sys.exit("ERROR: report cannot be tied to samples:\n  - " + "\n  - ".join(P))
mine = [x for x in uids if role.get(x) == "sample"]; ctrl = [x for x in uids if role.get(x) == "lab control"]
if not mine: sys.exit("ERROR: none of the report's UIDs are in the tracking table")
for x in uids: full[x] = pd.to_numeric(full[x], errors="coerce").fillna(0).astype(int)
for r in st[st.role == "sample"].itertuples():                    # cross-check only: the UID decides
    if r.ClientSampleID and r.ClientSampleID != r.samp_name:
        print(f"NOTE: UID {r.UID} is {r.samp_name} in our tracking table but the report's ClientSampleID says '{r.ClientSampleID}'", file=sys.stderr)
absent = sorted(set(name) - set(mine))
if absent: print(f"NOTE: {len(absent)} tracked samples have no results in this report: {[name[x] for x in absent][:10]}", file=sys.stderr)
if unknown: print(f"NOTE: dropped {len(unknown)} result columns that belong to other submissions: {unknown[:10]}", file=sys.stderr)

desc = [c for c in full.columns if not c.isdigit()]
otu = full[desc + mine].rename(columns=name)
otu = otu[otu[[name[x] for x in mine]].sum(axis=1) > 0]            # sequences seen only in controls or other voyages
otu.to_csv(f"{a.prefix}_otu.csv", index=False)
lc = full.loc[full[ctrl].sum(axis=1) > 0, desc + ctrl] if ctrl else pd.DataFrame(columns=desc)
lc.to_csv(f"{a.prefix}_lab_controls.csv", index=False)
st.to_csv(f"{a.prefix}_samples.csv", index=False)
pd.DataFrame(sorted(job.items()), columns=["field", "value"]).to_csv(f"{a.prefix}_job.tsv", sep="\t", index=False)
print(f"JobID {job.get('JobID', '?')}: {len(mine)} samples matched by UID, {len(ctrl)} lab controls set aside ({len(lc)} sequences with reads in them), "
      f"{len(otu)} sequences, assays {sorted(otu.Target.unique())}", file=sys.stderr)
