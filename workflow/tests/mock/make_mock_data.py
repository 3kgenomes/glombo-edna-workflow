#!/usr/bin/env python3
"""Make a small MOCK dataset (2 samples, 2 assays) that exercises every stage.

Everything written here is synthetic and labelled MOCK. The ASV sequences, names and NCBI taxon
IDs are copied from a real Wilderlab example report so that taxonomy steps have real names to
match; sample details, positions, read files and accessions are invented.

  make_mock_data.py --wilderlab-example Wilder_lab_Example_Aquatic_Results.xlsx \
      --assay-values project_values_WL.tsv --outdir mock_inputs
"""
import argparse, gzip, hashlib, warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pandas as pd
warnings.simplefilter("ignore")

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--wilderlab-example", required=True)
ap.add_argument("--assay-values", required=True, help="term,value,assay table with Wilderlab assay details (e.g. FAIRe-Galaxy dev/faire_mapper_seames/project_values_WL.tsv)")
ap.add_argument("--assays", default="WV,CI"); ap.add_argument("--asvs-per-assay", type=int, default=12)
ap.add_argument("--outdir", required=True)
a = ap.parse_args()
out = Path(a.outdir); arc = out / "MOCK_wilderlab_archive"; (arc / "FASTQ").mkdir(parents=True, exist_ok=True)
assays = a.assays.split(",")
VOY, DAY, RUN, JOB, CTRL = "MOCK2027_V01", datetime(2027, 1, 10, tzinfo=timezone.utc), "9001", "999001", "100000"
SAMPLES = [dict(samp_name="MOCK2027-001", filter_no=1, uid="900001", start=DAY.replace(hour=2), src="760381"),
           dict(samp_name="MOCK2027-002", filter_no=2, uid="900002", start=DAY.replace(hour=4), src="766851")]

FIELD_CTRL = dict(samp_name="MOCK2027-C01", uid="900003", vol=1000, start=DAY.replace(hour=5))      # taken by hand, entered manually
pd.DataFrame([{"samp_name": FIELD_CTRL["samp_name"], "sample_type": "field negative control", "sampling_start_utc": f"{FIELD_CTRL['start']:%Y-%m-%dT%H:%M:%SZ}",
               "samp_size": FIELD_CTRL["vol"], "samp_size_unit": "mL", "wilderlab_uid": FIELD_CTRL["uid"], "notes": "MOCK control: clean water filtered on deck"}]
             ).to_csv(out / "MOCK_manual_samples.csv", index=False)

# 1. Quokka log, in the eMuS controller's format ------------------------------------------------
ts = lambda t: t.strftime(">%d-%m-%Y_%H-%M-%S:")
L = [f"{ts(DAY)}  [3:INFO]         eMuS Controller", f"{ts(DAY)}  [3:INFO]         Version 1.083_R"]
for s in SAMPLES:
    t0, f = s["start"], s["filter_no"]; t1 = t0 + timedelta(seconds=34); t2 = t1 + timedelta(minutes=30)
    s["fstart"], s["fend"], s["vol"] = t1, t2, 4300 + 37 * f
    L += [f"{ts(t0)}  [4:SAMPLING_DBG] F: {f:2d}       - Extract Single Sample Start",
          f"{ts(t0)}  [4:SAMPLING_DBG]               DoInit: 0, Time(min): 30, Mode: Mission Sequenced",
          f"{ts(t0)}  [3:INFO]               V:  1 - Flush Routine Start",
          f"{ts(t1)}  [3:INFO]               V:  1 - Flush Routine End. Error: 0",
          f"{ts(t1)}  [3:INFO]               F: {f:2d} V:  1 - Filtration Routine Start",
          f"{ts(t1)}  [4:SAMPLING_DBG]               Target Time(min): 30"]
    for k in range(1, 90):
        t = t1 + timedelta(seconds=20 * k)
        L.append(f"{ts(t)}  [3:INFO]         Current Volume Measured: {s['vol'] * k / 90:.2f} ml, Average Flow Rate: 144.00 ml/min")
        if k % 6 == 0: L.append(f"{ts(t)}  [3:INFO]         Inlet Fluid Pressure: 6.80 psi, 469.00 mbar, 17.{k % 10}0 degC")
    L += [f"{ts(t2)}  [3:INFO]         Final Volume: {s['vol']:.2f} ml",
          f"{ts(t2)}  [4:SAMPLING_DBG] F: {f:2d} V:  1 - Volume actually sampled: {s['vol']}mL",
          f"{ts(t2)}  [3:INFO]               F: {f:2d} V:  1 - Filtration Routine End. Error: 0",
          f"{ts(t2)}  [3:INFO]         F: {f:2d} V:  1 - Preservative Routine Start",
          f"{ts(t2 + timedelta(seconds=9))}  [3:INFO]         F: {f:2d} V:  1 - Preservative Routine End. Error: 0",
          f"{ts(t2 + timedelta(seconds=20))}  [4:SAMPLING_DBG] F: {f:2d}       - Extract Single Sample End. Error: 0"]
(out / "MOCK_quokka.log").write_text("\n".join(L) + "\n")
pd.DataFrame([{"filter_no": s["filter_no"], "samp_name": s["samp_name"], "wilderlab_uid": s["uid"]} for s in SAMPLES]).to_csv(out / "MOCK_filter_map.csv", index=False)

# 2. Vessel track (GPX, a fix every 30 s, steaming south-east off Tasmania at about 9 knots) ------
pts, t = [], DAY.replace(hour=1, minute=30)
for i in range(420):
    pts.append(f'<trkpt lat="{-43.20 - i * 0.00090:.6f}" lon="{147.60 + i * 0.00085:.6f}"><time>{t:%Y-%m-%dT%H:%M:%SZ}</time></trkpt>')
    t += timedelta(seconds=30)
(out / "MOCK_track.gpx").write_text('<?xml version="1.0"?><gpx xmlns="http://www.topografix.com/GPX/1/1" creator="MOCK"><trk><name>MOCK track</name><trkseg>'
                                    + "".join(pts) + "</trkseg></trk></gpx>\n")

# 3. Wilderlab-style results report (metadata / aggregated / full sheets) ---------------------------
full = pd.read_excel(a.wilderlab_example, sheet_name="full", dtype=str)
full.columns = [str(c) for c in full.columns]
keep = []
for assay in assays:
    d = full[full.Target == assay].copy()
    for s in SAMPLES: d[s["uid"]] = (pd.to_numeric(d[s["src"]]) // 40).astype(int)     # scaled down to keep read files small
    d = d[(d[[s["uid"] for s in SAMPLES]].sum(axis=1) > 0)]
    d = d.sort_values(SAMPLES[0]["uid"], ascending=False).head(a.asvs_per_assay)
    d[CTRL] = 0; d.iloc[0, d.columns.get_loc(CTRL)] = 3                         # Wilderlab's own negative control: a few reads of one ASV
    d[FIELD_CTRL["uid"]] = 0; d.iloc[1, d.columns.get_loc(FIELD_CTRL["uid"])] = 2  # our field control: a little carry-over of another ASV
    keep.append(d[["Sequence", "Target", "ScientificName", "Rank", "TaxID", "CommonName", "Group", CTRL, FIELD_CTRL["uid"]] + [s["uid"] for s in SAMPLES]])
full_m = pd.concat(keep, ignore_index=True)
agg = full_m.groupby(["ScientificName", "Rank", "TaxID", "CommonName", "Group"], dropna=False)[[CTRL, FIELD_CTRL["uid"]] + [s["uid"] for s in SAMPLES]].sum().reset_index()
meta = [["Wilderlab Sample Batch Metadata (MOCK)"], [], ["JobID:", JOB], ["SubmissionDate:", "2027-01-20"], ["AccountName:", "MOCK"],
        ["JobReference:", VOY], ["NumberOfSamples:", len(SAMPLES)], ["AssayPanel:", "MOCK two-assay panel"], ["MakeDataPublic:", "TRUE"],
        ["MethodsLink:", "https://doi.org/10.5281/zenodo.21288920"], [],
        ["UID", "ClientSampleID", "CollectedBy", "CollectionDate", "Latitude", "Longitude", "VolumeFilteredML", "EnvironmentType", "ClientNotes", "Assays"]]
meta.append([CTRL, "Wilderlab internal negative control", "", "", "", "", "", "Control", "", ",".join(assays)])
meta.append([FIELD_CTRL["uid"], FIELD_CTRL["samp_name"], "MOCK", "2027-01-10", "", "", FIELD_CTRL["vol"], "Control", "field negative control", ",".join(assays)])
for s in SAMPLES:
    meta.append([s["uid"], s["samp_name"], "MOCK", "2027-01-10", "", "", s["vol"], "Marine", "MOCK sample", ",".join(assays)])
with pd.ExcelWriter(out / "MOCK_wilderlab_results.xlsx") as xw:
    pd.DataFrame(meta).to_excel(xw, sheet_name="metadata", index=False, header=False)
    agg.to_excel(xw, sheet_name="aggregated", index=False); full_m.to_excel(xw, sheet_name="full", index=False)

# 4. FASTQ archive in Wilderlab's layout: Sample_metadata.csv, QAQC.csv, FASTQ/<run>_<assay>_<uid>_<iid>.fq.gz ----
# single-end, one file per sample (and control) and assay; reads = each ASV repeated by its count
md5, rows, smeta, qaqc, iid = [], [], [], [], 31190000
for uid, sname in [(CTRL, None), (FIELD_CTRL["uid"], FIELD_CTRL["samp_name"])] + [(s["uid"], s["samp_name"]) for s in SAMPLES]:
    for assay in assays:
        iid += 1; name = f"{RUN}_{assay}_{uid}_{iid}.fq.gz"; n = 0
        with gzip.GzipFile(arc / "FASTQ" / name, "wb", mtime=0) as fh:
            for _, r in full_m[full_m.Target == assay].iterrows():
                for _k in range(int(r[uid])):
                    n += 1; fh.write(f"@MOCK:{uid}:{assay}:{n}\n{r.Sequence}\n+\n{'I' * len(r.Sequence)}\n".encode())
        h = hashlib.md5((arc / "FASTQ" / name).read_bytes()).hexdigest(); md5.append(f"{h}  {name}"); lib = f"WLSR{RUN}_{assay}_{uid}_{iid}"
        smeta.append({"sample_name": f"WLUID{uid}_{JOB}", "library_ID": lib, "title": "MOCK amplicon sequencing of environmental DNA sample",
                      "library_strategy": "AMPLICON", "library_source": "GENOMIC", "library_selection": "PCR", "library_layout": "single",
                      "platform": "ILLUMINA", "instrument_model": "Illumina MiSeq i100 Plus",
                      "design_description": "Fusion-tag single-step PCR library preparation", "filetype": "fastq", "filename": name})
        qaqc.append({"iid": iid, "uid": uid, "run": RUN, "primerset": assay, "input": n, "filtered": n, "denoisedf": n, "nonchim": n})
        if sname: rows.append({"lib_id": lib, "samp_name": sname, "assay_name": assay, "seq_run_id": RUN, "filename": name,
                               "checksum_filename": h, "input_read_count": n})
(arc / "FASTQ" / "md5sum.txt").write_text("\n".join(md5) + "\n")
pd.DataFrame(smeta).to_csv(arc / "Sample_metadata.csv", index=False); pd.DataFrame(qaqc).to_csv(arc / "QAQC.csv", index=False)
(arc / "README.txt").write_text("MOCK archive in the layout of a Wilderlab FASTQ archive. Not real data.\n")
pd.DataFrame(rows).to_csv(out / "MOCK_library_sheet.csv", index=False)      # what Stage 4a should derive from the archive

# 5. Project values and sample defaults ------------------------------------------------------------
pv = pd.read_csv(a.assay_values, sep="\t", dtype=str).fillna("")
pv = pv[(pv.assay == "") | pv.assay.isin(assays)]
pv = pv[~pv.term.isin(["project_name", "project_contact", "otu_final_description"])]
head = pd.DataFrame([("project_name", "MOCK eDNA voyage for workflow testing (not real data)"), ("project_contact", "mock.contact@example.org"),
                     ("recordedBy", "Mock Person"), ("institution", "MOCK"), ("neg_cont_0_1", "0"), ("pos_cont_0_1", "0"),
                     ("license", "CC BY 4.0"), ("checksum_method", "MD5"),
                     ("otu_final_description", "MOCK table: ASVs copied from a Wilderlab example report, counts scaled down")],
                    columns=["term", "value"]).assign(assay="")
pd.concat([head, pv[["term", "value", "assay"]]]).to_csv(out / "MOCK_project_values.tsv", sep="\t", index=False)
pd.DataFrame([("samp_category", "sample"), ("geo_loc_name", "Australia: Tasman Sea"), ("env_broad_scale", "marine biome [ENVO:00000447]"),
              ("env_local_scale", "sea surface layer [ENVO:01001581]"), ("env_medium", "sea water [ENVO:00002149]"),
              ("samp_store_temp", "-80"), ("samp_store_sol", "other: CTAB buffer"), ("size_frac", "0.45"),
              ("filter_material", "polyethersulfone"),
              ("minimumDepthInMeters", "5"), ("maximumDepthInMeters", "5")], columns=["term", "value"]).to_csv(out / "MOCK_sample_defaults.tsv", sep="\t", index=False)
(out / "README_MOCK.txt").write_text("MOCK test data made by tests/mock/make_mock_data.py. Not real observations. Do not submit anywhere.\n")
print(f"mock inputs in {out}: {len(SAMPLES)} samples, assays {assays}, {len(full_m)} ASVs, {len(rows)} read files")
