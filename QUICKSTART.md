# Quick start: run the example on your own machine

Two ways to run the same workflow, so you can look at the input and output files:

- **A. Step by step with bash**: one real-format sample (Wilderlab barcode 562340), one stage at a time.
- **B. In one go with Nextflow**: the mock dataset (2 samples, 1 field control, 2 assays).

Everything is synthetic or a format example. **Nothing here may be submitted to NCBI or OBIS, and the
Wilderlab files in `demo/files` must not be passed on.**

If you only want to look, you do not need to run anything: the results are already in `outputs/` and can
be browsed on GitHub.

> These instructions were written for a fresh Linux virtual machine but have only been run on CSIRO's
> Petrichor cluster. If a step fails on your machine, please report the message.

## 1. What your machine needs

- Linux with `bash`, `git` and `unzip`
- Python 3.10 or newer (tested with 3.12)
- For part B only: Java 17 or newer, and Nextflow
- Internet access to GitHub; for bash step `6`, also to WoRMS (marinespecies.org)

## 2. Set up (once)

Get the repository. `git clone` asks for your GitHub user name and, as password, a personal access token
(GitHub: Settings > Developer settings > Personal access tokens > Tokens (classic), tick `repo`).

```
git clone https://github.com/3kgenomes/glombo-edna-workflow.git
cd glombo-edna-workflow
```

Make a Python environment with the packages the scripts use. FAIRe2NCBI needs pandas 2.2, not 3.

```
python3 -m venv .venv
source .venv/bin/activate
pip install "pandas==2.2.*" numpy openpyxl pyyaml pydantic rapidfuzz
```

Get the four community tools, at the versions that were tested (listed in `workflow/assets/upstream_tools.tsv`):

```
mkdir upstream && cd upstream
git clone https://github.com/FAIR-eDNA/FAIRe_checklist && git -C FAIRe_checklist checkout -q 70fd1ea
git clone https://github.com/FAIR-eDNA/FAIRe-Galaxy    && git -C FAIRe-Galaxy    checkout -q fb27fa9
git clone https://github.com/csiro/FAIRe-fier          && git -C FAIRe-fier      checkout -q 15a24a9
git clone https://github.com/aomlomics/FAIRe2NCBI      && git -C FAIRe2NCBI      checkout -q ef62f3d
cd ..
```

Get **FAIRe2DwC** (the IDC tool that writes the Darwin Core archive). It is in a CSIRO repository that
only CSIRO people can open, so sign in with your CSIRO GitHub access when asked. Clone it into
`upstream/faire2dwc`, so that `upstream/faire2dwc/pyproject.toml` exists, then install what it needs:

```
git clone --branch faire2dwc https://github.com/csiro-internal/idc-faire2dwc.git upstream/faire2dwc
ls upstream/faire2dwc/pyproject.toml upstream/faire2dwc/faire2dwc
pip install ./upstream/faire2dwc
```

The `ls` line must list `pyproject.toml` and the contents of the `faire2dwc` folder. The workflow was
tested with the `faire2dwc` branch. If the clone says the branch does not exist, or the `ls` line says
"No such file", stop and ask Berenice which branch and folder to use.

In every new terminal, before running anything:

```
cd glombo-edna-workflow
source .venv/bin/activate
```

## 3. A. Step by step with bash (about 10 minutes)

```
cd demo
rm -f from_front_end/*.yaml from_front_end/*.csv received_from_lab/*.xlsx received_from_lab/*.zip
cp example_from_front_end/* from_front_end/
```

The three files you just copied are what a researcher exports from the front end: the voyage plan, the
sample tracking table and the lab submission sheet. (To make your own instead, open
`eDNA_workflow_clickable_preview_v4.html` in a browser and follow Part 1 of `README_DEMO.md`.)

Run one line at a time. Each ends with `== step ... finished`.

| # | Command | What it does | Look at |
|---|---|---|---|
| 1 | `bash run_demo.sh check` | Reads the front-end files; builds the sampler log and vessel track | `demo_out/prep/` |
| 2 | `bash run_demo.sh 1` | Checks the voyage plan | `demo_out/s1_plan/` |
| 3 | `bash run_demo.sh 2` | Sample table: time, position, volume | `demo_out/s2_samples.csv` |
| 4 | `bash run_demo.sh 3` | FAIRe workbook before the lab, validated | `demo_out/s3_faire/` |
| 5 | `bash run_demo.sh 3b` | Tracking table and Wilderlab submission sheet | `demo_out/s3b_tracking/` |
| 6 | `bash demo_only_pretend_lab_delivery.sh` | DEMO ONLY: plays the lab, "sends" a report and the FASTQ archive | `received_from_lab/` |
| 7 | `bash run_demo.sh 4a` | Unpacks the archive; matches read files to samples by barcode | `demo_out/s4a_received/` |
| 8 | `bash run_demo.sh 4b` | Lab results into the FAIRe workbook, validated | `demo_out/s4_faire/` |
| 9 | `bash run_demo.sh 5` | NCBI BioSample and SRA tables; made-up accessions written back | `demo_out/s5_ncbi/` |
| 10 | `bash run_demo.sh 6` | AphiaIDs from WoRMS | `demo_out/s6_taxa_worms.tsv` |
| 11 | `bash run_demo.sh 7` | Darwin Core archive and OBIS readiness check | `demo_out/s7_dwc/` |

What to expect:

- Step 6 prints `Sequences in report: 3308 (named: 200, Unidentified: 3108)`.
- Step 7 prints a table of 10 read files.
- Step 11 ends with a `CHECK:` line. The OBIS check says NOT READY because the accessions are made up.
  That is correct.

If something goes wrong:

- **"not found ... upstream"**: the tools are not where the scripts look. They expect
  `glombo-edna-workflow/upstream/`. To keep them elsewhere, set `export UPSTREAM=/your/path` and
  `export FAIRE2DWC=/your/path/faire2dwc` first.
- **"run the earlier steps first"**: a line was skipped. Run the one above it, then repeat.
- **Step 9 fails mentioning pandas or rapidfuzz**: check the `pip install` line above; or set `RUN_NCBI=0`
  in `demo_settings.sh` to skip the two tables.
- **Step 10 times out**: WoRMS is slow. Try again, or set `WORMS_ONLINE=0` in `demo_settings.sh`
  (made-up AphiaIDs starting with 999) and repeat.
- **To start over**: `bash run_demo.sh check` clears `demo_out` and starts again.

The synthetic report is not Wilderlab's. It is built from the reads in the archive, and names a sequence
only when it exactly matches one in Wilderlab's example report, so most sequences are "Unidentified".

## 4. B. In one go with Nextflow (a few minutes)

Install Nextflow if you do not have it (it needs Java 17 or newer; see https://www.nextflow.io).
Then, from the top folder of your copy:

```
cd ..
export UPSTREAM=$PWD/upstream
export FAIRE2DWC=$PWD/upstream/faire2dwc
export WILDERLAB_EXAMPLE=$PWD/demo/files/Wilder_lab_Example_Aquatic_Results.xlsx
bash workflow/tests/mock/run_mock_nextflow.sh $PWD/my_mock_run
```

You will see Nextflow start twice (first the sample table alone, then the full run), each with a list of
processes that get ticked off. The last line starts with `OK:`.

```
ls my_mock_run/results/MOCK2027_V01
```

| Folder | Contents |
|---|---|
| `2_samples` | Sample table |
| `4_lab_results` | Lab results and read files matched by barcode |
| `4_faire_with_results` | FAIRe workbook with results |
| `5_ncbi` | Workbook with accessions |
| `6_taxonomy` | WoRMS matches |
| `7_darwin_core` | Darwin Core archive and OBIS readiness check |

The inputs of this run (plan, sampler log, track, mock report and FASTQ archive) are written to
`my_mock_run/` by `workflow/tests/mock/make_mock_data.py`. This run uses a mock WoRMS table, so it does
not need access to WoRMS.

`upstream`, `.venv`, `my_mock_run` and `demo/demo_out` are your own working copies; git ignores them.

## How A and B relate

Both run the same Python scripts in `workflow/bin`. Bash runs them one at a time so you can inspect each
output; Nextflow (`workflow/main.nf`) chains stages 2 to 7 in one command. Real voyages would use
Nextflow: `--entry faire` before the filters go to the lab, `--entry full` when the results are back.

More detail: `workflow/README.md` (every stage and every option) and `demo/README_DEMO.md` (the demo).
