# Processing Prioritization

This repository provides a single combined pipeline script that cleans a raw ArchivesSpace accessions report, renamed `accessions.csv`, filters and aggregates rows by `identifier`, computes a weighted prioritization score, and writes a ranked CSV.

Canonical command

```bash
python scripts/prioritize.py -i data/accessions.csv -o prioritized_accessions.csv
```

Notes

- The script auto-detects the CSV header line and tolerates quoted/multiline fields by streaming and cleaning the input before processing.
- It filters rows where `linked_agent_role` is not `Source` (if that column exists) and keeps only accession groups whose `collection_management_processing_status` contains one of: New, backlog, or partial.
- Scoring is configurable via CSVs in `scripts/`:
	- `scoring_weights.csv` — factor,weight
	- `priority_mapping.csv` — key,score
	- `time_bands.csv` — min_years,max_years,score
- You can override output columns with `--columns` and supply a space-separated list of headers to include in the final CSV.

Example with custom columns

```bash
python scripts/prioritize.py -i data/accessions.csv -o prioritized.csv -c identifier accession_date subject_term subject_source
```

If you previously used the separate `generate_prioritization.py` and
`rank_prioritization.py` scripts, they have been consolidated into
`scripts/prioritize.py`. Keep a backup of any custom workflows before
modifying the pipeline.
