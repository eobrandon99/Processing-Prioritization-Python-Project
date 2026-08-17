#!/usr/bin/env python3
"""Score and rank prioritization records.

Reads a CSV (default `prioritization.csv`) with fields including subject_term and subject_source,
computes a priority score, and writes a ranked CSV (`prioritized_ranked.csv`).
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from typing import List

import pandas as pd


def years_since(date_str: str) -> float | None:
    """Return years since the given date string, or None if unparsable."""
    if not date_str or str(date_str).strip() == "":
        return None
    try:
        dt = pd.to_datetime(date_str, errors="coerce")
        if pd.isna(dt):
            return None
        today = pd.Timestamp.now()
        delta_days = (today - dt).days
        return float(delta_days) / 365.25
    except Exception:
        return None


def time_in_backlog_score(accession_date: str) -> int:
    """Score by years since accession: <3->1, 3-5->2, 6-8->3, 9+->4."""
    yrs = years_since(accession_date)
    if yrs is None:
        return 0
    if yrs < 3:
        return 1
    if yrs < 6:
        return 2
    if yrs < 9:
        return 3
    return 4


def priority_text_score(p: str) -> int:
    """Map collection_management_processing_priority text to numeric score."""
    if not p or str(p).strip() == "":
        return 1
    t = str(p).lower()
    if "high" in t:
        return 4
    if "medium" in t:
        return 3
    if "low" in t:
        return 2
    return 1


def subject_count_score(term: str, source: str) -> int:
    """Count how many subject terms are present where source contains 'Subject Category'.

    If the `subject_source` contains 'subject category' (case-insensitive), split
    the `subject_term` on common delimiters and return the count. Otherwise 0.
    """
    if not source or "subject category" not in str(source).lower():
        return 0
    if not term or str(term).strip() == "":
        return 0
    parts = re.split(r"[;|]+", str(term))
    # count non-empty parts
    return sum(1 for p in parts if p.strip() != "")


def score_row(row: pd.Series) -> float:
    """Compute total score as sum of time_score + priority_score + subject_count."""
    time_score = time_in_backlog_score(row.get("accession_date", ""))
    priority_score = priority_text_score(row.get("collection_management_processing_priority", ""))
    subjects = subject_count_score(row.get("subject_term", ""), row.get("subject_source", ""))
    return float(time_score + priority_score + subjects)


def generate(input_path: str, output_path: str, columns: List[str]) -> int:
    df = pd.read_csv(input_path, dtype=str, encoding="utf-8-sig", keep_default_na=False)
    df.columns = df.columns.str.strip()

    # Ensure columns exist
    for c in columns:
        if c not in df.columns:
            df[c] = ""

    # Filter by allowed processing statuses (only keep New, backlog, partial)
    status_col = "collection_management_processing_status"
    allowed = {"new", "backlog", "partial"}
    # normalize column to string then filter
    df[status_col] = df[status_col].fillna("").astype(str)
    before = len(df)
    df = df[df[status_col].str.strip().str.lower().isin(allowed)]
    after = len(df)
    print(f"Filtered rows by status: {before} -> {after}", file=sys.stderr)

    # Compute score
    df["priority_score"] = df.apply(score_row, axis=1)
    df = df.sort_values(by="priority_score", ascending=False)
    df["priority_rank"] = range(1, len(df) + 1)

    out_cols = ["priority_rank", "priority_score"] + columns
    df.to_csv(output_path, columns=out_cols, index=False, encoding="utf-8")
    print(f"Wrote ranked {len(df)} records to {output_path}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Rank prioritization CSV by computed score")
    parser.add_argument("--input", "-i", default="prioritization.csv", help="Input CSV (from generate_prioritization)")
    parser.add_argument("--output", "-o", default="prioritized_ranked.csv", help="Output ranked CSV")
    parser.add_argument("--columns", "-c", nargs='+', help="Columns to include in output")
    args = parser.parse_args()
    cols = args.columns if args.columns else [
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
    return generate(args.input, args.output, cols)


if __name__ == "__main__":
    raise SystemExit(main())
