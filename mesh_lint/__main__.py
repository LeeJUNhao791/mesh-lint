"""Module entry point for `python -m mesh_lint`."""

import sys

from .linter import run_cli


if __name__ == "__main__":
    sys.exit(run_cli())
