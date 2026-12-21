# GLOMBO marine eDNA publication workflow

PRIVATE: keep this repository private. `demo/files/WLM615159_260913.zip` and the outputs
in `outputs/demo_562340` contain another Wilderlab client's reads, shared with us as a
format example only. The sample details in the demo are synthetic. Nothing here may be
submitted to NCBI or OBIS.

| Folder | Contents |
|---|---|
| `workflow/` | The workflow, v0.10.1: `main.nf`, `modules/`, Python scripts in `bin/`, and a README describing every stage |
| `demo/` | The one-sample demo: `README_DEMO.md` (step-by-step tutorial), `run_demo.sh`, the clickable front end |
| `demo/files/` | The Wilderlab dataset: FASTQ archive, example results report, sample submission template |
| `outputs/mock_nextflow/` | Results of the Nextflow run on the mock dataset (fully synthetic) |
| `outputs/demo_562340/` | Results of the step-by-step demo for Wilderlab barcode 562340 |

The upstream tools (FAIRe checklist, FAIRe mapper, FAIRe-fier, FAIRe2NCBI, FAIRe2DwC) are
not included; see `workflow/assets/upstream_tools.tsv`.

Start with `workflow/README.md` for the workflow and `demo/README_DEMO.md` for the tutorial.
Paths in `demo/demo_settings.sh` point to Petrichor and need editing on another machine.
