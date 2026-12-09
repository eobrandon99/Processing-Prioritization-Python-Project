#!/usr/bin/env python3
"""
Usage:
  python prioritize.py -i data/accessions.json -o prioritized_accessions.xlsx
  python prioritize.py --config-dir config -i data/accessions.json -o prioritized_accessions.xlsx

This script:
- reads the ASpace accessions JSON export (nested extent / collection management lists)
- looks up donors and subjects from agents.json by matching its accession_number to each identifier
- aggregates by `identifier` and scores grouped records using the editable CSV configs in `config/`
- falls back to a legacy workbook (`--legacy-data`, e.g. `data/legacy-data.xlsx`) for the subject
  score when an accession has no subject data of its own in the input
- writes a ranked report sorted by the computed priority score, as an Excel (.xlsx) file by
  default, or a .csv file if the output path ends in .csv

The config directory is resolved in this order:
1. `--config-dir` if supplied
2. a sibling `config/` directory next to the script
3. the script's own directory as a final fallback
"""
from __future__ import annotations

import argparse
import itertools
import json
import os
import re
import sys
import urllib.parse
from typing import Any, Dict, List, Tuple

import openpyxl.utils
import pandas as pd
from openpyxl.styles import Font

DEFAULT_ACCESSION_SEARCH_URL_BASE = "https://bentley.archivesspace.lib.umich.edu/accessions?utf8=%E2%9C%93&sort=title_sort+asc&q="
DEFAULT_SUBJECT_SOURCE = "ACCESSION SUBJECTS"


def load_url_base(path: str) -> str:
    """Loads the accession search URL base from a config text file"""
    if not path or not os.path.exists(path):
        return DEFAULT_ACCESSION_SEARCH_URL_BASE
    with open(path, encoding='utf-8-sig') as f:
        base = f.read().strip()
    return base or DEFAULT_ACCESSION_SEARCH_URL_BASE


def accession_search_url(identifier: str, url_base: str = DEFAULT_ACCESSION_SEARCH_URL_BASE) -> str:
    """Builds an ArchivesSpace accession search URL for the given identifier"""
    return url_base + urllib.parse.quote(str(identifier), safe='')


def load_time_bands(path: str) -> List[Tuple[float, float, int]]:
    """Loads user-defined time bands from config csv"""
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
    """Loads user-defined priority mapping from config csv"""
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

def load_weights(path: str) -> Dict[str, float]:
    """Loads user-defined scoring weights from config csv"""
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
    """Calculates years since accession date"""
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
    """Calculates time score based on years since accession and defined bands"""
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


def load_subject_source(path: str) -> str:
    """Loads the subject source string from a config text file"""
    if not path or not os.path.exists(path):
        return DEFAULT_SUBJECT_SOURCE
    with open(path, encoding='utf-8-sig') as f:
        source = f.read().strip()
    return source or DEFAULT_SUBJECT_SOURCE


def _subject_category_terms(series_term: Any, series_source: Any, subject_source: str = DEFAULT_SUBJECT_SOURCE) -> List[str]:
    term_series = series_term if isinstance(series_term, pd.Series) else pd.Series([series_term])
    source_series = series_source if isinstance(series_source, pd.Series) else pd.Series([series_source])

    src = source_series.fillna("").astype(str).str.lower()
    mask = src.str.contains(subject_source.lower(), regex=False)
    terms = term_series[mask].fillna("").astype(str).str.strip()
    unique_terms: List[str] = []
    seen = set()
    for t in terms:
        if t != "" and t.casefold() not in seen:
            seen.add(t.casefold())
            unique_terms.append(t)
    return unique_terms


def subject_count_for_group(series_term: Any, series_source: Any, subject_source: str = DEFAULT_SUBJECT_SOURCE) -> int:
    # Subjects sharing a top-level heading (text before " -- ") count once toward the score.
    top_levels = {t.split("--", 1)[0].strip().casefold() for t in _subject_category_terms(series_term, series_source, subject_source)}
    return len(top_levels)


def subjects_for_group(series_term: Any, series_source: Any, subject_source: str = DEFAULT_SUBJECT_SOURCE) -> str:
    return '; '.join(sorted(_subject_category_terms(series_term, series_source, subject_source), key=str.casefold))


# B-#### (dash required) or B-####-[A-U] (dashes optional, e.g. B1234A, B-1234A, B1234-A)
BEAL_LOCATION_RE = re.compile(
    r'(?<![A-Za-z0-9])[YGB](?:-\d{1,4}(?!\d)|-?\d{1,4}-?[A-U](?![A-Za-z0-9]))',
    re.IGNORECASE,
)
NCRC_LOCATION_RE = re.compile(r'(?<![\d-])[1-3]-\d{1,4}-[A-U](?![A-Za-z])', re.IGNORECASE)


def site_from_location(location: Any) -> str:
    """Returns 'Beal' and/or 'NCRC' (joined with ';') based on patterns found in the location text"""
    text = '' if location is None else str(location)
    sites: List[str] = []
    if BEAL_LOCATION_RE.search(text):
        sites.append('Beal')
    if NCRC_LOCATION_RE.search(text):
        sites.append('NCRC')
    return '; '.join(sites)


def first_nonempty(series: pd.Series) -> str:
    for v in series:
        if v is not None and str(v).strip() != "":
            return v
    return ""


def unique_values_list(series: pd.Series) -> List[str]:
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
    return values


def join_unique_values(series: pd.Series) -> str:
    return '; '.join(unique_values_list(series))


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


def normalize_identifier(value: Any) -> str:
    """Normalizes an accession identifier so legacy (e.g. 790.0) and current (790) forms match"""
    if value is None:
        return ''
    s = str(value).strip()
    try:
        f = float(s)
        if f.is_integer():
            return str(int(f))
    except (TypeError, ValueError):
        pass
    return s


LEGACY_SHEET_NAME = 'Accession Data and Scores'
LEGACY_IDENTIFIER_COL = 'E'
LEGACY_MHC_AREA_COL = 'AT'
LEGACY_UA_AREA_COL = 'AU'
LEGACY_IDENTITY_DESCRIPTORS_COL = 'AX'


def load_legacy_subject_scores(path: str) -> Dict[str, int]:
    """Loads the legacy workbook's fallback subject score (0-3) per accession identifier.

    Score is 1 for each of: a non-blank Primary MHC Collecting Area (AT), a non-blank
    Primary UA Collecting Area (AU), and a non-zero Identity Descriptors count (AX).
    Used only for accessions where the current export has no subject data of its own.
    """
    if not path or not os.path.exists(path):
        return {}
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        if LEGACY_SHEET_NAME not in wb.sheetnames:
            print(f"Warning: legacy data workbook '{path}' has no sheet '{LEGACY_SHEET_NAME}'; skipping fallback", file=sys.stderr)
            return {}
        ws = wb[LEGACY_SHEET_NAME]
        ident_idx = openpyxl.utils.column_index_from_string(LEGACY_IDENTIFIER_COL) - 1
        at_idx = openpyxl.utils.column_index_from_string(LEGACY_MHC_AREA_COL) - 1
        au_idx = openpyxl.utils.column_index_from_string(LEGACY_UA_AREA_COL) - 1
        ax_idx = openpyxl.utils.column_index_from_string(LEGACY_IDENTITY_DESCRIPTORS_COL) - 1

        scores: Dict[str, int] = {}
        for row in ws.iter_rows(min_row=2, values_only=True):
            if len(row) <= ax_idx:
                continue
            ident = row[ident_idx]
            if ident is None or str(ident).strip() == '':
                continue
            key = normalize_identifier(ident)

            score = 0
            at_val = row[at_idx]
            if at_val is not None and str(at_val).strip() != '':
                score += 1
            au_val = row[au_idx]
            if au_val is not None and str(au_val).strip() != '':
                score += 1
            ax_val = row[ax_idx]
            ax_str = '' if ax_val is None else str(ax_val).strip()
            try:
                ax_num = float(ax_str) if ax_str != '' else 0.0
            except ValueError:
                ax_num = 0.0
            if ax_num != 0:
                score += 1

            scores[key] = score
        return scores
    except Exception as exc:
        print(f"Warning: could not read legacy data workbook '{path}': {exc}", file=sys.stderr)
        return {}


def _read_json_records(path: str) -> List[Dict[str, Any]]:
    """Reads the 'records' list from a JSON export ({"info": ..., "records": [...]})"""
    with open(path, encoding='utf-8-sig') as f:
        data = json.load(f)
    if isinstance(data, dict):
        data = data.get('records', [])
    return [r for r in data if isinstance(r, dict)]


def _text(value: Any) -> str:
    return '' if value is None else str(value)


def load_agents_frame(path: str) -> pd.DataFrame:
    """Loads the agents JSON as a frame with accession_number, names_name, names_function (one row per name)"""
    columns = ['accession_number', 'names_name', 'names_function']
    rows = []
    for rec in _read_json_records(path):
        for n in rec.get('names') or []:
            rows.append({
                'accession_number': _text(rec.get('accession_number')),
                'names_name': _text(n.get('name')),
                'names_function': _text(n.get('function')),
            })
    return pd.DataFrame(rows, columns=columns, dtype=str)


def load_donor_map(path: str) -> Dict[str, str]:
    """Loads donor name(s) per accession identifier from the agents JSON export.

    Matches names_name to the accession identifier via accession_number. If an accession has
    any agents with names_function == 'Source', only those are used; otherwise all of its
    linked agents are used. Multiple agents for the same accession are joined with '; '.
    """
    if not path or not os.path.exists(path):
        return {}
    try:
        df = load_agents_frame(path)
        is_source = df['names_function'].str.strip().str.lower() == 'source'

        donor_map: Dict[str, str] = {}
        for ident, group in df.groupby('accession_number'):
            key = normalize_identifier(ident)
            # prefer Source agents; fall back to every linked agent when none is a Source
            src_mask = is_source.loc[group.index]
            if src_mask.any():
                group = group[src_mask]
            names: List[str] = []
            seen = set()
            for name in group['names_name']:
                n = str(name).strip()
                if n and n.casefold() not in seen:
                    seen.add(n.casefold())
                    names.append(n)
            donor_map[key] = '; '.join(names)
        return donor_map
    except Exception as exc:
        print(f"Warning: could not read agents data '{path}': {exc}", file=sys.stderr)
        return {}


def load_subject_map(path: str | None) -> Dict[str, List[Dict[str, Any]]]:
    """Loads subjects per accession identifier from the agents JSON export (its 'subjects' list)."""
    if not path or not os.path.exists(path):
        return {}
    try:
        subject_map: Dict[str, List[Dict[str, Any]]] = {}
        for rec in _read_json_records(path):
            subs = [s for s in (rec.get('subjects') or []) if isinstance(s, dict)]
            if subs:
                subject_map.setdefault(normalize_identifier(rec.get('accession_number')), []).extend(subs)
        return subject_map
    except Exception as exc:
        print(f"Warning: could not read subjects from '{path}': {exc}", file=sys.stderr)
        return {}


def load_accessions(path: str, subject_map: Dict[str, List[Dict[str, Any]]] | None = None) -> pd.DataFrame:
    """Flattens the nested accessions JSON into one row per position across each accession's
    subject / extent / collection management lists (shorter lists are padded with blanks).
    Subjects come from `subject_map` (built from agents.json), not from the accessions file.
    Downstream, rows are grouped back together by identifier."""
    subject_map = subject_map or {}
    columns = ['identifier', 'accession_date', 'subject_term', 'subject_source', 'extent_extent',
               'collection_management_processing_priority', 'collection_management_processing_status',
               'collection_management_processing_hours_total', 'collection_management_extent',
               'user_defined_text_1']
    rows: List[Dict[str, str]] = []
    for rec in _read_json_records(path):
        subjects = subject_map.get(normalize_identifier(rec.get('identifier')), [])
        extents = rec.get('extent') or []
        mgmts = rec.get('collection_management') or []
        user_defs = rec.get('user_defined') or []
        base = {
            'identifier': _text(rec.get('identifier')),
            'accession_date': _text(rec.get('accession_date')),
            'user_defined_text_1': _text((user_defs[0] or {}).get('text_1')) if user_defs else '',
        }
        if not (subjects or extents or mgmts):
            rows.append(dict(base))
            continue
        for sub, ext, cm in itertools.zip_longest(subjects, extents, mgmts, fillvalue={}):
            sub, ext, cm = sub or {}, ext or {}, cm or {}
            rows.append({
                **base,
                'subject_term': _text(sub.get('term')),
                'subject_source': _text(sub.get('source')),
                'extent_extent': _text(ext.get('extent')),
                'collection_management_processing_priority': _text(cm.get('processing_priority')),
                'collection_management_processing_status': _text(cm.get('processing_status')),
                'collection_management_processing_hours_total': _text(cm.get('processing_hours_total')),
                'collection_management_extent': _text(cm.get('extent')),
            })
    return pd.DataFrame(rows, columns=columns).fillna('').astype(str)


def resolve_output_path(output_path: str) -> str:
    out_path = os.path.abspath(output_path)
    parent = os.path.dirname(out_path)
    if parent and not os.path.exists(parent):
        os.makedirs(parent, exist_ok=True)
    return out_path


def _apply_donor_group_outline(ws, donor_group_ranks: List[int]) -> None:
    """Groups each donor block's rows so it can be collapsed in Excel, with the top
    (highest-scoring) row as the group's summary row. Rows are left expanded because Excel's
    filter dropdown omits values from hidden rows."""
    ws.sheet_properties.outlinePr.summaryBelow = False
    start = 0
    n = len(donor_group_ranks)
    for i in range(1, n + 1):
        if i == n or donor_group_ranks[i] != donor_group_ranks[start]:
            group_size = i - start
            for offset in range(1, group_size):
                excel_row = start + offset + 2  # +1 for header row, +1 for 1-based indexing
                ws.row_dimensions[excel_row].outline_level = 1
            start = i


NARROW_COLUMN_WIDTHS = {'dnr_grp_rank': 11, 'donor': 30, 'ind_rank': 9, 'weighted_score': 10, 'subjects': 35, 
                        'urgency_score': 13, 'subject_score': 13}


def _write_subject_sheet(writer, df: pd.DataFrame, url_map: dict | None = None) -> None:
    """Writes a 'By Subject' sheet with one row per (subject, accession) so Excel's filter
    dropdown lists individual subjects instead of each accession's combined subject string."""
    if 'subjects' not in df.columns or 'identifier' not in df.columns:
        return
    keep = [c for c in ('identifier', 'dnr_grp_rank', 'ind_rank', 'weighted_score', 'donor') if c in df.columns]
    rows = []
    for _, r in df.iterrows():
        for subject in str(r['subjects'] or '').split('; '):
            if subject.strip():
                rows.append({'subject': subject.strip(), **{c: r[c] for c in keep}})
    if not rows:
        return
    sub_df = pd.DataFrame(rows)
    sub_df = sub_df.sort_values(by=['subject'] + (['ind_rank'] if 'ind_rank' in keep else []),
                                key=lambda s: s.str.casefold() if s.dtype == object else s)
    sheet_name = 'By Subject'
    sub_df.to_excel(writer, index=False, sheet_name=sheet_name)
    ws = writer.sheets[sheet_name]
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = ws.dimensions
    for col_idx, col_name in enumerate(sub_df.columns, start=1):
        letter = openpyxl.utils.get_column_letter(col_idx)
        ws.cell(row=1, column=col_idx).font = Font(bold=True)
        if col_name == 'identifier':
            ws.column_dimensions[letter].width = 20
            for row_idx, ident in enumerate(sub_df['identifier'], start=2):
                url = (url_map or {}).get(ident)
                if url:
                    cell = ws.cell(row=row_idx, column=col_idx)
                    cell.hyperlink = url
                    cell.style = 'Hyperlink'
        elif col_name == 'subject':
            ws.column_dimensions[letter].width = 45
        else:
            ws.column_dimensions[letter].width = NARROW_COLUMN_WIDTHS.get(col_name, 20)


def _save_df(df: pd.DataFrame, path: str, extent_cols: List[str] | None = None) -> None:
    url_map: dict = {}
    if 'accession_url' in df.columns:
        if 'identifier' in df.columns:
            url_map = dict(zip(df['identifier'], df['accession_url']))
        df = df.drop(columns='accession_url')
    if path.lower().endswith('.xlsx'):
        with pd.ExcelWriter(path, engine='openpyxl') as writer:
            df.to_excel(writer, index=False, sheet_name='Prioritized Accessions')
            ws = writer.sheets['Prioritized Accessions']
            ws.freeze_panes = 'A2'
            if 'subjects' in df.columns:
                subjects_loc = df.columns.get_loc('subjects')
                assert isinstance(subjects_loc, int)
                subjects_letter = openpyxl.utils.get_column_letter(subjects_loc + 1)
                ws.auto_filter.ref = f'{subjects_letter}1:{subjects_letter}{len(df) + 1}'
            for col_idx, col_name in enumerate(df.columns, start=1):
                letter = openpyxl.utils.get_column_letter(col_idx)
                if col_name in NARROW_COLUMN_WIDTHS:
                    ws.column_dimensions[letter].width = NARROW_COLUMN_WIDTHS[col_name]
                else:
                    content_len = df.iloc[:, col_idx - 1].fillna('').astype(str).map(len).max() if len(df) else 0
                    longest = max(int(content_len), len(str(col_name)))
                    ws.column_dimensions[letter].width = min(max(longest + 2, 10), 20)
                cell = ws.cell(row=1, column=col_idx)
                cell.font = Font(bold=True)
            if 'identifier' in df.columns:
                id_loc = df.columns.get_loc('identifier')
                assert isinstance(id_loc, int)
                id_col = id_loc + 1
                for row_idx, ident in enumerate(df['identifier'], start=2):
                    url = url_map.get(ident)
                    if not url:
                        continue
                    cell = ws.cell(row=row_idx, column=id_col)
                    cell.hyperlink = url
                    cell.style = 'Hyperlink'
            if 'dnr_grp_rank' in df.columns:
                _apply_donor_group_outline(ws, df['dnr_grp_rank'].tolist())
            if extent_cols and len(extent_cols) > 1:
                first_loc = df.columns.get_loc(extent_cols[1])
                last_loc = df.columns.get_loc(extent_cols[-1])
                assert isinstance(first_loc, int) and isinstance(last_loc, int)
                first_letter = openpyxl.utils.get_column_letter(first_loc + 1)
                last_letter = openpyxl.utils.get_column_letter(last_loc + 1)
                ws.sheet_properties.outlinePr.summaryRight = False
                ws.column_dimensions.group(first_letter, last_letter, outline_level=1, hidden=True)
            _write_subject_sheet(writer, df, url_map)
    else:
        df.to_csv(path, index=False, encoding='utf-8')


def write_output_file(df: pd.DataFrame, output_path: str, extent_cols: List[str] | None = None) -> str:
    path = resolve_output_path(output_path)
    try:
        _save_df(df, path, extent_cols=extent_cols)
        return path
    except PermissionError:
        stem, ext = os.path.splitext(os.path.basename(path))
        ts = pd.Timestamp.now().strftime('%Y%m%d_%H%M%S')
        alt = os.path.join(os.path.dirname(path), f'{stem}_{ts}{ext}')
        try:
            _save_df(df, alt, extent_cols=extent_cols)
            print(f"Warning: output file '{path}' is not writable; wrote to '{alt}' instead.", file=sys.stderr)
            return alt
        except PermissionError:
            raise


def run_pipeline(input_path: str, output_path: str, columns: List[str], config_dir: str | None = None, legacy_data_path: str | None = None, agents_data_path: str | None = None) -> int:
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
    url_base = load_url_base(config_path('url_base.txt'))
    subject_source = load_subject_source(config_path('subject_source.txt'))

    df = load_accessions(input_path, load_subject_map(agents_data_path))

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
        subject_count=('subject_term', lambda s: subject_count_for_group(s, df.loc[s.index, 'subject_source'], subject_source)),
        subjects=('subject_term', lambda s: subjects_for_group(s, df.loc[s.index, 'subject_source'], subject_source)),
        processing_hours_sum=('collection_management_processing_hours_total', lambda s: sum_numeric(s)),
        collection_management_processing_status=(
            'collection_management_processing_status',
            lambda s: ', '.join(dict.fromkeys([str(x).strip() for x in s if str(x).strip() != '']))
        ),
        collection_management_extent=('collection_management_extent', lambda s: first_nonempty(s)),
        extent_extent_list=('extent_extent', lambda s: unique_values_list(s)),
        location=('user_defined_text_1', lambda s: first_nonempty(s)),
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

    legacy_scores = load_legacy_subject_scores(legacy_data_path) if legacy_data_path else {}
    if legacy_scores:
        def _subject_score_with_fallback(row):
            if row['subject_count_raw'] > 0:
                return row['subject_count_raw']
            return legacy_scores.get(normalize_identifier(row[id_col]), 0)
        used_fallback = (agg['subject_count_raw'] == 0) & agg[id_col].apply(lambda v: normalize_identifier(v) in legacy_scores)
        agg['subject_count_raw'] = agg.apply(_subject_score_with_fallback, axis=1)
        agg['subject_count'] = agg['subject_count_raw']
        print(f"Applied legacy subject-score fallback to {int(used_fallback.sum())} accession(s)", file=sys.stderr)

    agg['priority_score'] = (
        agg['time_score_raw'] * weights.get('time_in_backlog', 0.5)
        + agg['priority_score_raw'] * weights.get('assigned_priority', 0.2)
        + agg['subject_count_raw'] * weights.get('subject_categories', 0.3)
    )

    # rank purely by score, before donor grouping reorders the rows
    agg = agg.sort_values(by='priority_score', ascending=False)
    agg['ungrouped_rank'] = range(1, len(agg) + 1)

    donor_map = load_donor_map(agents_data_path) if agents_data_path else {}
    agg['donor'] = agg[id_col].apply(lambda v: donor_map.get(normalize_identifier(v), ''))

    # --- group accessions by (individual) donor, prioritize each group by its highest-scoring accession ---
    def split_donors(text: str) -> List[str]:
        if not text:
            return []
        return [d.strip() for d in str(text).split(';') if d.strip()]

    donor_best_score: Dict[str, float] = {}
    for donor_text, score in zip(agg['donor'], agg['priority_score']):
        for name in split_donors(donor_text):
            key = name.casefold()
            if score > donor_best_score.get(key, float('-inf')):
                donor_best_score[key] = score

    def best_donor_group(donor_text: str, own_score: float) -> Tuple[str, float]:
        names = split_donors(donor_text)
        if not names:
            return ('', own_score)
        best = max(names, key=lambda n: (donor_best_score.get(n.casefold(), own_score), n.casefold()))
        return (best, donor_best_score.get(best.casefold(), own_score))

    groupings = [best_donor_group(d, s) for d, s in zip(agg['donor'], agg['priority_score'])]
    agg['donor_group'] = [g[0] for g in groupings]
    agg['donor_group_score'] = [g[1] for g in groupings]

    donor_sort_key = [
        g.casefold() if g else f'__no_donor__{ident}'
        for g, ident in zip(agg['donor_group'], agg[id_col])
    ]
    order = sorted(set(zip(donor_sort_key, agg['donor_group_score'])), key=lambda t: (-t[1], t[0]))
    donor_group_rank_map = {key: i + 1 for i, (key, _) in enumerate(order)}
    agg['donor_group_rank'] = [donor_group_rank_map[k] for k in donor_sort_key]

    agg = agg.sort_values(by=['donor_group_rank', 'priority_score'], ascending=[True, False])

    out_df = pd.DataFrame()
    out_df['donor_group_rank'] = agg['donor_group_rank']
    out_df['individual_rank'] = agg['ungrouped_rank']
    out_df['priority_score'] = agg['priority_score']
    out_df['identifier'] = agg[id_col]
    out_df['donor'] = agg['donor']
    out_df['accession_url'] = agg[id_col].apply(lambda v: accession_search_url(v, url_base))
    for c in columns:
        if c == 'accession_date':
            out_df[c] = agg['accession_date']
        elif c == 'collection_management_processing_hours_total':
            out_df[c] = agg['processing_hours_sum']
        elif c == 'collection_management_processing_priority':
            out_df[c] = agg['priority_max']
        elif c == 'extent_extent':
            extent_lists: List[List[str]] = agg['extent_extent_list'].tolist()
            max_extent_count = max((len(lst) for lst in extent_lists), default=0)
            for i in range(max_extent_count):
                out_df[f'extent_{i + 1}'] = [lst[i] if i < len(lst) else '' for lst in extent_lists]
        elif c == 'date_score':
            out_df[c] = agg['date_score']
        elif c == 'subject_term':
            out_df[c] = agg['subject_count'].astype(str)
        elif c == 'user_defined_text_1':
            out_df['location'] = agg['location']
            out_df['site'] = agg['location'].apply(site_from_location)
        elif c in agg.columns:
            out_df[c] = agg[c]
        else:
            out_df[c] = ''

    out_df = out_df.rename(columns={
        'donor_group_rank': 'dnr_grp_rank',
        'individual_rank': 'ind_rank',
        'priority_score': 'weighted_score',
        'collection_management_processing_status': 'proc_status',
        'collection_management_processing_priority': 'urgency_score',
        'subject_term': 'subject_score',
    })

    extent_cols = [c for c in out_df.columns if re.fullmatch(r'extent_\d+', c)]
    desired_order = (
        ['dnr_grp_rank', 'ind_rank', 'weighted_score', 'donor', 'identifier', 'proc_status',
         'accession_date', 'date_score']
        + extent_cols
        + ['site', 'location', 'urgency_score', 'subjects', 'subject_score']
    )
    ordered = [c for c in desired_order if c in out_df.columns]
    remaining = [c for c in out_df.columns if c not in ordered]
    out_df = out_df[ordered + remaining]

    final_output = write_output_file(out_df, output_path, extent_cols=extent_cols)
    print(f'Wrote {len(out_df)} grouped records to {final_output}')
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description='Combined generate+rank prioritization')
    parser.add_argument('--input', '-i', default=os.path.join('data', 'accessions.json'))
    parser.add_argument('--output', '-o', default='prioritized_accessions.xlsx')
    parser.add_argument('--columns', '-c', nargs='+')
    parser.add_argument('--config-dir', dest='config_dir', help='Optional directory containing config CSVs (scoring_weights.csv, priority_mapping.csv, time_bands.csv)')
    parser.add_argument('--legacy-data', dest='legacy_data', help="Optional legacy workbook (.xlsx) used as a subject-score fallback for accessions with no subject data in the input")
    parser.add_argument('--agents-data', dest='agents_data', help="Agents export (agents.json) used to look up the donor (Source agent) name and subjects for each accession")
    args = parser.parse_args()
    default_columns = [
        'identifier',
        'accession_date',
        'extent_extent',
        'user_defined_text_1',
        'collection_management_processing_priority',
        'collection_management_processing_status',
        'subject_term',
        'subjects',
        'date_score',
    ]
    cols = args.columns if args.columns else default_columns

    input_path = args.input
    if not os.path.exists(input_path):
        # Try the most common project layouts so the script can be run from the repo root or a subfolder.
        script_data = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')
        candidates = [
            os.path.join(base_dir, 'accessions.json')
            for base_dir in (script_data, 'data', '.', 'input', os.path.join('data', 'input'))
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

    legacy_data_path = args.legacy_data
    if not legacy_data_path:
        candidates = [
            'legacy-data.xlsx',
            os.path.join('data', 'legacy-data.xlsx'),
            os.path.join('input', 'legacy-data.xlsx'),
        ]
        for c in candidates:
            if os.path.exists(c):
                legacy_data_path = c
                break
    if legacy_data_path and os.path.exists(legacy_data_path):
        print(f"Using legacy subject-score fallback data from '{legacy_data_path}'", file=sys.stderr)
    else:
        legacy_data_path = None

    agents_data_path = args.agents_data
    if not agents_data_path:
        candidates = [os.path.join(d, 'agents.json') for d in ('.', 'data', 'input')]
        for c in candidates:
            if os.path.exists(c):
                agents_data_path = c
                break
    if agents_data_path and os.path.exists(agents_data_path):
        print(f"Using donor lookup data from '{agents_data_path}'", file=sys.stderr)
    else:
        agents_data_path = None

    return run_pipeline(
        input_path,
        args.output,
        cols,
        config_dir=args.config_dir,
        legacy_data_path=legacy_data_path,
        agents_data_path=agents_data_path,
    )


if __name__ == '__main__':
    raise SystemExit(main())
