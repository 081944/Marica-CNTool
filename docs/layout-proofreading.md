# 排版校对方案（2026-11-10 定稿）

用户确认：**游戏正文对白与语音字幕都纳入本轮校对**。本轮只建立校对工作台与问题清单，
不批量改译文、不重建镜像。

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

`text-catalog.csv`、`work/build/translations.csv`、`text-writeback.csv` 都是自动生成，
手改会丢。每批 ≤50 条，改前留 SHA-256，回填清单 `status`：

```powershell
python tools/assemble-translations.py
python tools/proofread-layout.py                 # 新口径回归
python tools/import-complete-text.py
python tools/assemble-voice-subtitles.py
python tools/build-release.py --out-dir work/build/proofread-round1
python tools/verify-disc-build.py --out-dir work/build/proofread-round1
```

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
