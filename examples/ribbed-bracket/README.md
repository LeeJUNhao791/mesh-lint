# Actual CAD export acceptance / 实际 CAD 导出验收

These are existing OpenCascade exports of the public, self-authored RB-001
Rev A ribbed bracket: CAD X/Y/Z spans **57 × 29 × 35 mm**, an 8 mm bore,
and 1,044 triangles per export. They are actual CAD-derived mesh inputs,
not AI-generated assets, hardware measurements or manufacturing acceptance.
This acceptance reuses the exported bytes; it does not rerun OpenCascade.

这两个文件来自公开、自行设计的 RB-001 Rev A 加强筋支架的 OpenCascade
导出，CAD X/Y/Z 尺寸为 **57 × 29 × 35 mm**，孔径 8 mm，每个导出
有 1,044 个三角形。这是实际 CAD 派生网格验收，不是真实 AI 生成资产、
硬件实测或制造验收。本次复用已有导出文件，没有重新运行 OpenCascade。

## Provenance / 来源

Both files are copied byte-for-byte from the MIT-licensed
[immutable public source directory](https://github.com/LeeJUNhao791/glb-dimension-check/tree/4b957e835e8285912211c14a5cb0deccfc616d8f/examples/meshassert-ribbed-bracket/fixtures).
Its `ribbed_bracket.py` defines the dimensions and explicitly converts CAD
Z-up millimetres to GLB Y-up metres. The original source path is
`examples/meshassert-ribbed-bracket/fixtures/ribbed_bracket.<extension>`.
The automated acceptance test verifies these SHA-256 hashes before use:

两个文件逐字节复制自上述 MIT 许可的固定提交目录。该目录的
`ribbed_bracket.py` 定义尺寸，并明确将 CAD 的 Z 向上、毫米坐标转换为
GLB 的 Y 向上、米坐标。自动验收测试核对以下 SHA-256：

| File / 文件 | SHA-256 |
| --- | --- |
| `ribbed_bracket.glb` | `f03e4ea258ee833b745003156564cd8f1314cef8c6813b56cb6271c1506580cb` |
| `ribbed_bracket.stl` | `4e30e8254f6655a63cc0763a2304792a29007fc9feac5bd5f5838f0b8a7751f6` |

## Reproduce / 复现

From the MeshLint repository root, with Python 3.11+ and no extra packages:
在 MeshLint 仓库根目录运行，需要 Python 3.11+，无需额外依赖：

```sh
python -B -m mesh_lint check examples/ribbed-bracket/ribbed_bracket.glb --expect examples/ribbed-bracket/expected-glb.json --format agent-json --out cad-glb-report
python -B -m mesh_lint check examples/ribbed-bracket/ribbed_bracket.stl --expect examples/ribbed-bracket/expected-stl.json --stl-unit mm --preset 3d-print --format agent-json --out cad-stl-report
python -B -m unittest tests.test_cad_exports -v
```

Both CLI commands intentionally exit **1**, with only `PIVOT_OFF_CENTER_XZ`:
the CAD corner origin is preserved. The test command exits **0** by asserting
these findings. Use new output directories each time; an existing path exits 2.
Each output directory contains JSON, HTML and the 3-view SVG.

两条 CLI 命令都应返回 **1**，唯一提示为 `PIVOT_OFF_CENTER_XZ`：原始
CAD 的角点原点被保留。测试命令通过断言这些预期发现返回 **0**。
每次使用新的输出目录，已有路径返回 2。目录内包含 JSON、HTML 和三视图 SVG。

| Case / 情况 | World X/Y/Z spans (mm) / 世界坐标尺寸 | Bounds min → max (mm) / 包围盒 | Result / 结果 |
| --- | --- | --- | --- |
| Original GLB / 原始 GLB | 57 / 35 / 29 | (0, 0, -29) → (57, 35, 0) | Grounded, off-center / 贴地、偏心 |
| Original STL / 原始 STL | 57 / 29 / 35 | (0, 0, 0) → (57, 29, 35) | Y=0, off-center / Y=0、偏心 |
| GLB transform control / GLB 变换对照 | 114 / 35 / 29 | (-57, 10, -14.5) → (57, 45, 14.5) | Centered, floating 10 mm / 居中、悬空 10 mm |

Contracts use ±0.15 mm per axis. MeshLint uses world X/Y/Z directly and always
checks ground at Y=0; it does not infer STL's up-axis. Thus STL's `grounded`
result is a Y=0 check, not proof of correct placement on its CAD Z-up base.
Both original exports pass dimensions and the edge-incidence screen; GLB
passes the WebGL budget (12 primitives, 1 node, no textures), while STL's
WebGL budget is `not_applicable`.

尺寸合同逐轴容差为 ±0.15 mm。MeshLint 直接使用世界 X/Y/Z 坐标，并固定
检查 Y=0 地面，不推断 STL 的向上轴。因此 STL 的 `grounded` 仅表示
Y=0 检查通过，不证明其 CAD Z 向上底面摆放正确。原始导出均通过尺寸和
边关联拓扑筛查；GLB 通过 WebGL 预算（12 个图元、1 个节点、无纹理），
STL 的 WebGL 预算为 `not_applicable`。

The automated test additionally keeps the GLB binary mesh unchanged, sets its
mesh node X scale to 2 and adds a parent translation (-0.057, 0.01, 0.0145) m.
This deliberately modified control verifies nested world transforms and the
`PIVOT_FLOATING` finding, not a second original CAD export. Tests check CLI
exit/status, saved JSON equality, dimensions, topology, grounding and the SVG
numeric bounds and labels against independently specified expected values.
CI runs this test with the existing unittest suite.

自动测试还保持 GLB 二进制网格不变，将网格节点 X 缩放设为 2，增加父节点
平移 (-0.057, 0.01, 0.0145) 米。这是人为修改的对照，用于验证嵌套世界
变换和 `PIVOT_FLOATING` 提示，不是另一个原始 CAD 导出。测试核对 CLI
退出码/状态、保存的 JSON 一致性、尺寸、拓扑、贴地状态，以及 SVG 数值
边界和标签是否符合独立给定的预期值；现有 CI 测试套件会运行这些检查。

An edge-incidence pass does not certify self-intersection freedom, vertex-link
manifoldness, printability or hardware fitness. SVG checks here are numeric/XML
checks, not a claim of interactive viewer or real AI workflow validation.

边关联筛查通过不等于无自交、顶点流形、可打印或硬件适配认证。此处 SVG
检查属于数值/XML 验证，不代表交互查看器或真实 AI 工作流验收。
