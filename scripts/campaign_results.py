#!/usr/bin/env python3
"""Write campaign timing tables from run.json records."""

from __future__ import annotations

import sys

from vcfd.campaign.cli import main

if __name__ == "__main__":
    argv = sys.argv[1:]
    if not argv or argv[0] != "table":
        argv = ["table", *argv]
    raise SystemExit(main(argv))
