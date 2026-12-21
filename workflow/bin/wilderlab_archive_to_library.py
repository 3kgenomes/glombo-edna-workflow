#!/usr/bin/env python3
"""Stage 4a: Wilderlab FASTQ archive -> library sheet keyed by OUR sample names.

Reads the archive Wilderlab prepares for SRA (unzipped folder or .zip) holding Sample_metadata.csv,
QAQC.csv and FASTQ/<run>_<assay>_<uid>_<iid>.fq.gz, joins the two tables on the library number (iid),
and uses the sample tracking table to turn each UID into our sample name.

Writes <prefix>_library.csv (one row per read file: lib_id, samp_name, assay_name, seq_run_id, filename,
checksum_filename, input_read_count, output_read_count) and <prefix>_lab_control_libraries.csv.
MD5 checksums are computed when the FASTQ files are present.
"""
import argparse, hashlib, io, sys, zipfile
from pathlib import Path
import pandas as pd

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("archive"); ap.add_argument("--tracking", required=True); ap.add_argument("--voyage-id")
ap.add_argument("--expect-run", help="stop unless this is the only sequencing run in the archive")
ap.add_argument("--allow-other-uids", action="store_true"); ap.add_argument("--prefix", required=True)
a = ap.parse_args()
src = Path(a.archive); z = zipfile.ZipFile(src) if src.is_file() else None
def find(name):
    if z:
        hit = [n for n in z.namelist() if n.split("/")[-1] == name]
        return hit[0] if hit else None
    hit = sorted(src.rglob(name)); return hit[0] if hit else None
def table(name):
    f = find(name)
    if f is None: sys.exit(f"ERROR: {name} not found in {src}")
    return pd.read_csv(io.BytesIO(z.read(f)) if z else f, dtype=str).fillna("")
def md5(name):
    f = find(name)
    if f is None: return ""
    h = hashlib.md5()
    with (z.open(f) if z else open(f, "rb")) as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""): h.update(chunk)
    return h.hexdigest()

sm, qa = table("Sample_metadata.csv"), table("QAQC.csv")
sm["iid"] = sm.filename.str.extract(r"_(\d+)\.f(?:ast)?q(?:\.gz)?$")[0]
if sm.iid.isna().any(): sys.exit(f"ERROR: file names without a library number: {sm.filename[sm.iid.isna()].tolist()[:5]}")
d = sm.merge(qa, on="iid", how="left", indicator=True)
if (d._merge != "both").any(): sys.exit(f"ERROR: files with no row in QAQC.csv: {d.filename[d._merge != 'both'].tolist()[:5]}")
extra = sorted(set(qa.iid) - set(sm.iid))
if extra: print(f"NOTE: {len(extra)} QAQC rows have no read file in Sample_metadata.csv (libraries with no reads?): iid {extra[:8]}", file=sys.stderr)

tr = pd.read_csv(a.tracking, dtype=str).fillna("")
if a.voyage_id: tr = tr[tr.voyage_id == a.voyage_id]
name = dict(zip(tr.wilderlab_uid, tr.samp_name))
d["samp_name"] = d.uid.map(name).fillna("")
ctrl = (d.samp_name == "") & (d.uid.str.fullmatch("10+") | d.sample_name.isin(sm.sample_name[sm.sample_name.str.contains("WLUID10+_")]))
if "title" in d.columns: ctrl |= (d.samp_name == "") & d.title.str.contains("control", case=False)
unknown = sorted(d.uid[(d.samp_name == "") & ~ctrl].unique())
if unknown and not a.allow_other_uids:
    sys.exit(f"ERROR: read files for UIDs that are neither in the tracking table nor Wilderlab controls: {unknown[:10]} "
             "(another voyage in the same job? then add --allow-other-uids)")
runs = sorted(d.run.unique())
if a.expect_run and runs != [a.expect_run]: sys.exit(f"ERROR: archive holds sequencing run(s) {runs}, expected only '{a.expect_run}'")
d["checksum_filename"] = [md5(f) for f in d.filename]
out = pd.DataFrame({"lib_id": d.library_ID, "samp_name": d.samp_name, "assay_name": d.primerset, "seq_run_id": d.run, "filename": d.filename,
                    "checksum_filename": d.checksum_filename, "input_read_count": d.input, "output_read_count": d.nonchim, "wilderlab_uid": d.uid})
mine = out[out.samp_name != ""]
if mine.empty: sys.exit("ERROR: no read file in the archive belongs to a tracked sample")
mine.drop(columns="wilderlab_uid").to_csv(f"{a.prefix}_library.csv", index=False)
out[ctrl.values].drop(columns="samp_name").to_csv(f"{a.prefix}_lab_control_libraries.csv", index=False)
multi = mine.groupby(["samp_name", "assay_name"]).size(); multi = multi[multi > 1]
if len(multi): print(f"NOTE: {len(multi)} sample/assay pairs have more than one read file (replicates or re-runs); ask the lab which, "
                     f"e.g. {list(multi.index[:3])}", file=sys.stderr)
nomd5 = int((mine.checksum_filename == "").sum())
if nomd5: print(f"NOTE: {nomd5} read files were not found, so they have no checksum", file=sys.stderr)
print(f"{len(mine)} read files for {mine.samp_name.nunique()} samples, assays {sorted(mine.assay_name.unique())}, run(s) {runs}; "
      f"{int(ctrl.sum())} control files set aside", file=sys.stderr)
