# 汉化工作目录（2026-11-09 整理）

## 实际编辑入口

| 内容 | 编辑位置 | 当前数量 |
| --- | --- | --- |
| 游戏文本 | `work/translation/events/*.txt` 最后一个 `\|` 后的中文 | 27 份资源，5,316 条有效记录；4,161 条已有中文、1,155 条待译 |
| 语音字幕 | `work/translation/voice/*.txt` 的 `chinese` 列 | 1,072 份，5,717 段有效台词；190 段停用记录不进入工作台 |
| 专用名词 | `work/translation/专用名词表.txt` | 466 个独立词条，372 个已定名、94 个待定 |
| 图片原图 | `work/imageori/` | 15 张普通图 + 79 个补充字图窗口 |
| 中文改图 | `work/imageedit/` | 与原图相同的相对路径；现有人工改图完整保留 |

文本的四个历史噪声占位编号仅保留在机器索引中以防编号漂移，已从人工译文中移除。
`work/text/catalog/text-catalog.csv` 和 `japan/*.json` 是回写需要的索引，不能手改。
`excluded-noise.csv` 是校验用排除依据，不是翻译任务。
重复原文 TXT、宽泛 SJIS 扫描结果及全量图片试探产物已清除。

## 与韩文化项目对照的图片范围

核对本地保存的 `hospi0/marica-kr-patch` 提交
`7e2a849eeaca3c380553f50dd91b10d12afc7783`，读取其脚本，不执行其构建。
对方主要通过脚本绘制字图、写回原资源，并非提供一套完整 PNG 原图目录。

| 上游脚本（位于 `work/audio/reference/hospi0-marica-kr/tools/`） | 实际修改范围 | 本地窗口 |
| --- | --- | ---: |
| `title_logo.py` | TITLE.BIN / TITL_WK.DT 完整标题副标题区域 | 1 |
| `backup_msg.py` | TITL_WK1.DT 的备份 RAM 提示字图平面 | 1 |
| `battle_ui.py` | CMD_DATA.DAT 菜单 5、主角名 3、能力分类 7、道具分类 4 | 19 |
| `battle_names.py` | SEN/B*/B*_01.DAT 前 576 字节的敌名图条 | 52 |
| `opening.py` | 开头姓名牌 4、演职员表 5、第二标题 1 | 10 |
| **上游范围合计** | 已全部保留；其中 79 个为补充窗口，4 个为普通图 | **83** |

另保留本项目确认的 10 张文字图：报纸 1、E49/E50 结尾制作表 2、
S55_01T～S55_07T 结尾演职员表 7；再保留已有人工编辑的 S50_01T 原图，合计 94 个窗口。
旧 `TITL_WK-logo.png` 裁切不完整且与补充标题窗口重叠，已删；应编辑
`supplemental/TITLE.BIN/TITL_WK.DT-title-logo-complete-indexed.png`。

普通图选择及提取参数冻结在 `analysis/localization-images.csv`。
补充字图定义在 `tools/supplemental-images.py`；对应清单都在 `work/imageori/manifests/`。
普通图有 RGB 预览、P 模式索引图和调色板 CSV；补充字图只保留 P 模式索引 PNG，
其 P 模式调色板仅供索引编辑，不能作为游戏真彩依据。`TITL_WK.DT`
的普通预览 PNG 则使用 `TITLE.BIN@0x38200` 的真实 BGR555 色表，
该 512 B 与标题菜单现场 VDP2 CRAM 的 256 色 bank 逐字节一致；索引 0
在 VDP1 中透明，单独预览图也保持透明。
另从 `TITLE.BIN:TITL_WK.DT` 的完整 320×256 标题图层第 192–255 行提取
`title-publisher` 窗口，包含 Victor 标志及英文标语；它是原图素材，尚无中文改图。
底部 `©1997 Victor Interactive Software Inc.` 是 `TITL_WK.DT` 偏移
`0x2F800` 的独立 320×32 纹理。标题菜单另有 `Press Start Button` 及
New Game / Continue / Option 的 8 个
VDP1 纹理窗口（`TITL_WK.DT` 偏移 `0x32000`–`0x35FBF`），由模拟器快照与
原盘解压数据逐字节对应；当前抓图没有显示 Continue，其纹理位于菜单中间的连续区。
因此补充图清单现为 89 个窗口，历史韩文化覆盖统计的 79 个不变。

## 保留、清理和重建

保留全部有效译文、句群分组、语音参考源、修正表、可供核听的 WAV、字库及码表、
人工改图、原盘、解包文件、提取脚本和必要的参数/映射/校验元数据。
本次清理不更动已有镜像与运行时调试资料。

删除 `work/imageall/`、`work/decoded/`、`work/images/` 的可重建导出/解压缓存，
`work/imageori/` 内未入选的图片及旧预览、重复原文导出、原始 SJIS 扫描表和 temp 根目录的图片试验稿。
翻译根目录的旧噪声归档、旧校验报告及分行报告也已删除；排除噪声的依据留在机器索引与说明中。
后续已核对重复 `units/` 的 2,581 条句群正文和译文字典均无独有译文，删除重复文件；
2,577 个有效句群只保留 `analysis/translation-sentence-groups.csv` 分组元数据，
中文从 `events/` 实时汇总。上下文例外移至 `analysis/translation-context-exceptions.csv`。
名词表去掉两个噪声词条、合并60个重复登记，以后续人工定名为准。
语音工作台删除190条停用记录，其中142份整份停用文件删除；完整来源仍在 `audio/subtitle-source/`。
提取及分析脚本全部保留。以后默认文本提取不写重复原文和宽泛扫描表；普通图片只导出入选集合。

在项目根目录、PowerShell 7 执行：

```powershell
$ErrorActionPreference = 'Stop'
python tools/extract-text.py --preserve-ids
python tools/build-translation-catalog.py
python tools/export-images.py
python tools/supplemental-images.py export
python tools/make-previews.py
python tools/check-localization-images.py
python tools/assemble-translations.py --check
python tools/assemble-voice-subtitles.py
# 补译完成后，生成共享字库与每个 AIF 的 MSUB 数据层
python tools/build-voice-subtitle-assets.py --require-complete
```

语音汇总只生成字幕数据，不生成发布镜像。
`build-voice-subtitle-assets.py` 也只生成 `work/build/voice-subtitle-assets/`，
不会修改 `work/translation/voice/` 或光盘文件；它是后续 DRAM 字幕运行时的输入。
按需全量研究导出：`export-images.py --all-images`，旧的 `export-all-images.py` 亦保留。
按需恢复原文研究副本：`extract-text.py --preserve-ids --research-output`、
`build-translation-catalog.py --source-listings`。

重复清理先预览，再应用：

```powershell
$ErrorActionPreference = 'Stop'
pwsh -File tools/clean-localization-workspace.ps1
pwsh -File tools/clean-localization-workspace.ps1 --apply
```

清理器先检查保留图及所有人工改图的映射，只在本项目内删除明确的生成文件，
并验证译文、人工改图、字库及脚本的 SHA-256 未变化。新增人工图片时先补入保留清单。
全量研究集合和汉化集合均可由脚本重建，旧文档中的 312 张/5,370 条统计属于全量研究范围。
