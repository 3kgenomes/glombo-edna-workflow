#!/usr/bin/env python3
"""Stage 5a: run the original FAIRe2NCBI (aomlomics/FAIRe2NCBI) unattended.

FAIRe2NCBI asks its questions at the keyboard, and which questions it asks depends on the
data. This runner closes the keyboard and answers each question from a rules file
(YAML: rules: [{match: <regex on the question>, answer: <text>}]), typing each answer as the question comes up. A question with no rule stops the run and is reported.
"""
import argparse, re, shutil, subprocess, sys
from pathlib import Path

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("mode", choices=["BioSample", "SRA"])
ap.add_argument("--faire2ncbi-dir", required=True, help="aomlomics/FAIRe2NCBI checkout")
ap.add_argument("--workbook", required=True); ap.add_argument("--answers", required=True)
ap.add_argument("--out", required=True); ap.add_argument("--bioproject")
ap.add_argument("--accessions", help="SRA mode: BioSample accession table from NCBI")
a = ap.parse_args()
out = Path(a.out); out.parent.mkdir(parents=True, exist_ok=True)
import os, selectors, time, yaml
rules = (yaml.safe_load(Path(a.answers).read_text()) or {}).get("rules", [])

# FAIRe2NCBI finds an assay's values (gene, primers) under a projectMetadata column NAMED after the assay. The FAIRe
# template and mapper call those columns assay1, assay2 ... with the name in the assay_name row. So FAIRe2NCBI is given
# a copy of the workbook whose column headers carry the assay names. The workbook itself is not changed.
import openpyxl, warnings
warnings.simplefilter("ignore")
src_wb = a.workbook; wbk = openpyxl.load_workbook(src_wb); pm = wbk["projectMetadata"] if "projectMetadata" in wbk.sheetnames else None
lib2samp = {}
if "experimentRunMetadata" in wbk.sheetnames:                    # read file -> sample, used for the SRA table below
    rows = [r for r in wbk["experimentRunMetadata"].iter_rows(values_only=True) if r and not str(r[0] or "").startswith("#")]
    if rows and "samp_name" in rows[0] and "filename" in rows[0]:
        i, j = rows[0].index("samp_name"), rows[0].index("filename")
        lib2samp = {str(r[j]).strip(): str(r[i]).strip() for r in rows[1:] if r[i] and r[j]}
if pm is not None:
    hrow = next((r for r in range(1, pm.max_row + 1) if not str(pm.cell(r, 1).value or "").startswith("#")), None)
    head = {c: str(pm.cell(hrow, c).value or "").strip() for c in range(1, pm.max_column + 1)}
    tcol = next((c for c, h in head.items() if h == "term_name"), None)
    arow = next((r for r in range(hrow + 1, pm.max_row + 1) if str(pm.cell(r, tcol).value or "").strip() == "assay_name"), None) if tcol else None
    renamed = 0
    for c, h in head.items():
        name = str(pm.cell(arow, c).value or "").strip() if arow else ""
        if re.fullmatch(r"assay\d+", h) and name: pm.cell(hrow, c).value = name; renamed += 1
    if renamed:
        a.workbook = str(out.parent / f"{Path(src_wb).stem}.input_for_faire2ncbi.xlsx"); wbk.save(a.workbook)
cmd = [sys.executable, "-u", str(Path(a.faire2ncbi_dir) / "scripts" / "FAIRe2NCBI.py"), a.mode, "--FAIReMetadata", a.workbook, "--force"]
cmd += ["--BioSample_Metadata", str(out)] if a.mode == "BioSample" else ["--SRA_Metadata", str(out)]
if a.bioproject and a.mode == "BioSample": cmd += ["--bioproject_accession", a.bioproject]
if a.accessions and a.mode == "SRA": cmd += ["--NCBI_accession_number", a.accessions]
strip = lambda t: re.sub(r"\x1b\[[0-9;]*m", "", t)
if out.exists(): out.unlink()
p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
os.set_blocking(p.stdout.fileno(), False)
sel = selectors.DefaultSelector(); sel.register(p.stdout, selectors.EVENT_READ)
buf, qa, unanswered, quiet = "", [], None, 0.0
while True:
    if sel.select(timeout=0.25):
        chunk = p.stdout.read()
        if chunk: buf += chunk.decode(errors="replace"); quiet = 0.0; continue
        if p.poll() is not None: break
    quiet += 0.25
    if p.poll() is not None and not sel.select(timeout=0): break
    tail = strip(buf).rsplit("\n", 1)[-1]
    if quiet >= 0.75 and tail.strip() and not buf.endswith("\n"):      # the tool is waiting at a prompt
        q = tail.strip()
        ans = next((str(r["answer"]) for r in rules if re.search(r["match"], q)), None)
        if ans is None:
            unanswered = q; p.kill(); break
        qa.append((q, ans)); buf += ans + "\n"; p.stdin.write((ans + "\n").encode()); p.stdin.flush(); quiet = 0.0
    if quiet > 600: p.kill(); unanswered = "(no output for 10 minutes)"; break
p.wait(); log = strip(buf); out.with_suffix(".log").write_text(log)
out.with_suffix(".questions_answered.txt").write_text("".join(f"{q}  ->  {x}\n" for q, x in qa))
if unanswered:
    sys.exit(f"ERROR: FAIRe2NCBI asked a question the answers file has no rule for:\n  {unanswered}\n"
             f"Add a rule to {a.answers} and run again.")
if p.returncode or not out.exists():
    sys.exit(f"ERROR: FAIRe2NCBI {a.mode} failed; see {out.with_suffix('.log')}\n" + log[-1500:])
# NCBI accepts only its own plain words for an absent value, so FAIRe's longer forms ("not applicable: control sample",
# "missing: not collected") are shortened in the table FAIRe2NCBI wrote. The FAIRe workbook itself is not changed.
if a.mode == "SRA":
    import csv, io
    rows = list(csv.reader(io.StringIO(out.read_text()), delimiter="\t")); head = rows[0] if rows else []
    if "title" in head:                                          # no 'organism' column in a FAIRe sample sheet, so the title says "of NA"
        t = head.index("title")
        for r in rows[1:]: r[t] = r[t].replace(" metabarcoding of NA in ", " metabarcoding in ")
    if "biosample_accession" in head and "sample_name" not in head and "filename" in head:
        b, f = head.index("biosample_accession"), head.index("filename")
        if all(not r[b].strip() for r in rows[1:]):              # samples not registered yet: the portal links reads to samples by name
            miss = [r[f] for r in rows[1:] if r[f] not in lib2samp]
            if miss: sys.exit(f"ERROR: read files in the SRA table that the workbook's experimentRunMetadata does not list: {miss[:5]}")
            head[b] = "sample_name"
            for r in rows[1:]: r[b] = lib2samp[r[f]]
            print("FAIRe2NCBI SRA: no BioSample accessions yet, so the table links each read file to its sample by sample_name", file=sys.stderr)
    buf2 = io.StringIO(); csv.writer(buf2, delimiter="\t", lineterminator="\n").writerows(rows)
    out.with_suffix(".as_written_by_faire2ncbi.tsv").write_text(out.read_text()); out.write_text(buf2.getvalue())
text = out.read_text(); short = re.sub(r"(?<=\t)(not applicable|missing|not collected|not provided)\s*:[^\t\n]*", r"\1", text)
nfix = sum(x != y for x, y in zip(text.split("\t"), short.split("\t")))
if nfix:
    keep = out.with_suffix(".as_written_by_faire2ncbi.tsv")
    if not keep.exists(): keep.write_text(text)
    out.write_text(short)
print(f"FAIRe2NCBI {a.mode}: wrote {out} ({len(qa)} questions answered from rules"
      + (f"; {nfix} FAIRe absent-value notes shortened to NCBI's wording" if nfix else "") + ")", file=sys.stderr)
