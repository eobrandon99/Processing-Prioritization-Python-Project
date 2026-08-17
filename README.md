# Processing Prioritization

Script to extract key fields from `accessions.csv` and produce a prioritization spreadsheet.

Usage:

```bash
python scripts/generate_prioritization.py --input accessions.csv --output prioritization.csv
```

By default the script writes these columns:

- identifier
- accession_date
- collection_management_extent
- collection_management_processing_hours_total
- collection_management_processing_priority
- collection_management_processing_status
- provenance
- resource_title
- subject_term
- subject_source

You can override the columns with `--columns` followed by the space-separated list of headers.

Example with custom columns:

```bash
python scripts/generate_prioritization.py -i accessions.csv -o prioritization.csv -c identifier accession_date subject_term subject_source
```
