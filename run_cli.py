"""ENTRY POINT: terminal chat, configuration status and memory management.

    python run_cli.py            # chat
    python run_cli.py --help     # everything else
"""

import sys

from core.cli import main

if __name__ == "__main__":
    sys.exit(main())
