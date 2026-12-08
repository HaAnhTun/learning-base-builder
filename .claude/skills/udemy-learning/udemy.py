#!/usr/bin/env python3
"""Entry point of the udemy-learning skill: python <skill-dir>/udemy.py <command>.

Run it from the work folder: data/ and config.local.yaml (the Udemy token) are read and written there.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from engine.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
