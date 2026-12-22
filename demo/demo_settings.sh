# Settings for run_demo.sh. Edit the paths once; lines starting with # are notes.
W=/datasets/work/hb-bacterial-genomes/work/eDNA/claude_nextflow

WF=$HERE/../workflow
UPSTREAM=${UPSTREAM:-$HERE/../upstream}
FAIRE2DWC=${FAIRE2DWC:-$HERE/../upstream/faire2dwc}

FROM_FRONT_END=$HERE/from_front_end                # the three files downloaded from the front end go here

RECEIVED=$HERE/received_from_lab                   # what the lab sends back goes here: the results report (.xlsx) and the FASTQ archive (.zip)

# Reference files kept in files/. ARCHIVE is used only by 'check' and by the demo-only script that plays the lab.
ARCHIVE=$HERE/files/WLM615159_260913.zip
WILDERLAB_EXAMPLE=$HERE/files/Wilder_lab_Example_Aquatic_Results.xlsx
WILDERLAB_TEMPLATE=$HERE/files/Wilderlab_SampleSubmissionTemplate.xlsx

OUT=$HERE/demo_out          # where results are written
WORMS_ONLINE=1              # 1 = ask the live WoRMS service for AphiaIDs; 0 = made-up AphiaIDs starting with 999
RUN_NCBI=1                  # 1 = write the BioSample and SRA tables with FAIRe2NCBI (needs pandas 2.2 and rapidfuzz)
