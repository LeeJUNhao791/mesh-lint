"""MeshLint: zero-dependency 4-dimensional linter for static GLB 2.0 and STL assets."""

__version__ = "0.1.0-preview.1"

from .linter import audit_model, run_cli
from .presets import PRESETS

__all__ = ["PRESETS", "__version__", "audit_model", "run_cli"]
