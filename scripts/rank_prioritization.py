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
    runpy.run_path(prioritize_path, run_name='__main__')


if __name__ == '__main__':
    raise SystemExit(main())
