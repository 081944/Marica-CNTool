# 图片导出与回写规范

2026-11-09 整理后，日常工作集为 15 张普通图片 + 79 个补充字图窗口，
默认 `export-images.py` 使用 `analysis/localization-images.csv`；全量扫描导出需加 `--all-images`。
完整窗口、韩文项目对照和编辑入口见 [汉化工作目录](localization-workspace.md)。
下文 312 张范围为历史全量研究集合；像素和回写规范仍适用。

本规范定义「从盘上文件解出图片 → 人工改成中文 → 反写回模块」的固定格式与验收标准。
组织结构参照 `D:\CN\Wachenroeder-CNTool`：**只读原图区 / 人工编辑区 / 清单 / 校验器** 四件套，
不做额外的目录约定，也不把中间状态塞进原图区。

适用范围：`unpacked/japan` 下 LHA 容器里的 `-lz5-` 资源，解压后是行优先的 8bpp/4bpp 索引图。
当前覆盖 **312 张**（明细见 `work/imageori/manifests/image-manifest.csv`）：立绘 142、
场景 120、结局 37、背景 11、标题 2。

---

## 1. 目录规范

| 路径 | 角色 | 是否可手改 |
| --- | --- | --- |
| `unpacked/japan/` | 原始盘面文件，只读输入 | 否 |
| `work/decoded/` | 每条 LHA 条目的解压缓存 | 否（可删，会自动重建） |
| `work/imageori/<类别>/<源文件相对路径>/<条目名>.*` | 导出的原图（只读参照） | 否 |
| `work/imageori/manifests/image-manifest.csv` | 图片清单（唯一映射来源） | 否（由工具生成） |
| `work/imageori/previews/` | 分类缩略拼图，仅供目检 | 否 |
| `work/imageedit/<与 imageori 相同的相对路径>` | 人工修改后的 PNG | **是** |
| `work/build/japan/<源文件相对路径>` | 回写后的模块 | 否（由工具生成） |

要点：**编辑区不是「另一套文件名」，而是镜像 imageori 的相对路径**。把
`work/imageori/scene/SEN/B01/B01_01.DAT/B01_01.png` 复制成
`work/imageedit/scene/SEN/B01/B01_01.DAT/B01_01.png` 再改，工具就认这一张；
路径对不上会被 `validate-image-edits.py` 直接判为 `mapping` 错误。

类别（`<类别>`）按源文件位置固定分配，便于按用途筛选：

| 类别 | 来源 |
| --- | --- |
| `title` | `TITLE.BIN` 等标题模块 |
| `cinema` | `LAST/**`（片头/结局） |
| `face` | `FLD/FACE/**`（人物立绘、演职员表） |
| `background` | `SEN/HAI/**`、`BBG*` 背景 |
| `scene` | 其余 `SEN/**`、`FLD/**` |

---

## 2. 命名规则

```
<条目名主干>.png            预览图（RGB）
<条目名主干>-indexed.png    回写源（P 模式，索引像素）
<条目名主干>.palette.csv    256 色调色板
```

- 条目名就是 LHA header 里的文件名（如 `B01_01.CSB`），主干保留原大小写，不改写、不翻译。
- 目录用「源文件名+扩展名」（如 `B01_01.DAT/`），避免 `B0102` 这类主干在不同目录重名。
- 同名条目在不同容器里互不覆盖，靠目录区分。

---

## 3. PNG 规范

### 3.1 预览图 `<条目名>.png`
- 模式 `RGB`，尺寸**必须**等于清单 `Width × Height`。
- 只用于看和改，**不参与回写**，改了也不生效。

### 3.2 回写源 `<条目名>-indexed.png`
- 模式 `P`（256 色索引），调色板 = 清单指向的 512 B BGR555 块，逐字节还原。
- 尺寸必须等于 `Width × Height`；不做缩放、不做自动裁边。
- 该文件的像素字节应等于盘上解压后的像素窗口，`check-assets.py` 会逐字节校验。

### 3.3 调色板 `<条目名>.palette.csv`
列：`index,bgr555,r,g,b,used`

- `bgr555`：盘上原始大端 16 位字，回写与比对以它为准。
- `used`：该索引是否被这张图实际用到（1/0）。**画中文时优先从这个集合里取色**，
  否则颜色会被吸附到最近的调色板颜色，导致偏色。

### 3.4 编辑时的硬性要求

| 项 | 要求 |
| --- | --- |
| 尺寸 | 与原图完全一致，不得缩放 |
| 颜色 | 允许任意颜色；回写时先精确匹配、再就近吸附，吸附距离超过 45 会被校验器拦下 |
| 透明 | `RGBA` 的 `alpha=0` 视作索引 0；不要用半透明来做柔边 |
| 文字 | 中文字体建议 12–16 px 且不开抗锯齿，抗锯齿边缘会被吸附成邻近色 |
| 格式 | `P` / `L` / `RGB` / `RGBA` 均可保存，工具统一按颜色反查索引 |

---

## 4. 清单字段：`image-manifest.csv`

一行 = 一张图，是回写的唯一依据。字段与含义：

| 字段 | 含义 |
| --- | --- |
| `Category` | 类别，见 §1 |
| `File` | 源文件相对路径（相对 `unpacked/japan`），如 `SEN/B01/B01_01.DAT` |
| `Entry` | LHA 条目名，如 `B01_01.CSB` |
| `EntryOffset` | 条目在文件内的偏移（十六进制），用于同名条目去重 |
| `Method` | 压缩方法，当前全为 `-lz5-` |
| `CompressedSize` / `UncompressedSize` | 原压缩长度 / 解压长度（回写槽位上限） |
| `Width` / `Height` / `BitsPerPixel` | 画面尺寸与色深 |
| `PixelOffset` | 像素窗口在解压数据内的偏移；整份即像素时为 `0x0` |
| `PixelBytes` | 像素窗口字节数 |
| `PaletteFile` / `PaletteOffset` | 调色板所在的文件与偏移（512 B 块） |
| `PaletteConfidence` | `layout`（人工指定）/ `single`（唯一候选）/ `scored`（多候选择优）/ `override` / `missing` |
| `PaletteScore` | 调色板连贯性得分，越低越可信（见 §6） |
| `IndexedSha256` | 像素窗口摘要，用于校验 |
| `DecodedSha256` | 整份解压数据摘要 |
| `Png` / `IndexedPng` / `PaletteCsv` | 三个产物路径 |

---

## 5. 扫描表字段

`analysis/image-scan.csv`（5370 行，一行一条 LHA 条目）：

| 字段 | 含义 |
| --- | --- |
| `kind` | `image-8bpp` / `image-4bpp` / `table` / `data` / `fill` |
| `width` / `height` / `bpp` | 判定的画面参数 |
| `row_delta` / `stride_confirmed` | 行跨度判据（相邻行平均字节差）及其是否显著优于其他候选 |
| `distinct` / `max_index` / `zero_ratio` | 字节分布特征 |
| `palette_offset` / `palette_score` / `palette_distance` | 选中的调色板位置、连贯性得分、与条目的距离 |
| `palette_confidence` | 见 §4 |
| `quality` | `ok`（得分 ≤ 60）/ `suspect`（> 60，多为非像素数据被误读）/ `no-palette` |
| `note` | 判定说明 |

`analysis/palette-blocks.csv`：全盘检出的 512 B 调色板块（位置、颜色数、非黑数、平滑度），
用于人工给 `palette-overrides.csv` 指定调色板时查找偏移。

### 5.1 多窗口容器：`analysis/image-layout.csv`

一个 LHA 条目里塞好几张图时（`TITLE.BIN:TITL_WK.DT` 就是四张），扫描给不出窗口边界，
必须人工写一行。表头：

```csv
file,entry_name,entry_offset,width,height,pixel_offset,palette_file,palette_offset,label,note
```

- `label` 决定输出文件名（`<label>.png`、`<label>-indexed.png`、`<label>.palette.csv`）；
  留空则用条目名主干。同一个条目要导多个窗口时**必须**给不同 `label`，否则互相覆盖。
- 清单里靠 `(File, Entry, PixelOffset)` 区分不同窗口；回写也按这个组合取像素窗口。
- 用 `python tools/export-images.py --layout analysis/image-layout.csv --only-layout`
  只导这些行并合并进现有清单（不重写、不动扫描行）。

**高度要对，不然会以为数据坏了**：`TITL_WK.DT` 的四张图同宽不同高——
`0x00000` 320×240 人物草稿、`0x12C00` 320×240 城市、`0x25800` 320×224 版权页、
`0x37000` 320×256 标题 logo。按 240 行去切，logo 顶部会被切掉，看起来「数据缺了一块」，
其实只是记录高度不同。

### 5.2 自动布局表：`analysis/image-layout-auto.csv`

表头与 §5.1 完全相同，由 `analysis/scan-by-palette.py` 生成，一行一个「条目首窗口」：

```csv
file,entry_name,entry_offset,width,height,pixel_offset,palette_file,palette_offset,label,note
FLD/FACE/FACE044.DAT,S16_01T.DA,0x220,320,240,0x0,FLD/FACE/FACE044.DAT,0x20,S16_01T,"palette at entry-512, coherence 17.44, ..."
```

- 只收 `.DA` / `.DT`（理由见 §6.3），`pixel_offset` 恒为 `0x0`，`label` 用条目名主干。
- 与人工表冲突时**人工表优先**：扫描时用 `--exclude analysis/image-layout.csv` 跳过同一
  `(File, Entry)`；导出时 `export-images.py` 也会让 layout 行覆盖同条目的扫描行。
- `--layout` 可以给多次，自动表与人工表一起传即可：

```bash
python tools/export-images.py \
  --layout analysis/image-layout-auto.csv \
  --layout analysis/image-layout.csv
```

**验收约定**：任何一轮导出后，`work/imageori/previews/` 的每一页都要目检。
2026-11-09 就是因为跳过了这一步，整页横条纹噪声被当成「新发现」写进了清单。

---

## 6. 调色板解析规则

取调色板有两条路，**优先用第一条**：它不靠统计，靠容器自己的布局。

### 6.1 首选：`entry.offset - 512`

实测容器格式为：

```
[32 B 描述头][512 B 调色板][LHA 条目][LHA 条目]…
```

即**每个条目自己的 512 色调色板就在它正前方 512 字节处**，长度由描述头第 1 个 u32 BE
给出（`0x00000200` = 512），因此 `0x20 + 512 = 0x220` 正好是首条目偏移。
全盘 1,215 个容器里有 **1,196 个**符合这一规律。

```bash
python analysis/scan-by-palette.py --all --exclude analysis/image-layout.csv
# -> analysis/image-layout-auto.csv
python tools/export-images.py --layout analysis/image-layout-auto.csv
```

这条路径不需要 `looks_like_palette` 的形状检验。**原因**：该检验要求块内相邻项色差 ≤ 24，
只对「按色相排序」的调色板成立；本作 `FLD/FACE/FACE044.DAT` 的调色板是**按使用频率排序**的
（254 色，形状检验直接拒绝），可它的位置是唯一可能的那个。第一轮扫描因此漏掉整类立绘。

### 6.2 备选：连贯性择优（仅用于 `.CB` / `.CS` / `.CSB`）

图块类条目的调色板不一定在 `entry-512`。`SEN/HAI/BBG043.DAT:BBG043.CSB` 若套用 6.1，
渲染出的是彩色雪花；第一轮扫描用连贯性择优得到的块则是 1.97 分的正常画面。
所以 `.CB/.CS/.CSB` 保持原规则：

1. `analysis/palette-overrides.csv` 人工指定 → `PaletteConfidence=override`。
2. 容器内所有 512 B 候选块（排除落在压缩载荷内的），取**整图邻像素色差最小**的一块。
   实测参照：`BBG043.CS` 正确块 1.97，相邻错块 18.86。
3. 只有一个候选 → `single`；多个 → `scored`；一个都没有 → `missing`（不导出）。

`palette_score` 只作质量门限（≤ 60 视为可渲染），**不代表颜色“正确性”**；
颜色最终靠预览目检 + 与运行时显存对照（见 `docs/image-location.md`）。

### 6.3 哪些条目允许按 320×240 切

| 扩展名 | 含义 | 允许整屏切分 |
| --- | --- | --- |
| `.DA` | 人物立绘 / 表情 | **是**，`entry-512` 取色板 |
| `.DT` | 背景、标题、结局 | **是**，但多窗口需人工（见 §5.1） |
| `.CB` / `.CS` / `.CSB` | 图块池、拼图集 | **否**，除非解压长度正好等于一个视口 |

`FLD/M05/MAP010.DAT:FM070A.CB` 解压后 **341,504 字节**，是图块池。把它前 76,800 字节按
320 宽读，无论配哪块调色板都是横条纹——因为字节不是按「一行 320 像素」排的。
早期版本没有这道门控，导致 scene 分类里出现整页横条纹噪声。

### 6.4 通道顺序（踩过的坑）

土星 CRAM 字是 `0BBBBBGGGGGRRRRR`，**红色在低 5 位**。早期 `word_to_rgb()` 把高低位读反，
红蓝互换：金色标题字变蓝紫、晴天城市变灰、人物脸色发蓝。发现方式是拿实机截图逐处比对。
判据：正确解码后 `マリカ` 应是金属银 + 红描边、城市应是蓝天。


---

## 7. 编辑流程

```bash
# 1) 全盘扫描（约 3 分钟，结果落 analysis/image-scan.csv）
python analysis/scan-images.py

# 2) 导出全部合格图片到 work/imageori 并生成清单
python tools/export-images.py

# 3) 把要改的图复制到编辑区（保持相对路径）
python tools/import-images.py --stage scene/SEN/B01/B01_01.DAT/B01_01.png

# 4) 改图，然后校验 + 回写
python tools/validate-image-edits.py --json analysis/image-edit-validation.json
python tools/import-images.py
```

改图时只动 `work/imageedit/` 下的文件；`work/imageori/` 与 `unpacked/japan/` 都当只读。

---

## 8. 回写规则

1. 只重压被改的那条 LHA 条目，**保持模块文件长度不变**：新流不足原槽位时尾部补 `0x00`，
   条目头里的 `compressed_size` 不动，因此后续所有偏移都不移动。
2. 新压缩流**不得超过**原 `CompressedSize`，超了直接报错并跳过这张图（不静默截断）。
3. 回写后自动做四项校验：
   - 模块长度不变；
   - 条目头之前、载荷之后的字节逐字节不变；
   - 重新解压后，像素窗口与编辑结果完全一致；
   - 像素窗口之外的解压数据与原始一致。
4. 产物只写 `work/build/japan/`，绝不覆盖 `unpacked/japan/`。

**回写余量没有想象中宽裕**：槽位长度就是原压缩流的长度，盘上没有预留留白，
所谓「余量」只是我们重压比原编码器紧出来的那一点。已测的 168 张
（`analysis/image-headroom.csv`）：余量中位 **242 B（1.2%）**，最小 −13 B，最大 626 B，
其中 1 张（`FLD/FACE/FACE108.DAT:S55_01T.DA`）放不下——正是演职员表那张 3 色文字图。
所以改图策略是**用中文覆盖原日文区域**，不要整块新增色块；改动前先查该图余量。

> 该表只覆盖第一轮导出的 168 张。2026-11-09 新增的 144 张尚未测余量，回写前需先跑一遍：
> `python analysis/image-headroom.py --jobs 6`。

---

## 9. 验收标准

一张图算「已完成」，必须同时满足：

- [ ] 清单里有这一行，且 `IndexedPng` 能从盘上字节重新解出来（`check-assets.py` 抽样逐字节比对
      `IndexedSha256`，扫描行与 layout 行都覆盖）；
- [ ] 该行在 `work/imageori/previews/` 的拼图里目检过——**不是**「尺寸对、哈希对」就算过；
- [ ] 编辑后的 PNG 通过 `validate-image-edits.py`，无 blocking issue；
- [ ] `import-images.py` 报告 `Verified=yes`，`Fits=yes`；
- [ ] 从 `work/build/japan/` 重新解出该图，画面与编辑结果一致。

统一回归：

```bash
python tools/check-assets.py    # 末尾应有 "Pictures / Image pipeline" 两行且整体 OK
```

---

## 10. 已知边界

### 10.1 已否证的判据（不要再试）

| 想用它做什么 | 为什么不行 | 实测 |
| --- | --- | --- |
| 用 `palette_score` 决定窗口**高度** | 图里大片区域是纯色，「切短」永远不亏分 | `TITLE.BIN:TITL_WK.DT` 在 `y=0` 处，`h` 从 240 到 64 全是 **0.00** |
| 用逐行差分找图边界 | 相邻两张图可能都是纯黑，边界处无信号 | `TITL_WK.DT` 第 704 行边界差分只有 **13** 字节（全行 320 才叫边界） |
| 用垂直/水平相同率区分文字图与色带 | 两者都接近 1.0 | 演职员表 `FACE108` 水平 0.949；色带 `E12_WK` 1.000 |
| 用连贯性当唯一门限 | 横条纹每行同色，相邻像素差为 0，必然低分通过 | 早期 scene 整页横条纹噪声即由此产生 |

**结论**：TITLE 那四刀（240 / 240 / 224 / 256）只能人工定，依据是「总行数 1060、已知四张图」
加上目检；算法在 704 行处拿不到任何信息。多窗口一律走 §5.1 的人工布局表。

### 10.2 覆盖范围

- **不覆盖**：解压长度不等于一个视口的 `.CB`/`.CS`/`.CSB`（图块池、拼图集）。它们被标为
  `table` / `data`，不导出。`FLD/M05/MAP010.DAT:FM070A.CB` 的 341,504 字节即属此类。
- **多图容器需要人工指定**：`TITLE.BIN:TITL_WK.DT` 的四张图见 §5.1；`analysis/image-layout.csv`
  里城市 `0x12C00`/调色板 `0x38000`、标题 logo `0x37000`/调色板 `0x38200`，城市窗口经 VDP1
  显存逐字节验证。**没有自动推断窗口偏移**。
- 标题画面上的「Press Start Button」与底部版权框是独立 VDP1 精灵，
  分别对应 `TITL_WK.DT` 偏移 `0x32000` 的 192×24 和 `0x2F800` 的 320×32
  纹理；New Game / Continue / Option 紧随其后，窗口定义见
  `tools/supplemental-images.py`。
- 少数条目仍读错：`FLD/M0A/MAP025.DAT:FM140A.CB` 导出为棕色纯块（调色板未选中），
  `B1002`/`B1102`/`B1202` 是黑底文本页但文字偏蓝。它们留在清单里待人工核对。
- **转场遮罩不属于「图」**：`LAST/E01.D` 的 `E09_WK/E12_WK/E16_WK/E17_WK` 是白色多边形与
  彩色横条，已在扫描阶段被「主导色占比」拦下（0.10–0.61，真文字图 0.89–0.96）。
- 本规范只解决「盘上静态图片」。动画帧序列、运行时合成特效不在范围内。

---

## 11. 命令速查

| 命令 | 作用 |
| --- | --- |
| `python analysis/scan-images.py` | 全盘扫描，产出 `image-scan.csv` / `palette-blocks.csv` |
| `python analysis/scan-by-palette.py --all --exclude analysis/image-layout.csv` | 按 `entry-512` 取色板，产出 `image-layout-auto.csv`（仅 `.DA`/`.DT`） |
| `python tools/export-images.py [--include-suspect] [--limit N]` | 导出到 `work/imageori` + 清单 |
| `python tools/export-images.py --layout analysis/image-layout-auto.csv` | 合并自动布局行；`--layout` 可重复 |
| `python tools/export-images.py --layout analysis/image-layout.csv --only-layout` | 只导人工布局行并合并进清单 |
| `python tools/make-previews.py` | 重建 `work/imageori/previews/` 分类缩略拼图 |
| `python tools/crop-title-logo.py` | 从标题 logo 层裁出透明底字标（`*-alpha.png` / `*-title.png`） |
| `python tools/import-images.py --stage <相对路径>` | 把一张原图复制进 `work/imageedit` |
| `python tools/validate-image-edits.py` | 编辑区预检，有 blocking issue 时退出码 1 |
| `python tools/import-images.py` | 回写 + 四项校验，产物在 `work/build/japan` |
| `python tools/check-assets.py` | 全项目回归校验 |
