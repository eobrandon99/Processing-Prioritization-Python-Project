# Processing Prioritization Python Project (P4)

A single-script pipeline that turns raw ArchivesSpace custom report data into a ranked, donor-grouped Excel (or CSV) report for backlog processing prioritization.

## What the pipeline does

1. **Detects the real header row** in the raw ASpace export (the report has a few non-data lines above the header) and cleans uneven/embedded-newline rows.
2. **Filters rows** to `linked_agent_role == 'Source'` (if that column is present).
3. **Aggregates by `identifier`**, combining all rows for the same accession into one record (subjects, extents, processing hours, etc.).
4. **Filters accession groups** to only those whose `collection_management_processing_status`
   contains `new`, `backlog`, or `partial`.
5. **Scores each accession** using three configurable, weighted factors (see
   [Scoring configuration](#scoring-configuration)):
   - time in backlog (based on `accession_date`)
   - assigned processing priority (`collection_management_processing_priority`)
   - number of subject categories
   - falls back to Steven Gentry's data `--legacy-data` (a downloaded version of 'Accessions Data and Scores' Google sheet) for the subject score when an accession has no subject data of its own in the input CSV.
6. **Groups accessions by donor** (via `--agents-data`) and ranks each donor group by its highest-scoring accession, so a donor's records sort and can be collapsed together.
7. **Writes a ranked report**, sorted by donor group then by score, as `.xlsx` by default, or `.csv` if the output path ends in `.csv`.

## Requirements

This script utilizes the following python libraries:
- pandas
- openpyxl

Before running the script, confirm that you have these libraries installed or install them by executing the following command:
```bash
pip install -r requirements.txt
```

## Data files

Expected under `data/` (or `input/`):

- `accessions.csv` — the raw ASpace accessions data (required). 
  - Generated using an ArchivesSpace custom report (CSV output) with the following fields checked to display:
    - Limit: 50000
    - Record Type: Accessions
    - Accession Date
    - Acquisition Type
    - Condition Description
    - Content Description
    - Disposition
    - Identifier
    - General Note
    - Inventory
    - Provenance
    - Resource Type
    - Retention Rule
    - Title
    - Linked Records
      - Related Accessions
      - Agent Links
      - Collection Management
      - Dates
      - Extents
      - Resources
      - Subjects
      - User Defined
- `agents.csv` — Used to resolve each accession's donor/source agent and to provide accurate donor name (optional, but recommended; used via `--agents-data`). 
  - Generated using the ArchivesSpace report, 'Accessions and Linked Subjects, Names and Classifications.'
  - This is used because the names in the custom reports do not render correctly.
- `legacy-data.xlsx` — an .xlsx version of Steven Gentry's 'Accessions Data and Scores' data, downloaded from Google Sheets, used only as a subject-score fallback for accessions with no subject data in the current export (optional; used via `--legacy-data`).

## Quick start

```bash
python prioritize.py -i data/accessions.csv -o prioritized_accessions.xlsx
```
OR

On Windows you can also just **double-click `run_prioritization.bat`**, which `cd`s into the repo folder and runs `python prioritize.py` with no arguments — the script will auto-locate `accessions.csv`, `agents.csv`, and `legacy-data.xlsx` under `data/` (see below).


## Config files

### URL generation
In order to generate clickable URLs in the output spreadsheet, users should supply a base URL. P4 will default to BHL's ArchivesSpace instance if none is provided.

How to generate:
- From the ArchivesSpace homepage, navigate to Browse>Accessions
- Click the 'Filter by text' search box and press enter, executing a null search
- Copy the resulting url from your browser into `config/url_base.txt`.


### Scoring configuration

The prioritization scoring model used for this script roughly mimics the prior model developed by Steven Gentry, which scores accessions based on weighted Quantitative and Strategic Alignment factors: time in backlog, an assigned priority ranking, and a number of "identity descriptors" associated with each accession.

Here, the "identity descriptors" data has been replaced with a subject tagging system that reflects the current collecting priorities of the Bentley Historical Library. This manifests as a custom Subject "Source" in ArchivesSpace with a set controlled vocabulary, with appropriate subjects linked to each accession. This controlled vocabulary is still in development. Accession subject scores are calculated based on the number of linked subjects. 

Because not every accession has been tagged according to this new system, the script falls back on Steven's legacy accessions data to calculate a subject score when no assigned subjects are present. Specifically, it checks the `Primary MHC Collecting Areas`, `Primary UA Collecting Area`, and `Identity Descriptors (UWS)` columns and treats the presence of data within each as a single assigned subject. This is not a perfect solution, but it provides generally reliable data on whether accessions relate to BHL's collecting areas of U-M history, politics and public policy, and underrepresented communities.

The scoring model (factor weights, date ranges, priority score mapping) can be configured by editing the appropriate CSV file in `config/`:

- **`scoring_weights.csv`** — `factor,weight`. Factors: `time_in_backlog`, `assigned_priority`,
  `subject_categories`. Weighted sum becomes `weighted_score`.
- **`priority_mapping.csv`** — `key,score`. Maps text found in
  `collection_management_processing_priority` (e.g. `low`, `medium`, `high`) to a numeric score.
- **`time_bands.csv`** — `min_years,max_years,score`. Buckets years-since-accession-date into
  a `date_score`.

If a config file is missing, the script falls back to built-in defaults (see `load_weights`, `load_priority_mapping`, and `load_time_bands` in `prioritize.py`).

## Command-line options

| Flag | Default | Description |
| --- | --- | --- |
| `--input`, `-i` | `data/accessions.csv` | Raw ASpace accessions export. If not found, the script tries the script's own `data/accessions.csv`, `accessions.csv`, `input/accessions.csv`, `data/input/accessions.csv`. |
| `--output`, `-o` | `prioritized_accessions.xlsx` | Output path. `.xlsx` gets full formatting (see below); `.csv` writes plain rows. |
| `--columns`, `-c` | see [Output columns](#output-columns) | Space-separated list of source fields to include, overriding the defaults. |
| `--config-dir` | — | Directory containing `scoring_weights.csv`, `priority_mapping.csv`, `time_bands.csv`. Falls back to a sibling `config/` folder, then the script's own directory. |
| `--legacy-data` | — | Legacy workbook (`.xlsx`) used as a subject-score fallback. Auto-detected at `legacy-data.xlsx`, `data/legacy-data.xlsx`, or `input/legacy-data.xlsx`. |
| `--agents-data` | — | Agents export (`agents.csv`) used to look up each accession's donor (`Source` agent). Auto-detected at `agents.csv`, `data/agents.csv`, or `input/agents.csv`. |

Example with custom columns:

```bash
python prioritize.py -i data/accessions.csv -o prioritized.csv -c identifier accession_date subject_term subjects
```

## Output columns

Default output column order (Excel):

`dnr_grp_rank`, `ind_rank`, `weighted_score`, `donor`, `identifier`, `proc_status`, `accession_url`, `accession_date`, `date_score`, `extent_1`, `extent_2`, …, `location`, `urgency_score`, `subjects`, `subject_score`

- `dnr_grp_rank` / `ind_rank` — donor-group rank and individual (ungrouped) rank by score.
- `weighted_score` — the combined, weighted priority score.
- `extent_1`, `extent_2`, … — each accession's distinct extent measurements split into their own columns (there's no fixed vocabulary here, so this is a positional split rather than a one-hot column per value). Only as many columns are created as the widest group needs.
- `site` — determines the site at which accessions may be located (Beal and/or NCRC). Generated by parsing the text of the locations field for instances of shelf addresses matching Beal and NCRC formatting. NB: may not be totally accurate.
- `location` — renamed from `user_defined_text_1`. This is BHL-specific custom field with free-text data about the location of each accession.
- `proc_status`, `urgency_score`, `subject_score` — renamed from `collection_management_processing_status`, `collection_management_processing_priority`, and the subject count, respectively.
- `subjects` — the accession's subject category terms, joined with `; `.

### Excel-specific formatting

- Column widths are auto-sized to content, with a few rank/score columns pinned narrower.
- `extent_1` is shown by default; `extent_2` onward are grouped into a single collapsible, hidden-by-default column group that expands rightward from `extent_1`.
- Each donor group's rows are grouped so they can be collapsed, leaving only the top (highest-scoring) row of each group visible by default.
- The `subjects` column has an AutoFilter dropdown for text search.
- `accession_url` cells are clickable hyperlinks to the accession's ArchivesSpace search page.

