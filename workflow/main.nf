#!/usr/bin/env nextflow
nextflow.enable.dsl = 2

/*
 * eDNA publication workflow.   nextflow run main.nf --entry <entry> --input sheet.csv --upstream DIR [--faire2dwc DIR]
 *
 *   --entry samples   Stage 2            sampler record + vessel track -> sample table
 *   --entry faire     Stages 2-3         ... -> FAIRe workbook checked by FAIRe-fier (before the lab)
 *   --entry full      Stages 2-7         ... -> lab results -> NCBI tables -> accessions -> WoRMS IDs -> Darwin Core archive
 *
 * --input: CSV, one row per voyage or deployment. Columns (leave optional ones empty):
 *   id, sampler_type (quokka_log|sample_log), sampler_record, track            all entries
 *   filter_map, track_format, track_tz, quokka_tz, quokka_date_order           optional
 *   manual_samples (hand-entered samples and field controls)                   optional
 *   project_values, sample_defaults (optional)                                 faire, full
 *   lab_report, sample_tracking, seq_run_id                                    full (sample_tracking: from make_wilderlab_submission.py)
 *   lab_archive (Wilderlab FASTQ archive, folder or zip) OR library_sheet     full (one of the two)
 *   sra_attributes (optional: accession table from NCBI), worms_lookup (optional: reviewed matches)   full
 */
include { STANDARDISE_SAMPLES; WILDERLAB_TABLES; WILDERLAB_LIBRARY; BUILD_FAIRE_WORKBOOK; NCBI_TABLES; ADD_ACCESSIONS; MATCH_WORMS; DWC_ARCHIVE } from './modules/processes'

def need(row, cols) { cols.each { c -> if (!row[c]) error "samplesheet row '${row.id}': column '${c}' is required for --entry ${params.entry}" } }
def req(v)          { file(v, checkIfExists: true) }
def opt(v, name)    { v ? file(v, checkIfExists: true) : file("${projectDir}/assets/NO_FILE_${name}") }
def metaOf(row)     { row.subMap('id', 'sampler_type', 'track_format', 'track_tz', 'quokka_tz', 'quokka_date_order', 'seq_run_id') }

workflow {
    if (!(params.entry in ['samples', 'faire', 'full'])) error "Unknown --entry '${params.entry}'. Available: samples, faire, full"
    if (!params.input) error "--input samplesheet.csv is required"
    if (params.entry != 'samples' && !params.upstream) error "--upstream must point to the folder holding the upstream tool checkouts (assets/upstream_tools.tsv)"
    if (params.entry == 'full' && !params.faire2dwc) error "--faire2dwc must point to the FAIRe2DwC folder (the one containing pyproject.toml)"

    rows = Channel.fromPath(params.input, checkIfExists: true).splitCsv(header: true, strip: true)

    rows.map { r -> need(r, ['id', 'sampler_type', 'sampler_record', 'track'])
                    tuple(metaOf(r), req(r.sampler_record), req(r.track), opt(r.filter_map, 'filter_map'), opt(r.manual_samples, 'manual_samples')) } | STANDARDISE_SAMPLES
    samples = STANDARDISE_SAMPLES.out.samples.map { meta, csv -> tuple(meta.id, meta, csv) }

    if (params.entry == 'faire') {
        proj = rows.map { r -> need(r, ['project_values']); tuple(r.id, req(r.project_values), opt(r.sample_defaults, 'sample_defaults')) }
        BUILD_FAIRE_WORKBOOK(samples.join(proj).map { id, meta, csv, pv, sd -> tuple(meta, csv, pv, sd, file("${projectDir}/assets/NO_FILE_filter_map"), file("${projectDir}/assets/NO_FILE_worms_lookup"), file("${projectDir}/assets/NO_FILE_lab_job")) }, false)
    }

    if (params.entry == 'full') {
        proj = rows.map { r -> need(r, ['project_values', 'lab_report', 'sample_tracking', 'seq_run_id'])
                               if (!r.lab_archive && !r.library_sheet) error "samplesheet row '${r.id}': give lab_archive or library_sheet"
                               tuple(r.id, req(r.project_values), opt(r.sample_defaults, 'sample_defaults'), req(r.lab_report), opt(r.library_sheet, 'library_sheet'),
                                     opt(r.sra_attributes, 'sra_attributes'), opt(r.worms_lookup, 'worms_lookup')) }
        all = samples.join(proj)                                   // id, meta, samples, pv, defaults, report, library, sra, worms

        lab = all.join(rows.map { r -> tuple(r.id, req(r.sample_tracking), opt(r.lab_archive, 'lab_archive')) })      // ... + tracking, archive

        WILDERLAB_TABLES(lab.map { id, meta, csv, pv, sd, rep, lib, sra, wl, trk, arc -> tuple(meta, trk, rep) })
        otu = WILDERLAB_TABLES.out.otu.map { meta, o, j -> tuple(meta.id, o, j) }

        byArc = lab.branch { id, meta, csv, pv, sd, rep, lib, sra, wl, trk, arc -> yes: !arc.name.startsWith('NO_FILE'); no: true }
        WILDERLAB_LIBRARY(byArc.yes.map { id, meta, csv, pv, sd, rep, lib, sra, wl, trk, arc -> tuple(meta, trk, arc) })
        libs = WILDERLAB_LIBRARY.out.library.map { meta, l -> tuple(meta.id, l) }
                   .mix(byArc.no.map { id, meta, csv, pv, sd, rep, lib, sra, wl, trk, arc -> tuple(id, lib) })

        BUILD_FAIRE_WORKBOOK(all.join(otu).join(libs).map { id, meta, csv, pv, sd, rep, lib, sra, wl, o, j, l -> tuple(meta, csv, pv, sd, o, l, j) }, true)
        wb = BUILD_FAIRE_WORKBOOK.out.workbook

        if (params.ncbi_tables) NCBI_TABLES(wb)

        byid   = wb.map { meta, w -> tuple(meta.id, meta, w) }.join(all.map { id, meta, csv, pv, sd, rep, lib, sra, wl -> tuple(id, sra, wl) })
        withAc = byid.branch { id, meta, w, sra, wl -> yes: !sra.name.startsWith('NO_FILE'); no: true }
        ADD_ACCESSIONS(withAc.yes.map { id, meta, w, sra, wl -> tuple(meta, w, sra) })
        final_wb = ADD_ACCESSIONS.out.workbook.mix(withAc.no.map { id, meta, w, sra, wl -> tuple(meta, w) })

        MATCH_WORMS(final_wb.map { meta, w -> tuple(meta.id, meta, w) }.join(all.map { id, meta, csv, pv, sd, rep, lib, sra, wl -> tuple(id, wl) })
                            .map { id, meta, w, wl -> tuple(meta, w, wl) })
        DWC_ARCHIVE(MATCH_WORMS.out.matched)
    }
}
