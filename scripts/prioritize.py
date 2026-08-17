#!/usr/bin/env python3
"""Combine generation and ranking into a single pipeline.

Usage:
  python scripts/prioritize.py -i accessions.csv -o prioritized_ranked_grouped.csv

This script:
- detects the header row in `accessions.csv`
- cleans uneven rows and embedded-newline fields into a temp CSV
- filters rows by `linked_agent_role == 'Source'` (if present)
- aggregates by `identifier`, scores using the same CSV configs in `scripts/`, and writes a ranked CSV
"""
from __future__ import annotations

import argparse
import csv
import itertools
import os
import re
import sys
import tempfile
from typing import Dict, List, Tuple

import pandas as pd


def find_header_row(path: str, look_for: List[str], max_rows: int = 200) -> int:
    with open(path, newline='', encoding='utf-8-sig') as f:
        reader = csv.reader(f)
        for i, row in enumerate(reader):
            if i >= max_rows:
                break
            field_count = len(row)
            lower = [c.strip().lower() for c in row if c is not None]
            for key in look_for:
                if key in lower and field_count > 5:
                    return i
    return 0


def load_time_bands(path: str) -> List[Tuple[float, float, int]]:
    if not os.path.exists(path):
        return [(0, 2.999, 1), (3, 5.999, 2), (6, 8.999, 3), (9, 999, 4)]
    df = pd.read_csv(path, dtype=str)
    bands = []
    for _, r in df.iterrows():
        try:
            mn = float(r.get("min_years", "0") or 0)
            mx = float(r.get("max_years", "999") or 999)
            sc = int(r.get("score", "0") or 0)
            bands.append((mn, mx, sc))
        except Exception:
            continue
    return bands


def load_priority_mapping(path: str) -> Dict[str, int]:
    if not os.path.exists(path):
        return {"": 1, "low": 2, "medium": 3, "high": 4}
    df = pd.read_csv(path, dtype=str)
    mapping: Dict[str, int] = {}
    for _, r in df.iterrows():
        key = "" if pd.isna(r.get("key")) else str(r.get("key")).strip().lower()
        try:
            val = int(r.get("score"))
        except Exception:
            val = 1
        mapping[key] = val
    return mapping


def load_weights(path: str) -> Dict[str, float]:
    defaults = {"time_in_backlog": 0.5, "assigned_priority": 0.2, "subject_categories": 0.3}
    if not os.path.exists(path):
        return defaults
    try:
        df = pd.read_csv(path, dtype=str)
        out = {}
        for _, r in df.iterrows():
            k = str(r.get("factor", "")).strip()
            try:
                v = float(r.get("weight", ""))
            except Exception:
                continue
            out[k] = v
        for k, v in defaults.items():
            out.setdefault(k, v)
        return out
    except Exception:
        return defaults


def years_since(date_val) -> float | None:
    if pd.isna(date_val) or date_val is None or str(date_val).strip() == "":
        return None
    try:
        dt = pd.to_datetime(date_val, errors="coerce")
        if pd.isna(dt):
            return None
        today = pd.Timestamp.now()
        return float((today - dt).days) / 365.25
    except Exception:
        return None


def time_score_from_bands(accession_date, bands: List[Tuple[float, float, int]]) -> int:
    yrs = years_since(accession_date)
    if yrs is None:
        return 0
    for mn, mx, sc in bands:
        if mn <= yrs <= mx:
            return sc
    return 0


def priority_score_from_text(text: str, mapping: Dict[str, int]) -> int:
    if not text or str(text).strip() == "":
        return mapping.get("", 1)
    t = str(text).lower()
    for k, v in mapping.items():
        if k == "":
            continue
        if k in t:
            return v
    return mapping.get("", 1)


def subject_count_for_group(series_term: pd.Series, series_source: pd.Series) -> int:
    src = series_source.fillna("").astype(str).str.lower()
    mask = src.str.contains("subject category")
    terms = series_term.fillna("").astype(str)
    count = (terms[mask].str.strip() != "").sum()
    try:
        return int(count)
    except Exception:
        return 0


def first_nonempty(series: pd.Series) -> str:
    for v in series:
        if v is not None and str(v).strip() != "":
            return v
    return ""


def sum_numeric(series: pd.Series) -> float:
    total = 0.0
    for v in series:
        try:
            m = re.search(r"[0-9]+(?:\.[0-9]+)?", str(v))
            if m:
                total += float(m.group(0))
        except Exception:
            continue
    return total


def clean_and_load(input_path: str) -> pd.DataFrame:
    look_for = ["accession_date", "identifier", "subject_term"]
    header_row = find_header_row(input_path, look_for)
    if header_row != 0:
        print(f"Found header row at {header_row} (0-based)", file=sys.stderr)

    with open(input_path, 'r', encoding='utf-8-sig', newline='') as inf:
        header_line = None
        for i, line in enumerate(inf):
            if i < header_row:
                continue
            header_line = line
            break

        if header_line is None:
            raise RuntimeError('could not locate header line')

        remaining = itertools.chain([header_line], inf)
        reader = csv.reader(remaining)
        header = next(reader)
        header = [h.strip() for h in header]

        fd, tmp_path = tempfile.mkstemp(prefix='accessions_clean_', suffix='.csv')
        os.close(fd)
        with open(tmp_path, 'w', encoding='utf-8', newline='') as tmpf:
            writer = csv.writer(tmpf)
            writer.writerow(header)
            for row in reader:
                if len(row) > len(header):
                    row = row[: len(header) - 1] + [','.join(row[len(header) - 1 :])]
                elif len(row) < len(header):
                    row = row + [''] * (len(header) - len(row))
                writer.writerow(row)

    df = pd.read_csv(tmp_path, header=0, dtype=str, encoding='utf-8', keep_default_na=False)
    df.columns = df.columns.str.strip()

    try:
        os.remove(tmp_path)
    except Exception:
        pass

    # filter by linked_agent_role == 'Source' if present
    if 'linked_agent_role' in df.columns:
        df['linked_agent_role'] = df['linked_agent_role'].astype(str)
        mask = df['linked_agent_role'].str.strip().str.lower() == 'source'
        removed = len(df) - mask.sum()
        if removed:
            print(f"Filtered out {removed} rows where linked_agent_role != 'Source'", file=sys.stderr)
        df = df[mask]
    else:
        print("Warning: 'linked_agent_role' column not found; skipping agent-role filter", file=sys.stderr)

    return df


def run_pipeline(input_path: str, output_path: str, columns: List[str]) -> int:
    base = os.path.dirname(__file__)
    weights = load_weights(os.path.join(base, 'scoring_weights.csv'))
    pri_map = load_priority_mapping(os.path.join(base, 'priority_mapping.csv'))
    time_bands = load_time_bands(os.path.join(base, 'time_bands.csv'))

    df = clean_and_load(input_path)

    id_col = 'identifier'
    if id_col not in df.columns:
        print(f"Error: input does not contain required column '{id_col}'", file=sys.stderr)
        return 1

    # helper columns
    df['_accession_dt'] = pd.to_datetime(df.get('accession_date', ''), errors='coerce')
    df['_priority_num'] = df.apply(lambda r: priority_score_from_text(r.get('collection_management_processing_priority', ''), pri_map), axis=1)

    grouped = df.groupby(id_col)
    agg = grouped.agg(
        accession_date_min=('_accession_dt', lambda s: s.min()),
        priority_max=('_priority_num', lambda s: int(s.max()) if len(s) > 0 else 0),
        subject_count=('subject_term', lambda s: subject_count_for_group(s, df.loc[s.index, 'subject_source'])),
        processing_hours_sum=('collection_management_processing_hours_total', lambda s: sum_numeric(s)),
        collection_management_processing_status=(
            'collection_management_processing_status',
            lambda s: ', '.join(dict.fromkeys([str(x).strip() for x in s if str(x).strip() != '']))
        ),
        collection_management_extent=('collection_management_extent', lambda s: first_nonempty(s)),
        provenance=('provenance', lambda s: first_nonempty(s)),
        resource_title=('resource_title', lambda s: first_nonempty(s)),
    ).reset_index()

    agg['accession_date'] = agg['accession_date_min'].dt.strftime('%Y-%m-%d')

    allowed = {'new', 'backlog', 'partial'}
    def status_ok(s: str) -> bool:
        if not s or str(s).strip() == '':
            return False
        parts = [p.strip().lower() for p in str(s).split(',')]
        return any(p in allowed for p in parts)

    before = len(agg)
    agg = agg[agg['collection_management_processing_status'].apply(status_ok)]
    after = len(agg)
    print(f"Filtered groups by status: {before} -> {after}", file=sys.stderr)

    agg['time_score_raw'] = agg.apply(lambda r: time_score_from_bands(r.get('accession_date', ''), time_bands), axis=1)
    agg['priority_score_raw'] = agg['priority_max'].astype(int)
    agg['subject_count_raw'] = agg['subject_count'].astype(int)

    agg['priority_score'] = (
        agg['time_score_raw'] * weights.get('time_in_backlog', 0.5)
        + agg['priority_score_raw'] * weights.get('assigned_priority', 0.2)
        + agg['subject_count_raw'] * weights.get('subject_categories', 0.3)
    )

    agg = agg.sort_values(by='priority_score', ascending=False)
    agg['priority_rank'] = range(1, len(agg) + 1)

    out_df = pd.DataFrame()
    out_df['identifier'] = agg[id_col]
    for c in columns:
        if c == 'accession_date':
            out_df[c] = agg['accession_date']
        elif c == 'collection_management_processing_hours_total':
            out_df[c] = agg['processing_hours_sum']
        elif c == 'collection_management_processing_priority':
            out_df[c] = agg['priority_max']
        elif c == 'subject_term':
            out_df[c] = agg['subject_count'].astype(str)
        elif c in agg.columns:
            out_df[c] = agg[c]
        else:
            out_df[c] = ''

    out_df.insert(0, 'priority_score', agg['priority_score'].values)
    out_df.insert(0, 'priority_rank', agg['priority_rank'].values)

    out_df.to_csv(output_path, index=False, encoding='utf-8')
    print(f'Wrote {len(out_df)} grouped records to {output_path}')
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description='Combined generate+rank prioritization')
    parser.add_argument('--input', '-i', default='accessions.csv')
    parser.add_argument('--output', '-o', default='prioritized_ranked_grouped.csv')
    parser.add_argument('--columns', '-c', nargs='+')
    args = parser.parse_args()
    default_columns = [
        'identifier',
        'accession_date',
        'collection_management_extent',
        'collection_management_processing_hours_total',
        'collection_management_processing_priority',
        'collection_management_processing_status',
        'provenance',
        'resource_title',
        'subject_term',
        'subject_source',
    ]
    cols = args.columns if args.columns else default_columns
    return run_pipeline(args.input, args.output, cols)


if __name__ == '__main__':
    raise SystemExit(main())
