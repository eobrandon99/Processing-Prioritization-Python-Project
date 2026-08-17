#!/usr/bin/env python3
"""Generate a prioritization CSV from accessions.csv.

Outputs a CSV with selected columns useful for prioritization.
"""
import argparse
import csv
import sys
from typing import List

import itertools
import tempfile
import os
import pandas as pd


DEFAULT_COLUMNS = [
    "identifier",
    "accession_date",
    "collection_management_extent",
    "collection_management_processing_hours_total",
    "collection_management_processing_priority",
    "collection_management_processing_status",
    "provenance",
    "linked_agent_role",
    "resource_title",
    "subject_term",
    "subject_source",
]


def find_header_row(path: str, look_for: List[str], max_rows: int = 50) -> int:
    """Scan the first `max_rows` lines to find the header row index.

    Returns the 0-based row index to pass to pandas.read_csv(header=...)
    """
    with open(path, newline='', encoding='utf-8-sig') as f:
        reader = csv.reader(f)
        for i, row in enumerate(reader):
            if i >= max_rows:
                break
            # prefer header rows that contain multiple fields (not the metadata lines)
            field_count = len(row)
            lower = [c.strip().lower() for c in row if c is not None]
            for key in look_for:
                if key in lower and field_count > 5:
                    return i
    return 0


def generate(input_path: str, output_path: str, columns: List[str]) -> int:
    look_for = ["accession_date", "identifier", "subject_term"]
    header_row = find_header_row(input_path, look_for)
    if header_row != 0:
        print(f'Found header row at {header_row} (0-based)', file=sys.stderr)

    # Perform a robust streaming parse starting at the detected header row.
    # This handles quoted fields with embedded newlines and uneven field counts.
    with open(input_path, 'r', encoding='utf-8-sig', newline='') as inf:
        # advance to header_row and capture that header line
        header_line = None
        for i, line in enumerate(inf):
            if i < header_row:
                continue
            header_line = line
            break

        if header_line is None:
            print('Error: could not locate header line', file=sys.stderr)
            return 1

        remaining = itertools.chain([header_line], inf)
        reader = csv.reader(remaining)
        try:
            header = next(reader)
        except StopIteration:
            print('Error: no rows after header', file=sys.stderr)
            return 1

        header = [h.strip() for h in header]

        # write a cleaned temporary CSV where each row has exactly len(header) columns
        fd, tmp_path = tempfile.mkstemp(prefix='accessions_clean_', suffix='.csv')
        os.close(fd)
        with open(tmp_path, 'w', encoding='utf-8', newline='') as tmpf:
            writer = csv.writer(tmpf)
            writer.writerow(header)
            for row in reader:
                if len(row) > len(header):
                    # join extra columns into the last field to avoid dropping data
                    row = row[: len(header) - 1] + [','.join(row[len(header) - 1 :])]
                elif len(row) < len(header):
                    row = row + [''] * (len(header) - len(row))
                writer.writerow(row)

    # Now read the cleaned CSV with pandas for convenient column selection
    df = pd.read_csv(tmp_path, header=0, dtype=str, encoding='utf-8', keep_default_na=False)
    # normalize column names
    df.columns = df.columns.str.strip()

    # Filter by linked_agent_role == 'Source' if that column exists
    if 'linked_agent_role' in df.columns:
        df['linked_agent_role'] = df['linked_agent_role'].astype(str)
        keep_mask = df['linked_agent_role'].str.strip().str.lower() == 'source'
        filtered_count = len(df) - keep_mask.sum()
        if filtered_count > 0:
            print(f"Filtered out {filtered_count} rows where linked_agent_role != 'Source'", file=sys.stderr)
        df = df[keep_mask]
    else:
        print("Warning: 'linked_agent_role' column not found; no agent-role filtering applied", file=sys.stderr)

    #!/usr/bin/env python3
    """Compatibility wrapper: delegate to the combined `prioritize.py` pipeline.

    This wrapper preserves the original CLI (`--input`, `--output`, `--columns`) but
    delegates execution to `scripts/prioritize.py` so the single combined script is
    the canonical implementation.
    """
    import os
    import runpy
    import sys


    def main() -> int:
        here = os.path.dirname(__file__)
        prioritize_path = os.path.join(here, 'prioritize.py')
        # Run the combined script in __main__ so it behaves like a script
        runpy.run_path(prioritize_path, run_name='__main__')


    if __name__ == '__main__':
        raise SystemExit(main())
    parser.add_argument('--input', '-i', default='accessions.csv', help='Path to accessions CSV')
