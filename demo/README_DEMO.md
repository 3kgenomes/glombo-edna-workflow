# SYNTHETIC demo: from the clickable front end to the Darwin Core archive (kit version 2)

One sample, Wilderlab barcode **562340**. Everything is synthetic: the voyage, the sample's time, position and
volume, the results report and the NCBI accessions. The reads come from FASTQ archive WLM615159, another Wilderlab
client's data shared as a format example. **Never submit any output to NCBI or OBIS.**

## Part 1. In the front end (browser, your laptop)

Open `eDNA_workflow_clickable_preview_v4.html`. Entries are lost when the page is closed or reloaded.

| # | Where | What to do |
|---|---|---|
| 1 | Home | **New voyage or project** |
| 2 | Plan form | Voyage ID `SYNTHDEMO2026_V01`. Project name with the word SYNTHETIC. Region `Australia: Tasman Sea`. Planned start `2026-08-20`. Filters planned `1`. Depth `5`. Assays: tick **WV, RV, CI, HD, BU, UM, GD**. **Create** |
| 3 | 3. Lab barcodes | scan or type `562340` (at sea, as the filter comes off the sampler) |
| 4 | 4. Sampler log and positions | **Import Quokka autosampler log**, then **Import matched positions** (after the vessel returns) |
| 5 | 5. Send to lab | pick the posting date, **Record**. Download **Sample tracking table** and **Submission sheet (CSV)** |
| 6 | 1. Plan | download **Voyage plan (YAML)** |

Copy the three downloads into `from_front_end/` on Petrichor.

## Part 2. The back end (Petrichor, inside `frontend_demo_562340`)

    module load postgresql/15.2 python/3.12.3 nextflow

| # | Command | What happens |
|---|---|---|
| 1 | `bash run_demo.sh check` | reads the front-end files, lists what was entered, clears earlier demo output |
| 2 | `bash run_demo.sh 1` | voyage plan checked |
| 3 | `bash run_demo.sh 2` | sampler log + vessel track -> sample table |
| 4 | `bash run_demo.sh 3` | FAIRe workbook before the lab |
| 5 | `bash run_demo.sh 3b` | tracking table and Wilderlab's Excel submission sheet: this is what goes to the lab |
| — | `bash demo_only_pretend_lab_delivery.sh` | **DEMO ONLY, not a workflow step.** Plays the lab: puts a synthetic report and the FASTQ archive in `received_from_lab/` |
| 6 | `bash run_demo.sh 4a` | lab files received: archive unpacked, file names read, each read file matched to its sample by barcode and checksummed |
| 7 | `bash run_demo.sh 4b` | lab results into the FAIRe workbook |
| 8 | `bash run_demo.sh 5` | BioSample and SRA tables for the matched read files; made-up accessions written back |
| 9 | `bash run_demo.sh 6` | AphiaIDs from WoRMS |
| 10 | `bash run_demo.sh 7` | Darwin Core archive and OBIS readiness check |

In real use the lab's two files (results report `.xlsx`, FASTQ archive `.zip`) are simply placed in
`received_from_lab/` and the run continues at `4a`. The demo-only script is never needed then.

### What step 4a writes (`demo_out/s4a_received/`)

| Item | What it is |
|---|---|
| `fastq_archive/` | the lab's archive, unpacked and kept |
| `read_files_matched_to_samples.csv` | one row per read file: sample, barcode, assay, file name, reads, MD5, path |
| `fastq_for_ncbi/` | links to the read files of our samples only (no lab controls, no unplanned assays): the files step 5's SRA table lists |
| the report | a copy of the results report as received |

Step 4a stops if a file the lab lists is missing from the archive, or if a barcode is neither ours nor a lab control.

## What was tested

By the user on Petrichor with kit version 1: all steps to 7. In this version, steps `check`, `1`, `2`, `3b`, the
demo-only script and `4a` were re-tested; `4b` to `7` use the same commands as before (old step 4 is now 4a + 4b).

## For the code chat

Changes made to the preview (v3 -> v4): the sampler-log import moved from page 2 (Sampling) to page 4, now
"Sampler log and positions"; page 2 says what happens at sea; progress labels and messages follow. The three
exported files are unchanged.

Still open: the preview's plan YAML is not in `plan_voyage.py`'s layout and lacks the mandatory sample terms and
the `wilderlab` section; its assay list has no WG; the import buttons fill in example values; the Lab results
page cannot load a report. In the workflow itself, receiving the lab's files (step 4a here) is done inside this
demo script, not yet as a workflow stage.
