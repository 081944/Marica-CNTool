# 光盘解包

此目录放一次性解包脚本及其生成清单，风格对齐 `Wachenroeder-CNTool/analysis/`。

| 文件 | 用途 |
| --- | --- |
| `extract-iso.py` | 读取 CUE，解析 Track 01（MODE1/2352）的 ISO9660 目录树，导出全部文件到 `unpacked/japan/` |
| `scan-images.py` | 全盘 LHA/LZ5 资源分类：像素跨度判定、调色板配对、质量门限 → `image-scan.csv`、`palette-blocks.csv` |
| `scan-by-palette.py` | 用「调色板在 `entry-512`」的容器规律补回 `.DA`/`.DT` 整屏图 → `image-layout-auto.csv`（可被 `export-images.py --layout` 直接消费） |
| `image-headroom.py` | 逐图重压余量，回写前判断这张图还能改多少 → `image-headroom.csv` |
| `index-lha.py` | 全盘 LHA 条目清单 → `lha-entries.csv` |
| `file-manifest.csv` | 生成物：ISO 路径、本地路径、LBA、大小、扇区数、MD5、跨轨标记 |

公共读取逻辑在 `tools/saturn_iso.py`（`SaturnDisc`：CUE 解析、扇区读取、PVD/IP.BIN 元数据、目录遍历、导出与清单）。字库与文本提取脚本在 `tools/`，不在本目录重复实现。

生成物与解包数据不入库，见 `.gitignore` 白名单。首次使用见 [项目说明](../README.md) 与 [提取流程](../docs/extraction-workflow.md)。
