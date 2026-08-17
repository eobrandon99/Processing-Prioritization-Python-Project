#!/usr/bin/env python3
"""Generate a prioritization CSV from accessions.csv.

Outputs a CSV with selected columns useful for prioritization.
"""
import argparse
import csv
import sys
from typing import List

import pandas as pd


DEFAULT_COLUMNS = [
    "identifier",
    "accession_date",
    "collection_management_extent",
    "collection_management_processing_hours_total",
    "collection_management_processing_priority",
    "collection_management_processing_status",
    "provenance",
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
            lower = [c.strip().lower() for c in row if c is not None]
            for key in look_for:
                if key in lower:
                    return i
    return 0


def generate(input_path: str, output_path: str, columns: List[str]) -> int:
    look_for = ["accession_date", "identifier", "subject_term"]
    header_row = find_header_row(input_path, look_for)
    if header_row != 0:
        print(f'Found header row at {header_row} (0-based)', file=sys.stderr)

    df = pd.read_csv(input_path, header=header_row, dtype=str, encoding='utf-8-sig', keep_default_na=False)
    # normalize column names
    df.columns = df.columns.str.strip()

    missing = [c for c in columns if c not in df.columns]
    if missing:
        print('Warning: these requested columns are missing from input: {}'.format(', '.join(missing)), file=sys.stderr)

    out_df = pd.DataFrame()
    for c in columns:
        out_df[c] = df[c] if c in df.columns else ""

    out_df.to_csv(output_path, index=False, encoding='utf-8')
    print(f'Wrote {len(out_df)} records to {output_path}')
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description='Generate prioritization CSV from accessions.csv (pandas)')
    parser.add_argument('--input', '-i', default='accessions.csv', help='Path to accessions CSV')
    parser.add_argument('--output', '-o', default='prioritization.csv', help='Output CSV path')
    parser.add_argument('--columns', '-c', nargs='+', help='Columns to include (space separated)')

    args = parser.parse_args()
    cols = args.columns if args.columns else DEFAULT_COLUMNS
    return generate(args.input, args.output, cols)


if __name__ == '__main__':
    raise SystemExit(main())
