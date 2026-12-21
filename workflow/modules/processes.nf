// One process per stage. Scripts in bin/ are on PATH. Upstream tools are called from their own checkouts.

process STANDARDISE_SAMPLES {            // Stage 2
    tag "${meta.id}"
    publishDir path: { "${params.outdir}/${meta.id}/2_samples" }, mode: 'copy'
    input:  tuple val(meta), path(sampler_record), path(track), path(filter_map), path(manual)
    output: tuple val(meta), path("${meta.id}_samples.csv"), emit: samples
            path "${meta.id}_stage2.log"
    script:
    def src  = meta.sampler_type == 'quokka_log' ? "--quokka-log ${sampler_record}" : "--sample-log ${sampler_record}"
    def fmap = filter_map.name.startsWith('NO_FILE') ? '' : "--filter-map ${filter_map}"
    def man  = manual.name.startsWith('NO_FILE') ? '' : "--manual-samples ${manual}"
    """
    standardise_samples.py ${src} ${fmap} ${man} --track ${track} --track-format ${meta.track_format ?: 'auto'} \\
        --track-tz ${meta.track_tz ?: 'UTC'} --quokka-tz ${meta.quokka_tz ?: 'UTC'} \\
        --quokka-date-order ${meta.quokka_date_order ?: 'dmy'} --deployment-id ${meta.id} \\
        --max-gap-s ${params.max_gap_s} --out ${meta.id}_samples.csv 2> >(tee ${meta.id}_stage2.log >&2)
    """
}

process WILDERLAB_TABLES {               // Stage 4a
    tag "${meta.id}"
    publishDir path: { "${params.outdir}/${meta.id}/4_lab_results" }, mode: 'copy'
    input:  tuple val(meta), path(tracking), path(report)
    output: tuple val(meta), path("${meta.id}_wilderlab_otu.csv"), path("${meta.id}_wilderlab_job.tsv"), emit: otu
            path "${meta.id}_wilderlab_{samples.csv,lab_controls.csv}"
    script:
    def other = params.allow_other_uids ? '--allow-other-uids' : ''
    """
    wilderlab_report_to_tables.py ${report} --tracking ${tracking} --voyage-id ${meta.id} ${other} --prefix ${meta.id}_wilderlab
    """
}

process WILDERLAB_LIBRARY {              // Stage 4a: library sheet from Wilderlab's FASTQ archive (folder or zip)
    tag "${meta.id}"
    publishDir path: { "${params.outdir}/${meta.id}/4_lab_results" }, mode: 'copy'
    input:  tuple val(meta), path(tracking), path(archive)
    output: tuple val(meta), path("${meta.id}_wilderlab_library.csv"), emit: library
            path "${meta.id}_wilderlab_lab_control_libraries.csv"
    script:
    def other = params.allow_other_uids ? '--allow-other-uids' : ''
    """
    wilderlab_archive_to_library.py ${archive} --tracking ${tracking} --voyage-id ${meta.id} --expect-run ${meta.seq_run_id} ${other} --prefix ${meta.id}_wilderlab
    """
}

process BUILD_FAIRE_WORKBOOK {           // Stage 3 (no lab results) or 4b (with lab results)
    tag "${meta.id}"
    publishDir path: { "${params.outdir}/${meta.id}/${lab ? '4_faire_with_results' : '3_faire'}" }, mode: 'copy', saveAs: { f -> f.replaceFirst('^out/', '') }
    input:  tuple val(meta), path(samples), path(project_values), path(sample_defaults), path(otu), path(library), path(lab_job)
            val lab
    output: tuple val(meta), path("out/${meta.id}_FAIRe.xlsx"), emit: workbook
            path "out/**"
    script:
    def defs = sample_defaults.name.startsWith('NO_FILE') ? '' : "--sample-defaults ${sample_defaults}"
    def res  = lab ? "--otu ${otu} --otu-run ${meta.seq_run_id} --library ${library} --lab-job ${lab_job}" : ''
    """
    build_faire_workbook.py --samples ${samples} ${defs} --project-values ${project_values} --project-id ${meta.id} \\
        --mapper-dir ${params.upstream}/FAIRe-Galaxy/tools/faire_mapper --fairefier-dir ${params.upstream}/FAIRe-fier \\
        --checklist-dir ${params.upstream}/FAIRe_checklist --checklist-version ${params.checklist_version} ${res} --outdir out
    """
}

process NCBI_TABLES {                    // Stage 5a: tables only, nothing is submitted
    tag "${meta.id}"
    publishDir path: { "${params.outdir}/${meta.id}/5_ncbi" }, mode: 'copy'
    input:  tuple val(meta), path(workbook)
    output: tuple val(meta), path("ncbi/*"), emit: tables
    script:
    def bp = params.bioproject ? "--bioproject ${params.bioproject}" : ''
    """
    run_faire2ncbi.py BioSample --faire2ncbi-dir ${params.upstream}/FAIRe2NCBI --workbook ${workbook} \\
        --answers ${params.ncbi_rules} ${bp} --out ncbi/${meta.id}_biosample.tsv
    run_faire2ncbi.py SRA --faire2ncbi-dir ${params.upstream}/FAIRe2NCBI --workbook ${workbook} \\
        --answers ${params.ncbi_rules} --out ncbi/${meta.id}_sra.tsv
    """
}

process ADD_ACCESSIONS {                 // Stage 5c: needs the accession table NCBI returns after submission
    tag "${meta.id}"
    publishDir path: { "${params.outdir}/${meta.id}/5_ncbi" }, mode: 'copy'
    input:  tuple val(meta), path(workbook, stageAs: 'in/*'), path(sra_attributes)
    output: tuple val(meta), path("${meta.id}_FAIRe.xlsx"), emit: workbook
    script:
    """
    python3 ${params.upstream}/FAIRe2NCBI/scripts/update_FAIRe_associatedSequences.py --FAIReMetadata ${workbook} \\
        --SRA-attributes ${sra_attributes} --output ${meta.id}_FAIRe.xlsx
    """
}

process MATCH_WORMS {                    // Stage 6
    tag "${meta.id}"
    publishDir path: { "${params.outdir}/${meta.id}/6_taxonomy" }, mode: 'copy'
    input:  tuple val(meta), path(workbook), path(lookup)
    output: tuple val(meta), path(workbook), path("${meta.id}_taxa_worms.tsv"), emit: matched
    script:
    def lk  = lookup.name.startsWith('NO_FILE') ? '' : "--lookup-table ${lookup}"
    def off = params.worms_offline ? '--offline' : ''
    """
    match_worms.py ${workbook} ${lk} ${off} -o ${meta.id}_taxa_worms.tsv
    """
}

process DWC_ARCHIVE {                    // Stage 7
    tag "${meta.id}"
    publishDir path: { "${params.outdir}/${meta.id}/7_darwin_core" }, mode: 'copy', saveAs: { f -> f.replaceFirst('^dwc/', '') }
    input:  tuple val(meta), path(workbook), path(worms)
    output: tuple val(meta), path("${meta.id}_dwca.zip"), emit: archive
            path "dwc/*"
    script:
    """
    prepare_for_faire2dwc.py ${workbook} --worms ${worms} --outdir dwc_input
    PYTHONPATH=${params.faire2dwc} python3 -c "from faire2dwc.runtime import main_dwc; main_dwc()" \\
        dwc_input/${workbook.name} --core event --report html --zip \\
        --mapping-dir ${projectDir}/assets/faire2dwc_mapping_glombo -o dwc
    mv dwc.zip ${meta.id}_dwca.zip
    check_obis_ready.py dwc -o dwc/OBIS_readiness_check.txt
    """
}
