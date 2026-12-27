"""Run with python -I -S run.py. No installation or package manager required."""
from pathlib import Path
import sys

if __name__ == "__main__":
    if sys.version_info < (3, 12):
        raise SystemExit("Python 3.12+ required.")
    sys.path.append(str(Path(__file__).resolve().parent))
    from invest.cli import main

    raise SystemExit(main())
