# 第一步：解包、字库与文本提取流程

目标：把日版原盘变成**可审阅、可翻译、可回插定位**的资产，全程不改动 `rom/` 下任何文件。

## 执行顺序

在项目根目录依次执行：

```powershell
python analysis/extract-iso.py     # 1a 解包
python tools/extract-font.py       # 1b 字库（自动回填码表）
python tools/build-font-map.py     # 1b' 单独重填码表（可选，幂等）
python tools/extract-text.py       # 1c 文本
python tools/check-assets.py       # 1d 校验（同时覆盖第二阶段）
```

工具只依赖 Python 3.10+ 与 Pillow（`pip install -r requirements.txt`）。`--cue` / `--output` 等参数可覆盖默认路径，`python <脚本> --help` 查看全部。

> 1d 现在也会校验第二、三阶段（图形探测、PAC、像素编解码、文件头取证），因此需要先跑 `python analysis/probe-images.py`、`python tools/export-vdp.py` 和 `python analysis/probe-headers.py`，生成 `analysis/image-candidates.csv`、`work/extracted/image-probe.json`、`work/imageori/sprites-template.csv`、`analysis/header-signatures.csv`、`analysis/container-blocks.csv`、`work/extracted/header-probe.json`；缺任意一个，1d 会列出缺失项并退出 1。完整顺序见 [README](../README.md)。

## 各步产物

| 步骤 | 脚本 | 产物 |
| --- | --- | --- |
| 1a | `analysis/extract-iso.py` | `unpacked/japan/`（2,507 文件，保留 ISO 目录层级）、`analysis/file-manifest.csv`、`work/extracted/track-info.json` |
| 1b | `tools/extract-font.py` | `work/fonts/original/`：`font-16x14.bin`、`font-map.csv`、`font-code-template.csv`、`font-sheet-000..005.png`、`font-verify.png`、`font-meta.json`；另存 `work/extracted/sen-data-post-font.bin`。**两张字表 CSV 已由盘上码表自动填满，不再是空白模板** |
| 1b' | `tools/build-font-map.py` | 幂等重填两张字表与 `font-meta.json` 的 `code_mapping` / `code_table`；只在需要单独刷新映射时运行 |
| 1c | `tools/extract-text.py` | `work/text/japan/**/*.txt`（逐源原文）、`work/text/catalog/text-catalog.csv`、`excluded-noise.csv`（越界噪声归档）、`raw-sjis-strings.csv`、`work/text/japan/SEN/SEN_DATA.ui-index.csv`、`work/extracted/text-report.json` |
| 1d | `tools/check-assets.py` | 控制台结论；抽样读回原盘校验 MD5、字库逐字节、**1,377 项码表与两张字表逐项比对**、文本往返、**`SEN_DATA.DAT` 文本区边界与噪声归档行数**，并复核第二阶段的图形判据 / PAC / 像素编解码自测 |

重跑是幂等的：同名文件覆盖，接触表 PNG 会先清空旧页再生成。

## 关键中间格式

### `analysis/file-manifest.csv`

`path, output, lba, size, sectors, md5, note`。`path` 是带 `;1` 版本号的 ISO 路径，`output` 是本地相对路径。回插工具用 `lba` 定位原盘扇区；`note=cross_track_unavailable` 表示跨轨占位（`/WAING;1`）。

### `work/text/catalog/text-catalog.csv`

稳定的翻译总目录，UTF-8 BOM，列：

| 列 | 含义 |
| --- | --- |
| `id` | 六位流水号 |
| `source` | 相对 `unpacked/japan` 的源文件 |
| `kind` | `dialogue` / `choice` / `ui_label` / `literal`，格式差异见 [ROM 结构](rom-structure.md) |
| `offset` | 命令头或记录起点 |
| `data_offset` | **文本字节实际起点**（回插写这里） |
| `length` | 文本字节数 |
| `command` | 原命令/前导控制码 hex；`dialogue`、`choice`、`ui_label` 的长度字段在这里 |
| `original` | Shift-JIS 解码后的 UTF-8 原文，控制字节写作 `<XX>` |
| `translation` / `status` | 待填译文与状态 |
| `text_quality` | `structured`（有长度字段）/ `readable` / `review` / `suspect`。只标注 `literal` 的可疑行，**文本区内不删行、不代替人工筛选** |

回插原则：`dialogue`、`choice` 与 `ui_label` 可同步改 `command` 里的长度字段；`literal` **没有长度字段，必须严格等长覆盖**。

### `work/text/catalog/excluded-noise.csv`

`SEN_DATA.DAT` 中 `0x9947` 之后越界扫到的 74 条假文本（压缩图形字节偶然解成 CP932），列 `source, offset, length, original, text_quality, reason`。**不是译文，不要导入翻译流程**，仅用于追溯与复核边界。文本区结束依据：最后一条真文本止于 `0x9944`（`00 1b 01` 定界）、`0x9947`–`0xA006` 为 1,728 字节零填充、其后是 32 位大端偏移表。边界常量 `SEN_LITERAL_HI` 定义在 `tools/text_codec.py`，由 `check-assets.py` 每次从原盘复验。

### `work/text/japan/**/*.txt`

按源文件拆分的纯文本脚本，每行 `[序号] off=... data=... len=... kind=... | 原文`。用于人工通读与剧情校对，不作为回插输入。

### `work/fonts/original/font-map.csv` 与 `font-code-template.csv`

每个字位一行：`index, offset, quality, ink_bytes, glyph_sha1, char, note`。**`char` 已全部填好**，`note` 记录该字位的盘上 SJIS 码（如 `sjis=0x8C79`）。`font-code-template.csv` 是 `index, char, sjis, note` 的完整码表，`note` 给出字符类别（`kanji` / `hiragana` / `katakana` / `digit` / `latin` / `punct-symbol`），便于评估哪些码位可复用。

两表由 `tools/build-font-map.py` 从原盘生成，**不是人工标注、也不是像素匹配**：`unpacked/japan/SEN.BIN` `0x630E8` 起是 1,377 项严格递增的大端 16 位 SJIS 码（`0x8140`–`0xE8F2`），第 N 项就是字库 slot N 的码位。唯一定义在 `tools/font_codec.py:read_code_table()`，`extract-font.py` 与 `check-assets.py` 都调用它，所以重跑提取不会把映射冲掉。

> `font-code-template.csv` 名字里的 `template` 是历史遗留：现在它**是完整码表，不是空白工作表**，不要清空它或改名后另建一份。

特例：idx 1372 = `0xB8D8` 解出两个半角假名 `ｸﾘ`，该字模本身就是一个 16×14 的连字，写两字符是正确的。

> **更正**：早期版本把这两张表留空，并称「索引→字符映射尚未确定，需反汇编或人工标注」。该结论已作废，见 [ROM 结构](rom-structure.md) 第 4 节。

### `tools/font_codec.py`（字模编解码、对齐与码表的唯一实现）

`decode_rows(28B) -> 14 个行位掩码` 与 `encode_rows(行位掩码) -> 28B` 互为逆运算，另有 `to_image` / `from_image` / `infer_step` / `check_alignment` / `verify_bank`；`read_code_table` / `code_to_char` / `glyph_class` 负责从盘上读出 SJIS→glyph index 码表及其字符类别。字节布局：`row r = (b[2r] << 8) | b[2r+1]`，最高位是最左像素，行 0 在顶部，**每字 14 行 = 28 字节，行 0/13 为留白**。**任何字库重绘、回插或码表读取必须走这个模块**，不要另写一套位序、步长或码表偏移。

提取脚本在写盘前做三道硬检查，任一失败即中止：

1. `infer_step(源盘, 0xE000)` 重新推导步长 —— 28 B 的"首尾行全零"命中率是 1.000，其它候选步长约 0.19；这一项能挡住曾经出现过的 32 B 误判。
2. 全部 1,377 个字位跑 `decode -> encode` 往返断言。
3. `verify_bank()` 的 `alignment_ok`：要求首尾留白命中率 ≥0.99（`edge_blank_ratio`）且往返无失败。

`mid_seam_ratio` 已废弃：它曾把错误的 32 B 步长误判为"对齐正确"，不再是有效证据。

接触表由 `render_sheet()` 生成：索引标签占格子顶部独立带，字形区严格在下方，格与格之间留白，任何绘制都不跨格边界。`font-verify.png` 是独立放大字的对齐核对图。

### `work/text/catalog/raw-sjis-strings.csv`

全盘严格过滤后的 SJIS 明文段（20,101 条），带 `jp_score` 与 `in_record` 标记，**仅供审计查漏**。压缩图形仍可能被误判为文字，翻译不要用它。

## 校验逻辑

`check-assets.py` 覆盖两个阶段，所有数字都从原盘 / CSV 重新推导，不直接信任报告 JSON。

**第一步（解包 / 字库 / 文本）**

1. 清单里的文件是否都存在于 `unpacked/japan/`。
2. 从原盘按 LBA 抽样重读 62 个文件，比对大小与 MD5。
3. `font-16x14.bin` 大小、`font-map.csv` 行数、接触表张数是否与 `font-meta.json` 一致；`font-verify.png` 是否存在；是否残留旧的 `font-16x16.bin`。
4. 字库**逐字节**与原盘 `SEN_DATA.DAT` 的 `0xE000` 切片比对；独立调用 `infer_step()` 从原盘重新确认步长为 28；全部字位跑 `font_codec.verify_bank()` 往返与首尾留白自检（32 B 的错误步长会在这里失败）。
5. 独立调用 `read_code_table()` 从 `SEN.BIN` `0x630E8` 重读 1,377 项码表，逐项比对 `font-map.csv` 的 `char`/`note` 与 `font-code-template.csv` 的 `char`/`sjis`，并确认 `font-meta.json` 的 `code_mapping` 为 `RESOLVED`。
6. `dialogue` 与 `choice` 各取首条，分别用 `parse_records` / `parse_choices` 复现；`ui_label` / `literal` / `choice` 各抽 25 条，从 `data_offset` 读 `length` 字节并按 CP932 解码，与 `original` 比对。

**第二步（图形探测 / 像素编解码）**

6. `image-candidates.csv` 行数、`image-probe.json` 的 `files_scanned`、解包清单三者一致；从 CSV 独立重算 1,099 个图形候选的体部熵与 BE16 bit15 比例，与报告范围比对（容差 0.01）；要求 `selfcontained_bitmaps_confirmed == 0`。
7. 遍历 `unpacked/japan/**/*.PAC`，逐个重新拆分→重建，34 个文件都必须逐字节还原，且与 CSV 的 `pac_byte_exact` 计数吻合。
8. 跑 `image_codec.self_test()`（8bpp / 4bpp 往返 + 三个必须失败的负例）和 `export-vdp.synthetic_self_test()`（PNG→raw 逐字节往返），并确认 `sprites-template.csv` 列名与导出器一致。自测产物只写 `temp/`，不会污染 `work/` 里的真实导出结果。

**第三阶段（文件头取证 / 公开格式排查）**

9. `header-signatures.csv` 2,507 行、`header-probe.json` 的 `files_scanned`、解包清单三者一致；严格 magic 只允许 `FORM`（1,214 个 AIFF）。
10. 944 个 B 容器全部可无损拆分，`container-blocks.csv` 4,188 行；抽样 25 个块从原盘重新读取并比对 SHA256。
11. `saturn_cmp.self_test()`（CMP 3 种单元往返 + 负例、DEHUFF Kraft 校验）与 `container_codec.self_test()`（往返 + 2 个负例）全过；报告里官方 CMP / DEHUFF 命中数必须为 0。判据与联网来源见 [文件头取证](file-signatures.md)。

全部通过才输出 `OK: step-1 extraction, step-2 image tooling and step-3 header forensics are consistent with the original disc.`，否则列出失败项并返回 1。第三阶段的判据与联网调研见 [文件头取证](file-signatures.md)。

## 常见问题

| 现象 | 处理 |
| --- | --- |
| `missing unpacked/japan - run analysis/extract-iso.py first` | 先跑 1a；确认 `rom/*.cue` 存在且 FILE 名与 BIN 对应 |
| 字体工具报 `font range ... exceeds file size` | `--count` 或 `--offset` 超出 `SEN_DATA.DAT`；默认 0xE000 + 1377×28 已校验 |
| 字体工具报 `stride self-check FAILED` | 源盘文件不对或 `0xE000` 起点被改过；用 `analysis/extract-iso.py` 重新解包，不要手动调参绕过 |
| 文本工具扫描文件数不是 1,210 | 解包不完整，重跑 1a |
| 想重新探测字库尾部 | `python tools/extract-font.py --full-bank`，会导出 4,681 字位 / 183 张接触表到同一目录（**会覆盖默认产物，探完记得重跑默认**） |
| 校验报 `round-trip mismatch` | 确认没有在文本工具写 CSV 的同时运行校验；两条命令必须串行 |
| 接触表看起来「一个框里上半是某个字、下半是另一个字」 | **这是字模步长取错的真实症状，不是排版错觉**。正确值是 28 B / 16×14；若按 32 B 切，每字累积 2 行偏移，整张表都会错位。现版由 `infer_step` 与 `alignment_ok` 强制校验；把像素打成 ASCII 逐字读是最可靠的复核手段，不要只凭缩略图下结论 |

## 边界

第一步**不做**译文导入、镜像重建、语音替换或字幕注入。**字码映射已在第一步确定**（盘上自带 1,377 项 SJIS 码表，不是遗留阻塞项）；剩下的是事件控制码语义、译文字位预算与回插工具，见 [ROM 结构](rom-structure.md) 第 8 节。
