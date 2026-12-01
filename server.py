"""Optional local read-only stdio MCP adapter for MeshLint."""

from dataclasses import dataclass
import sys
from typing import Any, Literal

from mesh_lint.linter import audit_model

try:
    from mcp.server import MCPServer
    from mcp.types import ToolAnnotations
    HAS_MCP = True
except ImportError:
    MCPServer = None  # type: ignore[assignment]
    ToolAnnotations = None  # type: ignore[assignment]
    HAS_MCP = False


@dataclass
class LintResult:
    exit_code: int
    report: dict[str, Any]


def mesh_lint_check(
    model_path: str,
    preset: Literal["webgl-mobile", "3d-print", "ar-quicklook"] = "webgl-mobile",
) -> LintResult:
    """Audit a local .glb or .stl file across 4 quality dimensions without writing files.

    Matches `python -m mesh_lint check <model_path> --preset <preset> --format agent-json`.
    Returns exit_code (0=pass, 1=fail, 2=invalid) and the deterministic JSON report.
    """
    code, report, _ = audit_model(model_path, preset=preset, agent_json=True)
    return LintResult(exit_code=code, report=report)


mcp = MCPServer("mesh-lint") if HAS_MCP else None
if mcp is not None and ToolAnnotations is not None:
    mcp.tool(
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
    )(mesh_lint_check)


def main() -> int:
    if mcp is None:
        print(
            "Optional MCP dependency is not installed. Run: python -m pip install -r requirements-mcp.txt",
            file=sys.stderr,
        )
        return 2
    mcp.run(transport="stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
