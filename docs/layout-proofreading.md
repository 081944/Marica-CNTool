# 排版校对方案（2026-11-10 定稿）

用户确认：**游戏正文对白与语音字幕都纳入本轮校对**。
第 0 轮建立工作台与基线清单；**第 1 轮（2026-11-10）已完成工具根因修复、译文回填与镜像回归**，
**第 2 轮（2026-11-18）修正对白续行缩进**，结果分别见第 10、11 节。
第 5 节的 1,621 条是校准前的基线数字，已被第 10 节取代。

## 1. 范围

| 链路 | 数据 | 数量 | 本轮 |
| --- | --- | ---: | --- |
| 固定 UI / 菜单 | `SEN/SEN_DATA.DAT` | 1,603 行 | ✅ |
| 正文对白 / 选项 | `FLD/Mxx/MAC*.DAT` | 3,713 行 | ✅ |
| 语音字幕 | `work/translation/voice/*.txt` | 5,717 段 / 5,865 页 | ✅ |
| 图片菜单（战斗 UI 19 窗口、敌名 52 条） | `work/imageedit/` | 83+ 窗口 | ⛔ 另开一轮：仍是样稿、未进正式镜像，属像素层验收 |

待补输入：出问题的实机截图或 Ymir 存档，用于标定视觉基准与优先级。当前结论均来自静态数据与离线渲染。

## 2. 为什么不沿用旧校验器

`validate-translation.py` 现报 **777 错 / 374 警告**，但它是为「固定槽位 + 逐行比对」写的：

| 旧报告项 | 数量 | 新口径结论 |
| --- | ---: | --- |
| 超槽位 `overflow` | 271 | 现行 `import-complete-text.py` 是变长 operand 重建，译文不受槽位限制；固定 UI 侧实际 0 溢出 |
| 控制符序列不符 | 398 | 大量是把多行句群按单行比对。按单元聚合后 **0 条序列错误**，每行 `#1…#0` 也都闭合 |
| 单行引号不成对 | 1,538 | 跨行引号本就只在首行开、末行闭，属正常；按单元聚合后仅 14 条真不成对 |

直接拿旧报告当清单会被假错误淹没。因此本轮按**三套独立口径**重新扫描。

## 3. 三条链路与判定口径

| | 固定 UI | 正文对白 | 语音字幕 |
| --- | --- | --- | --- |
| 回写 | `import-text.py` slot 模式 | `import-complete-text.py` 变长重建 | DRAM 运行时按字宽绘制 |
| 硬性约束 | 字节数 == 原槽位；尾部补 `U+3000` | 单条记录 = 一屏幕行；渲染列宽上限 | 页宽 ≤ 300 px；每页按字数比例分时长 |
| 控制符 | 逐行严格保留 `#N`、占位符 | 按句群聚合；`#1…#0` 行内闭合 | 无 `#N`，`\|` / 换行会被替换成空格 |
| 主要病灶 | 补白全在尾部、居中/列对齐错位 | 分行节奏、行长极差、缩进、框尾断句 | 中文无空格词边界导致按字符硬切、标点落页首、页时长过短 |

列宽上限默认 40 列（20 全角字，来自原盘最长行与 `r4=40` 的渲染参数），可用
`--max-cols` 调整；**需一次实机标定**后才能当硬门槛。

## 4. 工具

只读，不修改任何译文或镜像：

```powershell
python tools/proofread-layout.py                       # 三套口径全量扫描
python tools/proofread-layout.py --scope menu          # 只扫一类
python tools/proofread-layout.py --max-cols 44         # 标定后改列宽上限

python tools/preview-layout.py --sample 5              # 每类挑 5 条高严重度自动出图
python tools/preview-layout.py --id 003717 --id 004176 # 指定菜单行
python tools/preview-layout.py --unit U0002            # 指定对白句群
python tools/preview-layout.py --source FLD/M00/MAC000.DAT --limit 8
python tools/preview-layout.py --voice FLD_M0B_PCM2557 # 指定语音资源
python tools/preview-layout.py --text "　　装　备　　"    # 任意文本试排
```

产物：

| 文件 | 内容 |
| --- | --- |
| `work/build/proofread/menu-layout.csv` | 固定 UI 问题清单 |
| `work/build/proofread/dialogue-layout.csv` | 正文对白问题清单 |
| `work/build/proofread/subtitle-layout.csv` | 语音字幕问题清单 |
| `work/build/proofread/summary.json` | 分类计数、输入文件 SHA-256、口径说明 |
| `work/build/proofread/preview/*.png` | 原版 / 中文 1:1 对照图 |
| `work/build/proofread/preview/preview-index.csv` | 图片索引 |

清单统一列：`scope, key, source, unit, issue, severity, detail, original,
translation, suggestion, status`（`status` 留作校对回填）。按 `high → medium → low` 排序。

预览图图例：**浅灰格子**＝译文自带的空格/缩进，**橙色格子**＝回写工具补在尾部的空格，
**红框**＝原槽位宽度，**红色细竖线**＝`#N` 调色板控制（不占列）。字模取自
`work/fonts/chinese/font-16x14-cn.bin`（共享 2,280 槽），字幕按
`shared-advances.bin` 的不等宽字宽绘制，与运行时同口径。

## 5. 首批清单（实测 1,621 条）

| 链路 | 条数 | 主要问题 |
| --- | ---: | --- |
| 菜单 | 604 | `tail_padding` 591（其中补 ≥12 B 判 high）、复合块列锚点偏移 5、对齐空格变化 5、占位符待核 3 |
| 对白 | 106 | 框尾悬空虚词 63、句群行长极差 22、引号不成对 14、行首标点 5、末行未收尾 2 |
| 字幕 | 911 | 页时长 < 1 s 715、按字符硬切 146、标点落页首 18、单页过密 32 |

典型样例：

- `003717 「　　装　備　　」→「　　装　备　　」`：短译文靠尾补空格维持槽位，居中位置偏移。
- `004176` 存档画面复合块：原文列锚点 `[5,10,15,38,42,55,65,69]`，译文变成
  `[9,38,42,51,71,90,114]`，日期与状态列错位。
- `U0002` 对白句群：两行长度 20 / 24 列，续行 4 个全角空格缩进。
- `FLD_M00_PCM0207`：24 字宽 295 px 撑满第一页，硬切后第二页只剩「妙啊。」。

**高严重度 352 条应先处理**：菜单列位错位、字幕硬切与页首标点、对白引号/行首标点。

## 6. 分轮校对流程

1. **结构项（可批量）**：占位符、`#N`、行首标点、引号成对、强调闭合、字幕 `|`/换行分隔。
   机器能改的直接改，其余标 `status=needs_human`。
2. **菜单排版**：按「屏幕」分组（主菜单、存档/读档、状态/能力/道具、地名、战斗提示），
   每组出对照图。规则：按中文实际列宽重新分配**首尾**空格做居中，禁止只靠尾部补白；
   复合块按原列锚点重排，数值/状态列必须对齐；`fixed_text` 1,155 条重点复查。
3. **正文对白**：以 `analysis/translation-sentence-groups.csv` 的 2,577 个句群为最小单位，
   **不按单行**；保持行数重新分行、行长均衡、缩进统一、框尾不断在虚词，顺带复核术语与口吻。
4. **语音字幕**：逐页看分页与断句（避头尾、不劈词）、抽听长语音的时轴；
   `page_too_short` 优先合并分页，其次人工改时间段。
5. **实机抽样**：抽最长句群、最多 `#N`、最宽菜单、存档画面、战斗 UI、长语音与场景切换，
   重建镜像后在 Ymir（4 MiB DRAM 卡）截图核对。

## 7. 编辑入口与回归

只改两处人工输入，**其余一律只读**：

- `work/translation/events/*.txt` 最后一个 `|` 之后的中文；
- `work/translation/voice/*.txt` 的 `chinese` 列（9 列 Tab + CRLF，不动其它列）。

`text-catalog.csv`、`work/build/data/translations.csv`、`text-writeback.csv` 都是自动生成，
手改会丢。每批 ≤50 条，改前留 SHA-256，回填清单 `status`：

```powershell
python tools/assemble-translations.py
python tools/import-complete-text.py              # 内部会调用 import-text.py（固定 UI）
python tools/assemble-voice-subtitles.py
python tools/build-voice-subtitle-assets.py     # 分页/时轴改动后必须重建 DRAM 资产
python tools/proofread-layout.py --out-dir work/build/proofread/round1
python tools/preview-layout.py --lists work/build/proofread/round1 --sample 4
python tools/build-release.py
python tools/verify-disc-build.py
```

注意：`import-text.py` 对 FLD/MAC 用 slot 模式必然报 `error`/`overflow`，属已知噪声；
`import-complete-text.py` 已改为只在**固定 UI 行**未写成功时中止，其余交给变长 operand 重建。
工作表的译文分隔符是 `" | "`（前后各一个半角空格），译文自身可含首尾空格，
批量回填时不要用 `rsplit('|', 1)` 粗暴拼接，否则会把分隔符空格算进槽位导致溢出。

## 8. 验收门槛

- 固定 UI：`alignment_shift` / `column_anchor_shift` / `slot_overflow` 归零；`tail_padding`
  逐条确认是刻意居中而非错位。
- 正文对白：0 条行首标点、强调跨行、引号不成对、超列宽；句群行长极差收敛到 ≤8 全角字。
- 语音字幕：0 条页首标点、按字符硬切；页时长 ≥1 s（或人工记录例外）。
- 抽样场景截图与预览图一致；镜像回读 5,316 条译文、`check-assets.py` 与
  `verify-disc-build.py` 全绿。

## 9. 已知限制

- 列宽上限 40 列是保守值，未经实机标定；当前译文最宽 36 列，尚无超宽行。
- 预览器画的是字形与列位，不模拟 VDP1 调色板、窗口边框与 sprite 合成。
- `Ｒ` 等全角字母既可能是运行时占位符，也可能是 `ＲＡＭ` 之类单词的一部分；
  扫描器已加边界判定，剩余 3 条需人工确认。
- 图片菜单、字模重绘、字库容量、字幕显存保留区不在本轮范围。

## 10. 第一轮校对结果（2026-11-10）

产物目录 `work/build/proofread/round1/`（三份清单、`summary.json`、`round1-changelog.csv`、
`preview/*.png` 14 张、`backup/` 改前工作表副本）；验证镜像为临时构建，已清理。

### 10.1 先分清「伪问题 / 工具根因 / 译文问题」

基线 1,621 条里真正要动译文的很少：

| 类别 | 条数 | 结论 |
| --- | ---: | --- |
| `tail_padding` | 591 | **伪问题**。固定槽位必须补回原字节数；原文左对齐时尾补白正确且不可见。仅 5 条原文首尾都有空白的居中标签是真问题 |
| `page_too_short` 单页 | 641 | **伪问题**。2–3 字短台词的语音本身 <1 s，字幕跟随音频是正确行为。记为 `informational` |
| `hard_page_cut` / `page_initial_punct` / 多页短页 / `dense_page` | 196 | **工具根因**。旧分页按 ASCII 空格分词，中文整句被当成一个词按字符硬切 |
| `quote_unbalanced` / `line_initial_punct` | 19 | 部分是真问题，部分是句群跨单元引号、`？「` 说话人标记造成的误报 |
| 菜单居中标签、列位、占位符 | 18 | **真问题** |

`informational` 计数：`menu_tail_padding_expected` 1,071、`subtitle_single_short_cue` 641、
`menu_composite_anchor_ok` 232。这些不再进问题清单，但保留计数便于复核。

### 10.2 工具改动

| 文件 | 改动 |
| --- | --- |
| `tools/marica_subtitle_layout.py`（新增） | 分页单一真源：优先在 `。！？；，、…` 后断页、避头尾、ASCII 词/数字不拆、按渲染宽度加权分配时长并给多页 cue 每页 1 s 下限 |
| `tools/build-voice-subtitle-assets.py` | 运行时接入共享分页与新时轴；顺带修正原时长公式把 cursor 当成 cue 起点的偏移 bug |
| `tools/proofread-layout.py` | 三套口径二次校准：尾补白/单页短 cue 降级 info；引号改为与日文原文结构比对；菜单改为比较**末字段起始列**（中文变短时空格段必然前移，比较空格段会误报）；说话人标记 `？「` 不算行首标点 |
| `tools/preview-layout.py` | 接入共享分页，新增 `--lists` 指向轮次清单 |
| `tools/import-complete-text.py` | 不再因 `import-text.py` 对 FLD 的已知 slot 报错而中止，只在固定 UI 行写失败时报错 |

### 10.3 译文回填（8 组 / 11 行，明细见 `round1-changelog.csv`）

- 5 条居中标签（`003722/003728/003729/003766/003772`）：让译文**自身填满槽位**且左右对称，
  工具补白归零。例如 `　选　项　`(10 B) → `　　选　项　　`(14 B)。
- `004172` `SP不足！` → `ＳＰ不足！`，与全项目全角占位符一致。
- `000436/000647` 补闭引号 `”`，保持 5 全角空格缩进；
  `000237/000475/000686` 把行首 `……` 移到句末，消除行首标点。

### 10.4 数字对比

| 指标 | 基线 | 第一轮后 |
| --- | ---: | ---: |
| 问题总数 | 1,621 | **130** |
| 高严重度 | 352 | **42** |
| 菜单 | 604 | **9** |
| 对白 | 106 | **85** |
| 字幕 | 911 | **36** |
| 字幕按字符硬切 | 146 | **33** |
| 字幕标点落页首 | 18 | **0** |
| 字幕页时长 <1 s | 715 | **0**（641 条为音频本身短，记为 info） |
| 引号不成对 / 行首标点 / 末行未收尾 | 21 | **0** |

### 10.5 回归结果（全绿）

`assemble-translations` → `import-complete-text`（5,316 条、412 处 MAC 分支重定位、0 skipped）
→ `assemble-voice-subtitles`（5,717 段 / 0 待译）→ `build-voice-subtitle-assets`（1,214 语音、
5,860 页）→ `build-release` → `verify-disc-build`：

- 镜像 644,763,168 B / 274,134 帧 / 2 轨，81 个补丁文件、4,690 扇区，EDC/ECC 全通过；
- 回读 **5,316 条译文**（含控制符）与中文 63,840 B 共享字模一致，0 坏扇区；
- DRAM payload 275,828 B，距 300 KiB 上限尚有 **31,372 B** 余量；
- 预览图复核：`003722` 居中对称且无橙色补白；`FLD_M00_PCM0207` 第一页在句号后断开，
  第二页为完整「这家伙有点不妙啊。」（原为孤立「妙啊。」）。

### 10.6 剩余 130 条与下一轮

| 剩余项 | 条数 | status | 处置 |
| --- | ---: | --- | --- |
| 对白框尾悬空虚词 | 63 | `round2_reflow` | 按句群整体重新分行，断在词组边界 |
| 句群行长极差 | 22 | `round2_reflow` | 保持行数、均分各行 |
| 字幕无自然断点长句 | 33 | `round2_rewrite` | 补标点或人工改写，使分页落在分句边界 |
| 菜单列位 / 复合块 | 7 | `needs_screenshot` | **需 2–3 张实机截图**标定存档画面字段列位后再改 |
| 字幕单页过密 | 3 | `round2_rewrite` | 同上 |
| 菜单占位符 | 2 | `confirmed_ok` | `Ｔ Ｖ 局` 为词内字母、`Ｗランチャー` 为意译，非运行时占位符 |

下一轮顺序：按句群重排对白 → 长字幕补标点 → 拿到截图后定稿菜单列位 → 重建镜像实机抽样。
改动前工作表副本在 `round1/backup/`，可逐文件回滚。

## 11. 第二轮：续行缩进对齐（2026-11-18）

产物目录 `work/build/proofread/round2-indent/`（`indent-changelog.csv` 512 行、
`indent-fix-summary.json`、`backup/` 23 份改前工作表、`preview/*.png` 4 张、
三份清单与检查器 `summary.json`）；改前基线在 `work/build/proofread/round2-indent-before/`；
验证镜像为临时构建，已清理。

### 11.1 根因

引擎一条记录只画一行，句群换行全靠人工控制。日文续行的缩进值等于「首行说话人标记 + `「`」
之后的正文列；中文化后说话人译名长度变了，引号也从 `「` 换成 `“`，但续行的全角空格数
照抄日文，于是第二行起不再与首行引号后的正文对齐。

实测：日文 764 个 `quote` 句群里 762 个符合该规则（另 2 个是说话中途插入旁白的例外）；
中文 515 个错误续行的缩进值全部与对应日文行相同，说明是照抄而非排版随机。

### 11.2 规则

续行缩进 = 首行第一个开引号（`“` 或 `「`）之后的列号，全角空格数 = 列号 / 2。
若首行引号前缀含半角字符（列号为奇数），检查器报 `continuation_indent` 并提示
「首行前缀含半角字符，需手工确认续行缩进」，不做自动换算。

### 11.3 改动范围

| 项 | 数量 |
| --- | ---: |
| 工作表 | 23 |
| `quote` 句群 | 353（按工作表计；去重后 142 种文本） |
| 续行 | 512 |
| 列位变化 | 8→6 323、10→6 72、6→10 56、10→8 38、10→12 8、4→6 6、6→4 6、8→4 3 |
| 未改的旁白/告示句群 | 3（U1816/U1945/U2074） |

只改续行行首的 U+3000，不动正文与控制标签；同源重复工作表同步修改，改后逐行一致。
U1816/U1945/U2074 的引号出现在句子中间（如 `门上贴着“因恐怖袭击，` / `现暂停营业”`），
`unit_type` 不是 `quote`，续行本就顶格，保持原样。

### 11.4 工具改动

| 文件 | 改动 |
| --- | --- |
| `tools/proofread-layout.py` | 新增 `quote_prefix()` 与 `continuation_indent` 规则（dialogue 口径，medium）；summary 规则表同步 |
| `tools/reflow-dialogue.py` | 新增 `normalize_indents()`：句群重排后按新首行重算续行缩进，不再保留旧缩进；docstring 同步 |

### 11.5 验收

| 指标 | 改前 | 改后 |
| --- | ---: | ---: |
| `continuation_indent`（dialogue 口径） | 512（353 句群） | **0** |
| 全量问题 | — | 6（既有 4 条菜单 `centered_broken`、2 条对白 `line_imbalance`） |
| 字幕问题 | 0 | 0 |

回归链：`assemble-translations` → `proofread-layout`（6 条既有项）→ `import-complete-text`
（5,316 条、0 待译、0 溢出、412 处 MAC 分支重定位、24 个 MAC 文件）→ `build-release`
→ `verify-disc-build`：

- 镜像 644,763,168 B / 274,134 帧 / 2 轨，81 个补丁文件、4,690 扇区，EDC/ECC 全通过；
- DRAM payload 275,854 B，距 300 KiB 上限余 31,346 B；
- SHA256：BIN `2fda89ce0f91272ec9d28ff38dbcd23b348976711ba108bde99db75ef1ce092c`，
  CUE `7d4c64bd79fbbc33e42f230287bb1f4737c82d7d2a025f230e959b16180626fc`。

### 11.6 字库计划自动重排

续行缩进减少后，全库 U+3000 出现次数从 5,916 降到 5,525（净 −391）。
`build-release.py` 按字频重新排序 `work/fonts/chinese/charset-plan.csv`，并重建字模、
码表与 shared 字宽资源，属预期副作用。已复核 1,476 个已译汉字在字库计划中均有槽位；
码表未收录的仅为复用槽/原槽字符。

改动前工作表副本在 `round2-indent/backup/`，可逐文件回滚；逐行变化见
`round2-indent/indent-changelog.csv`。
