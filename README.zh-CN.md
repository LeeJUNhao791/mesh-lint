# MeshLint

[English](README.md) · [简体中文](README.zh-CN.md)

[![CI](https://github.com/LeeJUNhao791/mesh-lint/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/LeeJUNhao791/mesh-lint/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/LeeJUNhao791/mesh-lint?include_prereleases)](https://github.com/LeeJUNhao791/mesh-lint/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

零依赖 3D 资产四维质检工具：离线筛查静态 `.glb` 与 `.stl` 模型的单位缩放错误、拓扑缺陷、悬空/偏心锚点与 WebGL 资源预算超标。

Zero-dependency 4-dimensional linter for static `.glb` and `.stl` 3D assets — catch unit scale errors, broken topology, floating pivots, and WebGL budget overruns before publishing or handing off to AI 3D agents.

![MeshLint 三视图 X-Ray 诊断卡：展示包围盒尺寸、边界边、非流形边、悬空锚点与 4096px 纹理超标](docs/assets/meshlint-demo.svg)

![MeshLint 15 秒离线命令行演示：覆盖 GLB/STL 缺陷拦截、确定性修复建议、防覆盖保护与干净合成夹具通过](docs/assets/meshlint-demo.gif)

*15 秒终端回放由内置合成夹具上的真实离线 `mesh_lint` 命令行执行结果渲染生成（`crate_fail.glb`、`crate_pass.glb`、`bracket_open_fail.stl`、`bracket_pass.stl`；非真实 CAD 工程录制）。完整脱敏逐字记录见 [meshlint-demo-transcript.txt](docs/assets/meshlint-demo-transcript.txt)。*

## 快速开始

核心 CLI 与单元测试仅依赖 Python 3.11+ 标准库，**零第三方依赖**。

```sh
# 通过示例（对照 expected_crate.json 检查 GLB）
python -m mesh_lint check examples/crate_pass.glb --expect examples/expected_crate.json

# 失败示例（输出确定性 AI 修复建议与 X-Ray 诊断输出目录）
python -m mesh_lint check examples/crate_fail.glb --expect examples/expected_crate.json --format agent-json --out lint-report

# STL 筛查（支持二进制或 ASCII；webgl_budget 如实标注 not_applicable）
python -m mesh_lint check examples/bracket_pass.stl --preset 3d-print
```

## 四维检查项

| 维度 | 检查内容 | `.glb` | `.stl` |
| --- | --- | --- | --- |
| `geometry_units` | 世界坐标包围盒 X/Y/Z 跨度、`--expect` 公差校验与 `1000x` 毫米/米导出错位识别 | 支持（`m` -> `mm`） | 支持（默认 `mm`，或 `--stl-unit m`） |
| `topology` | 顶点合并后的边关联筛查：开放边界边（`count == 1`）、非流形边（`count > 2`）与退化三角形 | 支持 | 支持 |
| `pivot_grounding` | `min_y` 地面贴合偏移（`grounded` / `floating` / `sunken`）及 X/Z 包围盒中心偏移 | 支持 | 支持 |
| `webgl_budget` | 三角面数、图元/绘制调用数、场景节点数、内置 PNG/JPEG 纹理最大边长与总字节数 | 支持 | `not_applicable` |

## 预设预算

| 预设 | 最大三角面数 | 最大图元数 | 最大节点数 | 最大纹理边长 | 内置图片总字节 | XZ 中心公差 |
| --- | --- | --- | --- | --- | --- | --- |
| `webgl-mobile`（默认） | 50,000 | 16 | 64 | 2048 px | 4 MiB | ±5.0 mm |
| `ar-quicklook` | 100,000 | 32 | 128 | 2048 px | 8 MiB | ±2.0 mm |
| `3d-print` | 500,000 | 64 | 128 | 4096 px | 16 MiB | ±5.0 mm |

## 退出码与报告输出

| 退出码 | JSON `status` | 含义 |
| --- | --- | --- |
| `0` | `pass` | 输入有效，且所有适用维度均通过 |
| `1` | `fail` | 输入有效，但至少一个维度未通过 |
| `2` | `invalid` | 参数错误、文件损坏/不支持、`--expect` 无效或 `--out` 目录已存在（`E_OUTPUT_EXISTS`） |

- `--out <new_dir>`：严格拒绝覆盖任何已存在的文件或目录（包括空目录，返回退出码 `2` 与 `E_OUTPUT_EXISTS`）。当目标目录不存在且输入有效（`0` 或 `1`）时，写入确定性 `report.json`、无脚本静态 `report.html` 与三视图 `report-xray.svg`。
- `--format agent-json`：无需调用任何大模型，确定性生成可直接供 Blender-MCP / Three.js Agent 执行的 `repair_hints`（如 `SCALE_MISMATCH_1000X`、`BOUNDARY_EDGES_OPEN`、`NON_MANIFOLD_EDGES`、`PIVOT_FLOATING`、`TEXTURE_DIM_EXCEEDED`）。

## 可选 MCP 服务与 Agent Skill

核心 CLI 无需安装额外依赖。如需暴露只读 `mesh_lint_check(model_path, preset="webgl-mobile")` stdio MCP 工具（`read_only_hint=True`、`open_world_hint=False`）：

```sh
python -m pip install -r requirements-mcp.txt
python server.py
```

Agent 集成指引见 [SKILL.md](SKILL.md)，完整 JSON/边界契约见 [docs/design/contract.md](docs/design/contract.md)（英文）。

## 运行测试

参见[实际 CAD 导出验收示例](examples/ribbed-bracket/README.md)：包含固定版本的
OpenCascade GLB/STL 输入、按坐标轴区分的尺寸合同、预期偏心发现，以及世界变换和 SVG 数值检查。

```sh
python -B -m unittest discover -s tests -t . -v
```

## 适用范围与限制

- 拓扑检查在 `0.0001 mm` 坐标合并后统计三角形边关联（`1`、`2`、`>2`）；通过 `topology` 仅表示边闭合候选，不能证明顶点链流形性、无自交或可制造性。
- 静态 `.glb` 解析不支持 Draco / meshopt / quantization 压缩扩展、动画、蒙皮与变形目标（遇到时返回退出码 `2`）。
- GLB 限制为 64 MiB、展开后 3,000,000 个顶点及 1,000,000 个三角形。外部图片或无法读取尺寸的图片返回无效输入，不按零尺寸通过；PNG/JPEG 仅检查文件头。坐标合并按网格舍入，并非距离容差；重复面仅作诊断。详见[检查契约](docs/design/contract.md)。

## 许可证

[MIT License](LICENSE) © 2026 LeeJUNhao791
