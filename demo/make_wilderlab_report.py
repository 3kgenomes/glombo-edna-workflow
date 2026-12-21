#!/usr/bin/env python3
"""
make_wilderlab_report.py - build a Wilderlab-style results report (xlsx) from a
Wilderlab FASTQ archive, for DEMO / TEST use of the eDNA publication workflow.

This is NOT Wilderlab's pipeline. It imitates the layout of their results report
(sheets: metadata, aggregated, full) so the workflow has a report whose UIDs,
sequences and read counts agree with the FASTQ files it is given.

What it does
  1. Reads every FASTQ/<run>_<assay>_<uid>_<iid>.fq.gz in the archive (zip or folder).
  2. Per file: counts identical reads, then folds likely sequencing errors
     (1 mismatch, same length, parent at least --fold-ratio times more abundant)
     into their parent sequence. A simple stand-in for DADA2.
  3. Adds the files of one UID + assay together (some have two files per assay).
  4. Removes sequences that are as abundant in Wilderlab's own negative control
     (UID 100000) as in the client samples (internal standards / lab background).
  5. Names each sequence by EXACT match to the sequences in a reference report
     (Wilderlab's example report). Everything else is "Unidentified", TaxID 1,
     written the same way Wilderlab writes it.
  6. Takes the sample details for the metadata sheet from a filled Wilderlab
     sample submission sheet (the one sent to Wilderlab with the filters):
     their Excel template, or a CSV with the same sample columns.

Needs: Python 3.9+, openpyxl.

Example
  python make_wilderlab_report.py \
      --archive WLM615159_260913.zip \
      --taxonomy-ref Wilder_lab_Example_Aquatic_Results.xlsx \
      --submission SYNTHETIC_DEMO_Wilderlab_submission_job615159.xlsx \
      --out-dir demo_out
"""
import argparse
import collections
import csv
import datetime
import gzip
import io
import os
import re
import sys
import warnings
import zipfile

import openpyxl

warnings.filterwarnings("ignore", category=UserWarning)

LAB_CONTROL_UID = "100000"
FASTQ_NAME = re.compile(r"^(?P<run>[^_]+)_(?P<assay>[^_]+)_(?P<uid>\d{5,6})_(?P<iid>\d+)\.f(ast)?q\.gz$")
ASSAY_ORDER = ["WV", "RV", "LM", "LX", "CI", "HD", "BU", "UM", "GC", "GD", "MC", "MA", "WG", "BE", "MZ", "BX", "GF"]
LINEAGE = ["Domain", "Kingdom", "Phylum", "Class", "Order", "Family", "Genus"]
UNIDENTIFIED = ("Unidentified", "no rank", 1, "Unidentified", "Other")


# ---------------------------------------------------------------- reading
def iter_fastq_files(archive):
    """Yield (file name, binary handle) for every FASTQ file in a zip or folder."""
    if os.path.isdir(archive):
        for root, _dirs, files in os.walk(archive):
            for name in sorted(files):
                if FASTQ_NAME.match(name):
                    with open(os.path.join(root, name), "rb") as fh:
                        yield name, fh
    else:
        with zipfile.ZipFile(archive) as zf:
            for member in sorted(zf.namelist()):
                name = os.path.basename(member)
                if FASTQ_NAME.match(name):
                    with zf.open(member) as fh:
                        yield name, io.BytesIO(fh.read())


def count_reads(handle):
    counts = collections.Counter()
    with gzip.open(handle, "rt") as fh:
        for i, line in enumerate(fh):
            if i % 4 == 1:
                counts[line.strip().upper()] += 1
    return counts


def fold_errors(counts, ratio):
    """Fold 1-mismatch variants into a parent that is >= ratio times more abundant."""
    parents = {}      # sequence -> folded count
    masks = {}        # sequence with one position masked -> parent sequence
    for seq, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        parent = None
        for i in range(len(seq)):
            cand = masks.get(seq[:i] + "." + seq[i + 1:])
            if cand is not None and counts[cand] >= ratio * n:
                parent = cand
                break
        if parent is not None:
            parents[parent] += n
        else:
            parents[seq] = n
            for i in range(len(seq)):
                masks.setdefault(seq[:i] + "." + seq[i + 1:], seq)
    return parents


# ---------------------------------------------------------------- reference
def load_reference(path):
    """Sequence -> names, and TaxID -> lineage, from a Wilderlab report."""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    by_seq, lineage = {}, {}
    rows = wb["full"].iter_rows(values_only=True)
    head = [str(c) for c in next(rows)]
    ix = [head.index(c) for c in ("Sequence", "Target", "ScientificName", "Rank", "TaxID", "CommonName", "Group")]
    for r in rows:
        seq, target, name, rank, taxid, common, group = (r[i] for i in ix)
        if not seq or name == "Unidentified":
            continue
        by_seq[(str(target), str(seq).upper())] = (name, rank, int(taxid), common or "", group or "")
    rows = wb["aggregated"].iter_rows(values_only=True)
    head = [str(c) for c in next(rows)]
    t = head.index("TaxID")
    lix = [head.index(c) for c in LINEAGE]
    for r in rows:
        if r[t] is not None:
            lineage[int(r[t])] = tuple(r[i] for i in lix)
    methods = ""
    for r in wb["metadata"].iter_rows(values_only=True):
        if r and str(r[0] or "").strip() == "MethodsLink:":
            methods = str(r[1] or "").strip()
    return by_seq, lineage, methods


# ---------------------------------------------------------------- submission sheet
def clean(v):
    if v is None:
        return ""
    if isinstance(v, (datetime.datetime, datetime.date)):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def load_submission(path):
    """Job values and per-UID sample details from a filled Wilderlab submission sheet.

    Reads Wilderlab's Excel template (sheets 'Job metadata' and 'Sample metadata') or a CSV with
    the columns of its 'Sample metadata' sheet (the front end's "Submission sheet (CSV)").
    """
    job, samples = {}, {}
    if not path:
        return job, samples
    if path.lower().endswith(".csv"):
        with open(path, newline="", encoding="utf-8-sig") as fh:
            table = [[clean(c) for c in r] for r in csv.reader(fh)]
    else:
        wb = openpyxl.load_workbook(path, data_only=True)
        for r in wb["Job metadata"].iter_rows(values_only=True):
            if r and r[0]:
                v = clean(r[1]) if len(r) > 1 else ""
                job[clean(r[0])] = "" if v in ("Required", "Optional", "If known", "None") else v
        table = [[clean(c) for c in r] for r in wb["Sample metadata"].iter_rows(values_only=True)]
    head = table[0]
    for r in table[1:]:
        rec = dict(zip(head, r))
        uid = rec.get("Kit or UID number", "")
        if not re.fullmatch(r"\d{5,6}", uid):
            continue                      # blank rows and the "Eg:" example row
        if uid in samples:
            sys.exit(f"ERROR: UID {uid} appears twice in the submission sheet")
        vol = re.sub(r"\s*m[lL]\s*$", "", rec.get("Sample amount", ""))
        job.setdefault("JobReference", rec.get("Site ID", ""))
        samples[uid] = {
            # our sample name travels in Reference, the voyage in Site ID
            "ClientSampleID": rec.get("Reference", "") or rec.get("Site ID", ""),
            "CollectedBy": rec.get("Collector", ""),
            "CollectionDate": rec.get("Date collected", ""),
            "Latitude": rec.get("Latitude", ""),
            "Longitude": rec.get("Longitude", ""),
            "VolumeFilteredML": vol,
            "EnvironmentType": rec.get("Environment type", ""),
            "ClientNotes": rec.get("Extra notes", ""),
        }
    return job, samples


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--archive", required=True, help="Wilderlab FASTQ archive (zip or unzipped folder)")
    ap.add_argument("--taxonomy-ref", required=True, help="Wilderlab report (xlsx) used to name sequences by exact match")
    ap.add_argument("--submission", help="filled Wilderlab sample submission sheet (xlsx)")
    ap.add_argument("--out-dir", default=".")
    ap.add_argument("--job-id", help="default: digits after WLM in the archive name")
    ap.add_argument("--min-reads", type=int, default=5, help="smallest read count kept per sample (Wilderlab's example: 5)")
    ap.add_argument("--fold-ratio", type=float, default=4.0, help="parent/variant abundance ratio for error folding")
    ap.add_argument("--control-ratio", type=float, default=0.5,
                    help="drop a sequence if lab-control reads >= this x its client-sample reads")
    ap.add_argument("--include-lab-control", action="store_true", help="add UID 100000 as a column (Wilderlab does not)")
    ap.add_argument("--assays", help="comma-separated assay codes to report (default: every assay in the archive)")
    ap.add_argument("--methods-link", help="MethodsLink value (default: the one in the --taxonomy-ref report)")
    ap.add_argument("--submission-date", default="", help="YYYY-MM-DD the filters were sent")
    ap.add_argument("--label", default="SYNTHETIC_DEMO", help="prefix for output file names")
    a = ap.parse_args()

    job_id = a.job_id
    if not job_id:
        m = re.search(r"WLM(\d+)", os.path.basename(os.path.normpath(a.archive)))
        job_id = m.group(1) if m else "UNKNOWN"

    # 1-3. read, fold errors, add files together
    counts = collections.defaultdict(collections.Counter)    # (assay, seq) -> {uid: reads}
    assays_of = collections.defaultdict(list)
    qa = []
    wanted = {x.strip() for x in a.assays.split(",") if x.strip()} if a.assays else set()
    skipped = set()
    for name, fh in iter_fastq_files(a.archive):
        m = FASTQ_NAME.match(name)
        if wanted and m["assay"] not in wanted:
            skipped.add(m["assay"])
            continue
        raw = count_reads(fh)
        folded = fold_errors(raw, a.fold_ratio)
        for seq, n in folded.items():
            counts[(m["assay"], seq)][m["uid"]] += n
        if m["assay"] not in assays_of[m["uid"]]:
            assays_of[m["uid"]].append(m["assay"])
        qa.append({"filename": name, "run": m["run"], "assay": m["assay"], "uid": m["uid"], "iid": m["iid"],
                   "reads": sum(raw.values()), "unique_sequences": len(raw), "sequences_after_folding": len(folded)})
        print(f"  read {name}: {sum(raw.values())} reads, {len(folded)} sequences")
    if skipped:
        print(f"  assays in the archive that were not requested, left out: {', '.join(sorted(skipped))}")
    if wanted - {q["assay"] for q in qa}:
        print(f"  assays requested with no read files in the archive: {', '.join(sorted(wanted - {q['assay'] for q in qa}))}")
    if not qa:
        sys.exit("ERROR: no FASTQ files named <run>_<assay>_<uid>_<iid>.fq.gz found")

    client_uids = sorted(u for u in assays_of if u != LAB_CONTROL_UID)
    job, sub = load_submission(a.submission)
    if a.submission:
        missing = [u for u in client_uids if u not in sub]
        extra = [u for u in sub if u not in client_uids]
        if missing:
            print(f"WARNING: UIDs with reads but not in the submission sheet, left out: {', '.join(missing)}")
        if not [u for u in sub if u in assays_of]:
            sys.exit("ERROR: none of the barcodes on the submission sheet has read files in this archive: " + ", ".join(sub))
        if extra:
            print(f"WARNING: UIDs in the submission sheet with no reads: {', '.join(extra)}")
        client_uids = [u for u in sub if u in assays_of]               # only samples on the sheet are reported
    columns = client_uids + ([LAB_CONTROL_UID] if a.include_lab_control and LAB_CONTROL_UID in assays_of else [])

    # 4-5. lab-control filter, threshold, names
    ref, lineage, ref_methods = load_reference(a.taxonomy_ref)
    rows, removed = [], []
    for (assay, seq), per_uid in counts.items():
        ctrl = per_uid.get(LAB_CONTROL_UID, 0)
        client = sum(per_uid.get(u, 0) for u in client_uids)
        tax = ref.get((assay, seq), UNIDENTIFIED)
        if ctrl and ctrl >= a.control_ratio * client:
            if ctrl >= a.min_reads:
                removed.append([seq, assay, tax[0], ctrl, client])
            if not a.include_lab_control:
                continue
        vals = [per_uid.get(u, 0) if per_uid.get(u, 0) >= a.min_reads else 0 for u in columns]
        if any(vals):
            rows.append((seq, assay) + tax + tuple(vals))
    rows.sort(key=lambda r: (-sum(r[7:]), r[1], r[0]))

    agg = {}
    for r in rows:
        key = r[4]
        if key not in agg:
            agg[key] = [r[2], r[3], r[4], r[5], r[6]] + list(lineage.get(key, (None,) * len(LINEAGE))) + [0] * len(columns)
        for i, v in enumerate(r[7:]):
            agg[key][12 + i] += v
    agg_rows = sorted(agg.values(), key=lambda r: (r[0] == "Unidentified", -sum(r[12:]), r[0]))

    # 6. workbook
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "metadata"
    synthetic_note = ("SYNTHETIC DEMO REPORT. Not produced by Wilderlab. Built by make_wilderlab_report.py from the FASTQ "
                      "archive; taxonomy by exact match to Wilderlab's example report. Never submit to NCBI or OBIS.")
    notes = "; ".join(x for x in (synthetic_note, job.get("AdditionalNotes", "")) if x)
    ws.append(["Wilderlab Sample Batch Metadata"])
    ws.append([""])
    for key, val in [
        ("JobID:", job_id),
        ("SubmissionDate:", a.submission_date or job.get("SubmissionDate", "")),
        ("AccountName:", job.get("DataOwner", "") or "SYNTHETIC DEMO"),
        ("AccountNumber:", job.get("AccountNumber", "")),
        ("APIAccessAccount:", ""),
        ("ContactName:", job.get("ContactName", "")),
        ("ContactEmail:", job.get("ContactEmail", "")),
        ("ContactPhone:", job.get("ContactPhone", "")),
        ("PurchaseOrder:", job.get("PurchaseOrder", "")),
        ("JobReference:", job.get("JobReference", "")),
        ("JobNotes:", notes),
        ("NumberOfSamples:", str(len(client_uids))),
        ("AssayPanel:", job.get("AssayPanel", "")),
        ("MakeDataPublic:", "FALSE"),
        ("Region:", ""),
        ("ResultsLink:", ""),
        ("MethodsLink:", a.methods_link if a.methods_link is not None else ref_methods),
    ]:
        ws.append([key, val])
    ws.append([""])
    ws.append(["UID", "ClientSampleID", "CollectedBy", "CollectionDate", "Latitude", "Longitude",
               "VolumeFilteredML", "EnvironmentType", "ClientNotes", "Assays"])
    for uid in client_uids:
        s = sub.get(uid, {})
        ordered = sorted(assays_of[uid], key=lambda x: ASSAY_ORDER.index(x) if x in ASSAY_ORDER else 99)
        ws.append([uid] + [s.get(k, "UNKNOWN" if k == "ClientSampleID" else "") for k in
                           ("ClientSampleID", "CollectedBy", "CollectionDate", "Latitude", "Longitude",
                            "VolumeFilteredML", "EnvironmentType", "ClientNotes")] + [",".join(ordered)])

    ws = wb.create_sheet("aggregated")
    ws.append(["ScientificName", "Rank", "TaxID", "CommonName", "Group"] + LINEAGE + columns)
    for r in agg_rows:
        ws.append(r)
    ws = wb.create_sheet("full")
    ws.append(["Sequence", "Target", "ScientificName", "Rank", "TaxID", "CommonName", "Group"] + columns)
    for r in rows:
        ws.append(list(r))

    os.makedirs(a.out_dir, exist_ok=True)
    base = os.path.join(a.out_dir, f"{a.label}_Wilderlab_results_job{job_id}")
    wb.save(base + ".xlsx")
    with open(base + "_read_summary.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(qa[0]))
        w.writeheader()
        w.writerows(qa)
    with open(base + "_removed_lab_control_sequences.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Sequence", "Target", "ScientificName", "reads_in_lab_control", "reads_in_client_samples"])
        w.writerows(sorted(removed, key=lambda r: -r[3]))
    with open(base + "_unidentified.fasta", "w") as fh:
        n = 0
        for r in rows:
            if r[2] == "Unidentified":
                n += 1
                fh.write(f">{r[1]}_unid{n:05d};reads={sum(r[7:])}\n{r[0]}\n")

    ident = [r for r in rows if r[2] != "Unidentified"]
    tot = sum(sum(r[7:]) for r in rows)
    print()
    print(f"Job {job_id}: {len(client_uids)} client sample(s): {', '.join(client_uids)}")
    print(f"Sequences in report: {len(rows)}  (named: {len(ident)}, Unidentified: {len(rows) - len(ident)})")
    print(f"Reads in report:     {tot}  (named: {sum(sum(r[7:]) for r in ident)})")
    print(f"Taxa (aggregated):   {len(agg_rows)}")
    print(f"Removed as lab-control sequences: {len(removed)}")
    print(f"Wrote {base}.xlsx")


if __name__ == "__main__":
    main()
