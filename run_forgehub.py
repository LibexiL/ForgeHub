"""Entry script for PyInstaller builds and for running from source: python run_forgehub.py"""

import sys

from forgehub.app import main

if __name__ == "__main__":
    sys.exit(main())
