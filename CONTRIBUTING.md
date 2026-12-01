# Contributing to MeshLint

MeshLint is a zero-dependency, deterministic 4-dimensional linter for static `.glb` (glTF 2.0) and `.stl` assets. Keep core CLI and test dependencies strictly within the Python 3.11+ standard library; only the optional read-only MCP adapter (`server.py`) uses `requirements-mcp.txt`.

## Verify a Change

Run the full unit test suite from the repository root:

```sh
python -B -m unittest discover -s tests -t . -v
```

Run a quick CLI smoke check on the bundled examples:

```sh
python -B -m mesh_lint check examples/crate_pass.glb --expect examples/expected_crate.json
python -B -m mesh_lint check examples/crate_fail.glb --expect examples/expected_crate.json --format agent-json
```

If you change any behavior in `mesh_lint/`, `examples/generate_examples.py`, or `server.py`:

- Add or update regression tests in `tests/test_mesh_lint.py` using deterministic pure-Python fixtures.
- Keep [README.md](README.md) and [README.zh-CN.md](README.zh-CN.md) strictly synchronized.
- Keep `docs/design/contract.md` aligned with exit codes, JSON fields, and preset thresholds.

## Report a Bug

Use the bug report issue template and include your OS, Python version, exact CLI command, exit code, stdout JSON, and stderr. Distinguish a mesh lint failure (`fail`, exit `1`) from an input/contract/output collision error (`invalid`, exit `2`).
