# Settings for run_demo.sh. Edit the paths once; lines starting with # are notes.
W=/datasets/work/hb-bacterial-genomes/work/eDNA/claude_nextflow

WF=/datasets/work/hb-bacterial-genomes/work/eDNA/demo/edna-workflow-v0.10.1/edna-workflow   # the workflow folder (the one holding bin/ and assets/)
UPSTREAM=$W/edna-workflow-v0.3/upstream            # FAIRe_checklist, FAIRe-Galaxy, FAIRe-fier, FAIRe2NCBI
FAIRE2DWC=$W/idc-faire2dwc-faire2dwc/idc-faire2dwc-faire2dwc

FROM_FRONT_END=$HERE/from_front_end                # the three files downloaded from the front end go here

RECEIVED=$HERE/received_from_lab                   # what the lab sends back goes here: the results report (.xlsx) and the FASTQ archive (.zip)

# Reference files kept in files/. ARCHIVE is used only by 'check' and by the demo-only script that plays the lab.
ARCHIVE=$HERE/files/WLM615159_260913.zip
WILDERLAB_EXAMPLE=$HERE/files/Wilder_lab_Example_Aquatic_Results.xlsx
WILDERLAB_TEMPLATE=$HERE/files/Wilderlab_SampleSubmissionTemplate.xlsx

OUT=$HERE/demo_out          # where results are written
WORMS_ONLINE=1              # 1 = ask the live WoRMS service for AphiaIDs; 0 = made-up AphiaIDs starting with 999
RUN_NCBI=1                  # 1 = write the BioSample and SRA tables with FAIRe2NCBI (needs pandas 2.2 and rapidfuzz)
