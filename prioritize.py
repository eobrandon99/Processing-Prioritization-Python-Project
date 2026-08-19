#!/usr/bin/env python3
"""
Usage:
  python prioritize.py -i data/accessions.csv -o prioritized_accessions.csv
  python prioritize.py --config-dir config -i data/accessions.csv -o prioritized_accessions.csv

This script:
- detects the real header row in the ASpace accessions export
- cleans uneven rows and embedded-newline fields into a temporary CSV
- filters rows by `linked_agent_role == 'Source'` when that column is present
- aggregates by `identifier` and scores grouped records using the editable CSV configs in `config/`
- writes a ranked CSV sorted by the computed priority score

The config directory is resolved in this order:
1. `--config-dir` if supplied
2. a sibling `config/` directory next to the script
3. the script's own directory as a final fallback
"""
from __future__ import annotations

import argparse
import csv
import itertools
import os
import re
import sys
import tempfile
from typing import Any, Dict, List, Tuple

import pandas as pd

"""Looks for a header row in the raw ASpace accessions report"""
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

"""Loads user-defined time bands from config csv"""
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

"""Loads user-defined priority mapping from config csv"""
def load_priority_mapping(path: str) -> Dict[str, int]:
    if not os.path.exists(path):
        return {"": 1, "low": 2, "medium": 3, "high": 4}
    df = pd.read_csv(path, dtype=str)
    mapping: Dict[str, int] = {}
    for _, r in df.iterrows():
        key = "" if pd.isna(r.get("key")) else str(r.get("key")).strip().lower()
        score_value = r.get("score")
        try:
            val = int(str(score_value).strip()) if score_value is not None and str(score_value).strip() != "" else 1
        except Exception:
            val = 1
        mapping[key] = val
    return mapping

"""Loads user-defined scoring weights from config csv"""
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

"""Calculates years since accession date"""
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

"""Calculates time score based on years since accession and defined bands"""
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


def subject_count_for_group(series_term: Any, series_source: Any) -> int:
    term_series = series_term if isinstance(series_term, pd.Series) else pd.Series([series_term])
    source_series = series_source if isinstance(series_source, pd.Series) else pd.Series([series_source])

    src = source_series.fillna("").astype(str).str.lower()
    mask = src.str.contains("subject category")
    terms = term_series.fillna("").astype(str)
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


def join_unique_values(series: pd.Series) -> str:
    values: List[str] = []
    seen = set()
    for v in series:
        if v is None:
            continue
        text = str(v).strip()
        if text == "":
            continue
        for part in re.split(r"[;\n]+", text):
            cleaned = part.strip()
            if cleaned and cleaned.lower() not in seen:
                seen.add(cleaned.lower())
                values.append(cleaned)
    return '; '.join(values)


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


def resolve_output_path(output_path: str) -> str:
    out_path = os.path.abspath(output_path)
    parent = os.path.dirname(out_path)
    if parent and not os.path.exists(parent):
        os.makedirs(parent, exist_ok=True)
    return out_path


def write_output_csv(df: pd.DataFrame, output_path: str) -> str:
    path = resolve_output_path(output_path)
    try:
        df.to_csv(path, index=False, encoding='utf-8')
        return path
    except PermissionError:
        stem = os.path.splitext(os.path.basename(path))[0]
        ts = pd.Timestamp.now().strftime('%Y%m%d_%H%M%S')
        alt = os.path.join(os.path.dirname(path), f'{stem}_{ts}.csv')
        try:
            df.to_csv(alt, index=False, encoding='utf-8')
            print(f"Warning: output file '{path}' is not writable; wrote to '{alt}' instead.", file=sys.stderr)
            return alt
        except PermissionError:
            raise


def run_pipeline(input_path: str, output_path: str, columns: List[str], config_dir: str | None = None) -> int:
    base = os.path.dirname(__file__)

    def config_path(filename: str) -> str:
        # Prefer an explicit config dir, then a sibling config/ folder, then the script directory.
        candidates = []
        if config_dir:
            candidates.append(os.path.join(config_dir, filename))
        candidates.extend([os.path.join(base, 'config', filename), os.path.join(base, filename)])
        for p in candidates:
            if os.path.exists(p):
                return p
        # Return the first candidate so the loaders can fall back to built-in defaults.
        return candidates[0]

    weights = load_weights(config_path('scoring_weights.csv'))
    pri_map = load_priority_mapping(config_path('priority_mapping.csv'))
    time_bands = load_time_bands(config_path('time_bands.csv'))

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
        extent_extent=('extent_extent', lambda s: join_unique_values(s)),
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
    agg['date_score'] = agg['time_score_raw'].astype(int)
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
        elif c == 'extent_extent':
            out_df[c] = agg['extent_extent']
        elif c == 'date_score':
            out_df[c] = agg['date_score']
        elif c == 'subject_term':
            out_df[c] = agg['subject_count'].astype(str)
        elif c in agg.columns:
            out_df[c] = agg[c]
        else:
            out_df[c] = ''

    out_df.insert(0, 'priority_score', agg['priority_score'].tolist())
    out_df.insert(0, 'priority_rank', agg['priority_rank'].tolist())

    final_output = write_output_csv(out_df, output_path)
    print(f'Wrote {len(out_df)} grouped records to {final_output}')
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description='Combined generate+rank prioritization')
    parser.add_argument('--input', '-i', default='accessions.csv')
    parser.add_argument('--output', '-o', default='prioritized_accessions.csv')
    parser.add_argument('--columns', '-c', nargs='+')
    parser.add_argument('--config-dir', dest='config_dir', help='Optional directory containing config CSVs (scoring_weights.csv, priority_mapping.csv, time_bands.csv)')
    args = parser.parse_args()
    default_columns = [
        'identifier',
        'accession_date',
        'extent_extent',
        'collection_management_processing_priority',
        'collection_management_processing_status',
        'provenance',
        'resource_title',
        'subject_term',
        'date_score',
    ]
    cols = args.columns if args.columns else default_columns

    input_path = args.input
    if not os.path.exists(input_path):
        # Try the most common project layouts so the script can be run from the repo root or a subfolder.
        candidates = [
            'accessions.csv',
            os.path.join('data', 'accessions.csv'),
            os.path.join('input', 'accessions.csv'),
            os.path.join('data', 'input', 'accessions.csv'),
        ]
        found = None
        for c in candidates:
            if os.path.exists(c):
                found = c
                break
        if found:
            print(f"Input file '{input_path}' not found — using '{found}'", file=sys.stderr)
            input_path = found
        else:
            print(f"Error: input file '{input_path}' not found and no fallback located.", file=sys.stderr)
            return 2

    return run_pipeline(input_path, args.output, cols, config_dir=args.config_dir)


if __name__ == '__main__':
    raise SystemExit(main())
