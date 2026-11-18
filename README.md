# Marica ~真実の世界~ 土星版汉化工具

**当前素材入口（2026-11-09 清理整合）**：游戏文本在 `work/translation/events/`，
语音在 `work/translation/voice/`，中文改图在 `work/imageedit/`。
翻译区已再次精简为游戏文本、有效语音及名词表：4,161 条已译、1,155 条游戏文本待译，
1,072 份语音工作台含5,717段有效台词；重复句群、译文字典和停用记录已移出编辑区。
原图区已按韩文化项目实际回写范围及本地文字图筛为 **94 个候选窗口**（15 张普通图 + 79 个补充字图），
其中当前已制作并纳入 `work/imageedit/` 的改图为 83 张（4 张普通图 + 79 个补充字图）；
去掉全量试探导出、无关立绘/背景、重复原文和解压缓存，保留全部人工译文与当前改图。
默认提取不再生成这些冗余副本。请优先使用 [汉化工作目录与重建命令](docs/localization-workspace.md)；
下文图片总数及全量集合说明是历史研究记录。

**语义校对（2026-11-11）**：第 1、2 轮「上下文连贯／误译」校对已落盘，共修改 252 行、
114 份工作表（第 1 轮修 ASR 误听并统一术语，第 2 轮对齐 M00 重复资源、技能名与场所名）。
`work/translation/专用名词表.txt` 的 94 条待定项已全部结案；M00 两份重复资源
164/164 行中文一致；全库「同日文多中文」从 105 组降到 7 组，且均为登记的语境例外。
新增汉字 0、控制标签问题 0，`tools/build-release.py` 全链路回归通过。
决策与例外清单见 `analysis/semantic-proofread/`，完整方法与验收数据见
[语义校对工作记录](docs/semantic-proofreading.md)；版面问题另见
[版面校对](docs/layout-proofreading.md)。

**本地 GPU 语音校对（2026-11-11）**：项目内新增一套可复现的本地日文 ASR 工作台
（`work/asr/venv/` + `tools/asr-proofread.py` + `requirements-asr-gpu.txt`），
用 RTX 2070 / 8 GiB 跑 `kotoba-whisper-v2.0-faster` 逐 cue 识别了全部
1,072 份语音 / 5,717 句（17,740 秒音频、2,161 秒完成、0 失败），
疑点句再用 `faster-whisper-large-v3` 交叉复核 197 句。
据此完成第 3 轮校对：40 行 / 32 份语音表的跨链条专名统一
（`阿露美→晴美`、`东道→东堂`、`魔导小队／康斯→杀人小队／混沌`、
`数据室→资料室`、`影文→影踏` 等），决策见
`analysis/semantic-proofread/round3-asr-*.csv`。
机器稿一律不自动写回，改动仍走 `tools/proofread_semantics.py apply`；
4 句证据矛盾处已切出 WAV 片段留在抽听队列。
`check` 新增汉字 0、控制标签问题 0，`tools/build-release.py` 全链路回归退出码 0，
当轮成片 SHA256 `48cb2c6f6d24dfdada80b1950b1bad1c312139c2492b2ff5afdde4278fcc44c7`。
完整方法、结果与限制见 [本地 GPU 语音识别与语音文本校对](docs/voice-asr-proofreading.md)。

**作者剧本比对（2026-11-11）**：把原编剧遠藤正二朗公开的 1995 年初期剧本
（`work/audio/reference/senka-marica/`，13 文件 / 8,456 行 / 33 章）与全库逐句对齐。
实测**不能当「配上就 100% 对」的答案**：强匹配只覆盖 2,786/11,033 行（25.3%），
其中与剧本逐字相同的仅 679 行（6.2%）；事件链强匹配只有 2.6%，语音链 46.3%。
它的价值在拆同音误听与定位专名错译。据此完成第 4 轮：27 行 / 24 份语音表——
`山木→八卷` 20 行（剧本 `八巻信長` + ROM + 名词表）、`调子的→铫子` 4 行（另补 4 行
二次修订，把被整串替换吞掉的助词 `の` 加回来）、
`新锐队→亲卫队` 2 行（`親衛隊/新鋭隊` 同为 しんえいたい）、
`素子の仕様→阻止のしよう` 1 行（原译「元件的规格问题」失义）。
第 5 轮改用**片段级单调对齐**（`tools/align-author-script.py`）：按音频文件做 cue↔剧本行的
递增配对，只有连续两条以上配对成功才算「整段对应成立」，再逐句定位差异。
5,717 句里配对成功 2,383 条（41.7%），其中 1,235 条在已确认段落内；实词差异 172 条，
绝大多数是成品改名（`武藤→神崎`、`真実の徒→ファクト機関`）而非听写错误。
靠韩文参考 / ROM / 名词表二次印证，第 5 轮落盘 8 行（`奥罗加斯→奥尔加`、`御生会议→五星会议`、
`康多里奥→康多尔`、`正德百货→西德百货`、`企业化研讨会→创业家研讨会` 等）。
剩余 125 条实词差异用**全库词频**分诊（`tools/triage-script-diffs.py`）：92 条属成品固定叫法、
17 条纯增删、14 条前两轮已改，逐条读完后**没有新增可落盘项**。
四个工具均只读；`check` 新增汉字 0、控制标签问题 0，全链回归退出码 0（DRAM 载荷 275,854 B），
成片 SHA256 `8d974ccededd348f23a9ca63c76069660adc9e61886ac29ba3e76496fb775da1`。
方法与限制见 [作者初期剧本与游戏文本的逐句比对](docs/author-script-matching.md)。

**对白续行缩进（2026-11-18）**：修正中文化后第二行起与首行引号后正文不对齐的问题。
日文续行按「说话人 + `「`」的列宽缩进；中文说话人长度与引号字形都变了，照抄日文空格就会错位。
按「续行缩进 = 首行开引号后列号」重算了 353 个 `quote` 句群 / 512 行（23 份工作表），
3 个引号在句中的旁白/告示句群保持顶格；检查器新增 `continuation_indent` 规则，
`reflow-dialogue.py` 在重排时同步重算缩进。该问题 512 → **0**，全量仅余 6 条既有菜单/行长项；
回填 5,316 条、0 溢出，镜像重建与 EDC/ECC 校验通过，成片 SHA256
`2fda89ce0f91272ec9d28ff38dbcd23b348976711ba108bde99db75ef1ce092c`。
U+3000 减少 391 次使字库计划按频重排，字模/码表/shared 资源由构建脚本重新生成。
详见 [版面校对 §11](docs/layout-proofreading.md#11-第二轮续行缩进对齐2026-11-18)。

**韩文资料整合（2026-11-09）**：已采用上游韩文语音表及最终修正表，
1,214 个音频 / 5,907 段已接入 `work/translation/voice/`，5,717 段待中文翻译，
190 段按上游停用。补回 1,155 个漏提文本槽，原有 4,161 条中文全部保留；
导出 79 个遗漏字图窗口并提供对应回写工具，修复标题模块的字库副本。
这是当前数据和工具状态，后文历史统计以此为准。未重建成品镜像。
详见 [整合说明与实际编辑入口](docs/reference-integration.md)。

**语音识别准备（2026-11-09，历史小样）**：已导出并验证 1,214 段 WAV（约 5:03:08），
位于 `work/audio/wav/`，附来源/时长清单。23 秒小样已本地生成日文 SRT，
并验证“纯日文 TXT → 音频时间对齐”流程。这段 WAV 清单仍是当前 GPU ASR 的输入；
早期 CPU / 网站识别流程只作历史备用，见 [语音识别与时间轴](docs/voice-asr.md)，
现行方法见 [本地 GPU 语音识别与语音文本校对](docs/voice-asr-proofreading.md)。

**字幕已出字（2026-11-09）**：通过 DRAM 调用原生文字渲染器，并在每帧原 VDP1
上传后追加字幕精灵，用户已确认底部“字幕测试”可见且位置正常。自动清屏已通过
运行验证；字幕表、分段计时及跨场景显存分配尚未接入。仍是模拟器内存原型，
未修改 BIN/CUE，见 [可见字幕记录 §13](docs/subtitle-hook.md#13-2026-11-09-可见字幕与自动清屏已验证)。

**字幕推进（2026-11-09 DRAM 原型）**：已在 4MB DRAM 中执行新的语音探针，
通过函数指针 `0x06006A20` 接入真实 PCM 路径，连续记录对白 **101 → 102 → 103**
并返回原函数；不再覆盖旧 FACE 入口或占用游戏 BSS。内部 RAM 尚无已证明安全的
驻留区。当前仅为模拟器内存中的调试原型，**未接字幕绘制、未重建镜像**，见
[DRAM 运行记录 §12](docs/subtitle-hook.md#12-2026-11-09-dram-语音探针闭环101--102--103)。

**字幕最新状态（2026-11-09 现场调试）**：已在 SEN 对白截获
`0x06003E2C(r4=103)` → `PCM0103.AIF`。旧 hook `0x0600FB5C` 实为 FACE
资源路径，且旧代码洞/计数器属于活跃游戏状态，已禁止继续生成该补丁。
旧字幕方案与下文历史“完成”描述均以 [最新现场记录 §11](docs/subtitle-hook.md#11-2026-11-09-ymir-对白现场调试旧方案作废)
为准；目前尚未实现可见字幕，现有成品镜像未更新。

本仓库按 `Wachenroeder-CNTool` 的分层方式组织（`analysis/` 一次性解包脚本、`tools/` 可复用工具、`unpacked/` 原盘解出文件、`work/` 可编辑资产、CSV 作为稳定中间格式、`.gitignore` 白名单），但脚本针对 Marica 的 ROM 结构重新实现，不复用其代码。

当前进度：**第一步（解包、字库、文本提取）**、**第二步（图形资源检查）**、**第三步（文件头取证）**、**第四步（IDA + Ymir 逆向链路）**、**第五步（Ymir 定位图片位置）**均已完成并通过 `check-assets.py` 统一校验；**第六步（图片导出与回写）已打通闭环**：盘上图形是 **LHA level-0 容器 + 公开的 LArc `-lz5-` 压缩**，移植了 Lhasa 的参考解码器与自写编码器，**312 张图已从盘上文件解成可编辑 PNG**（含全部 142 张立绘与 7 张演职员表），并完成「改图 → 校验 → 回写模块 → 重新解出比对」的全流程验证。规范见[图片导出与回写规范](docs/image-export-spec.md)。**第七步（文本回写）工具已就绪**：`tools/import-text.py` 支持译文变短（全角空格补齐）与变长（脚本区净预算重分配 + 头部段表重定位），字节级验证与幂等性已通过，规范见[文本回写规范](docs/text-writeback.md)。**字库字码映射已确定**（盘上自带码表，见[ROM 结构](docs/rom-structure.md) 第 4 节）；
**字模反写（第八步）已完成**：按 `0257 = 愛` 起全量重绘 1,176 个简体字模（见[字库需求统计](analysis/font-demand.md)）；
**第九步（镜像重建）已打通**：`tools/build-disc-image.py` 按参考项目 `Wachenroeder-CNTool` 的方式把 32 个译文文件**原地写回数据轨**、
重算 Mode 1 的 header/EDC/ECC，产出 `work/build/final/Marica-CN.bin` + `.cue`；
`tools/verify-disc-build.py` 从成片镜像回读，32 个文件、3,820 条中文记录、字库窗口全部一致（见[镜像重建规范](docs/disc-build.md)）。
模拟器实机确认与语音字幕正在推进，最新状态见下文及 [字幕方案 §10](docs/subtitle-hook.md#10-2026-11-09-续查先修执行正确性再验证画面)。

## 实测速览

| 项目 | 结果 |
| --- | --- |
| 镜像 | CUE + 2 BIN；Track 01 `MODE1/2352` 273,384 扇区，Track 02 CD-DA 750 扇区；`SEGA TP T-60 / T-6008G / V1.004 / 19970227 / J` |
| 解包 | ISO9660，2,507 文件 / 79 目录 / 556,718,152 B；`/FLD` 383.75 MiB、`/SEN` 139.66 MiB |
| 字库 | `SEN/SEN_DATA.DAT` `0xE000` 起，**16×14 1bpp、每字 28 B**（行 0/13 为留白），确认 **1,377 个字位**（index 0–1376）；步长由 `infer_step` 从原盘数值验证 |
| 字库码表 | **`SEN.BIN` `0x630E8` 起 1,377 项严格递增的大端 SJIS 码**（`0x8140`–`0xE8F2`），第 N 项 = 字库 slot N 的码位；`font-map.csv` / `font-code-template.csv` 已全部填好，`check-assets.py` 逐项回归 |
| 文本 | 明文 Shift-JIS，共 **4,131 条**：对白 3,574 + 选择肢 139 + 菜单标签 86 + 系统明文 332（对照英化版补回 `00 02` 选择肢与末尾对白共 141 条；`literal` 扫描止于实测文本区边界 `0x9947`，越界的 74 条压缩图形假阳性归档在 `excluded-noise.csv`） |
| 语音 | 1,214 个标准 AIFF，8-bit 单声道 22050 Hz PCM；主线剧情**原版无字幕** |
| 图形 | 2,507 文件已分类：1,099 个自定义压缩图形（体部熵 7.06–7.83、BE16 bit15 0.28–0.53）、34 个 BE16 `.PAC` 容器、**0 个可解码的自包含位图** |
| 图形头 | 944 个 `SEN/Bxx/B####.DAT` 共用同一种 BE32 偏移表容器，**944/944 可无损拆出 4,188 个图像块**；盘上无文本 magic（仅 AIFF 的 `FORM`）；官方 CMP / delta-Huffman 格式实测 0 命中 |
| 图片位置 | 实机 CD trace 1,956 扇区读取 → 1,929 条映射、1,929 条逐字节验证、0 不符；第一个场景图形 = `FLD/SPAC/FLD001.PAC`（24 记录，末条 281,042 B 载荷）+ `SEN/MRCTAIKI.DAT`（9 块）；运行时驻留 `0x002CF000` / `0x00260000` / `0x00200000` / `0x060C0000` |
| 图片格式 | **LHA level-0 容器 + LArc `-lz5-`**（4 KiB 窗口、最长匹配 18 B）；全盘 **5,370 条 LZ5 资源 / 1,215 个文件** |
| 图片导出 | **312 张**已导出 PNG：立绘 142、场景 120、结局 37、背景 11、标题 2。其中立绘整类靠「调色板在 `entry-512`」这条容器规律找回（原先只认出 30 张）；场景/背景沿用调色板连贯性择优；标题等四窗口条目按 `analysis/image-layout.csv` 人工定位 |
| 回写 | 改图 → 校验 → 重压回原槽位（模块长度不变）→ 四项比对；已实测 7 张 `Verified=yes`。**余量中位仅 242 B（1.2%）**，槽位无预留留白，改图须覆盖原区域（`analysis/image-headroom.csv`） |
| 空间 | 数据轨剩余约 0.5 MiB，无法直接扩容 |
| 镜像重建 | `work/build/final/Marica-CN.bin` 644,763,168 B / 274,134 帧 / 2 轨；32 个译文文件**原地覆盖** 3,376 个扇区，实际只有 **181 个扇区**字节变化（0.07%）；被改扇区 EDC/ECC 全过，前 32 扇区（IP.BIN/PVD/根目录）与原盘一致 |

详见 [ROM 结构](docs/rom-structure.md)、[提取流程](docs/extraction-workflow.md)、[图片导出与回写规范](docs/image-export-spec.md)、[文本回写规范](docs/text-writeback.md)、[镜像重建规范](docs/disc-build.md)、[语音字幕 Hook 方案](docs/subtitle-hook.md)、[多程序覆盖架构](docs/overlay-architecture.md)、[图形导出（旧 VDP 路线）](docs/image-export.md)、[文件头取证](docs/file-signatures.md)、[逆向工作流](docs/reverse-engineering-workflow.md)、[图片定位](docs/image-location.md)。

## 环境与自备文件

- Windows，Python 3.10+。
- `pip install -r requirements.txt`（第一、二步只用 Pillow；`fonttools` 供后续生成中文字库）。
- 自备日版镜像，放在 `rom/`（本仓库不提供镜像）：
  - `Marica - Shinjitsu no Sekai (Japan).cue`
  - `Marica - Shinjitsu no Sekai (Japan) (Track 1).bin`（MODE1/2352 数据轨）
  - `Marica - Shinjitsu no Sekai (Japan) (Track 2).bin`（CD-DA 音轨）

## 执行顺序

在项目根目录依次执行。`check-assets.py` 放在最后，一次覆盖前三个阶段；若跳过某一步的命令，它会明确列出缺失产物并退出 1（校验必须与文本提取串行）。第四阶段依赖实机调试，需先启动 Ymir，不纳入自动顺序。

```powershell
# 第一步：解包与提取
python analysis/extract-iso.py
python tools/extract-font.py
python tools/extract-text.py
# 第二步：图形检查（历史探测，确认盘上无自包含位图）
python analysis/probe-images.py
python tools/export-vdp.py             # 生成 work/imageori/sprites-template.csv
# 第三步：文件头取证与公开格式排查
python analysis/probe-headers.py
# 第六步：图片扫描、导出、回写
python analysis/scan-images.py                    # 图块类：连贯性择优
python analysis/scan-by-palette.py --all --exclude analysis/image-layout.csv   # 立绘/背景：entry-512
python tools/export-images.py --layout analysis/image-layout-auto.csv --layout analysis/image-layout.csv
python tools/make-previews.py
#   （改图后）python tools/validate-image-edits.py && python tools/import-images.py
# 第九步：文本+字库写回、镜像重建、成片验证（一条命令）
python tools/build-release.py
#   等价于：
#   python tools/import-text.py --mode slot --code-map work/fonts/chinese/code-map.csv
#   python tools/import-font.py
#   python tools/patch-subtitle-hook.py          # 语音 -> 字幕 hook（写 SEN.BIN）
#   python tools/verify-subtitle-hook.py
#   python tools/check-assets.py
#   python tools/build-disc-image.py
#   python tools/verify-disc-build.py
# 统一校验
python tools/check-assets.py
```

> 完整顺序见 [提取流程](docs/extraction-workflow.md) 与 [文件头取证](docs/file-signatures.md)。

### 第一步产物

| 命令 | 产物 |
| --- | --- |
| `analysis/extract-iso.py` | `unpacked/japan/`、`analysis/file-manifest.csv`、`work/extracted/track-info.json` |
| `tools/extract-font.py` | `work/fonts/original/` 字模库（`font-16x14.bin`）、字表 CSV、6 张接触表 PNG、`font-verify.png` 对齐核对图、元数据；**现在自动从盘上码表回填映射** |
| `tools/build-font-map.py` | 单独重填 `font-map.csv` 的 `char`/`note`、`font-code-template.csv` 的 `char`/`sjis`/`note`、以及 `font-meta.json` 的码表元信息（幂等，可选） |
| `tools/extract-text.py` | `work/text/japan/` 逐源原文、`work/text/catalog/` 翻译总目录（4 类文本 + `text_quality` 标注）、`excluded-noise.csv` 越界噪声归档、审计清单、报告 |
| `tools/import-text.py` | **文本回写**：读 `work/build/data/translations.csv` 生成 `work/build/japan/`（`--mode slot` 零偏移漂移 / `--mode reflow` 支持超长行）、`text-writeback.csv` 逐行报告、汇总 JSON；`--code-map` 接简体字复用码位 |
| `tools/build-translation-catalog.py` | 按资源生成 `work/text/catalog/japan/*.txt` + `*.json` 与 `work/translation/events/`、`units/` 模板；**绝不覆盖已有译文**，原文/偏移变化直接报错要求人工合并 |
| `tools/assemble-translations.py` | 逐文件核对 sha256、局域 id、偏移、长度、原文后，汇总成 `work/build/data/translations.csv` 与 `translation-units.txt`（机器产物） |
| `tools/analyze-font-demand.py` | 从逐文件译文统计字库需求：`work/fonts/chinese/charset-needed.csv`（待造字）、`charset-reuse-slots.csv`（可分配槽位）、`charset-demand.txt` / `charset-summary.json`；改译文或补漏后重跑即自动更新 |
| `tools/build-font-plan.py` | 槽位分配（全量重绘策略）：`charset-plan.csv`（char→slot→sjis→reuse）、`code-map.csv`（`import-text --code-map` 用）、`font-plan.txt`；分配为快照，重跑只追加不重排 |
| `tools/build-chinese-font.py` | 用 TTF 渲染 16×14 1bpp 字模：`font-16x14-cn.bin`、5 张接触表、`font-verify-cn.png`、`font-meta-cn.json`；`--font` 可换字体 |
| `tools/import-font.py` | 把中文字库覆盖到 `work/build/japan/SEN/SEN_DATA.DAT @0xE000`（必须在 `import-text.py` **之后**跑），校验窗口外字节不变 |
| `tools/mode1_ecc.py` | Mode 1/2352 扇区完整性：`verify-raw` 逐扇区核对 sync/地址/EDC/ECC，`rewrite-ecc` 重算（参考项目 `chd-disc-tool` 的等价实现） |
| `tools/build-disc-image.py` | **镜像重建**：把 `work/build/japan/` 的译文文件按原 LBA 原地写回 Track 01，重算被改扇区的 EDC/ECC，拼出 `work/build/final/Marica-CN.bin` + `.cue` 与 `build-manifest.json` |
| `tools/verify-disc-build.py` | 从**成片镜像**回读：CUE/音频逐字节、32 个译文文件、抽样的未改文件、`0xE000` 字库窗口、3,820 条中文记录反解、扇区 EDC/ECC |
| `tools/patch-subtitle-hook.py` | **第一版字幕 hook**：在 `SEN.BIN` 的 `0x0600FB5C`（脚本 op `0x1D` 播语音）打 12 字节跳转，trampoline 调引擎自己的 `0x06004ECA(layout=40, scale=3, text, VDP1 槽地址)`；字幕文本用现有中文字模码，`--text/--slot/--dry-run` 可调 |
| `tools/verify-subtitle-hook.py` | 静态校验补丁 12 项：hook 字节、重放序列、栈配平、字面量池、文本 `00 1B` 结尾、渲染函数序言未变、除补丁窗口外零改动 |
| `tools/check-hook-anchors.py` | 只读锚点自检：语音入口/渲染入口/12 个 VDP1 纹理槽/代码洞是否仍与文档一致 |
| `tools/analyze-programs.py` | 扫描 7 个 overlay，反推加载基址并定位各程序的语音构造器与渲染器，产出 `work/build/data/program-map.json` |
| `tools/debug/` | Ymir DebugRPC 调试链：`ymir_cmd.py` 单发请求、`marica-probe.py` 自动推进、`marica-watch.py` 断点监听、`marica-cdwatch.py` 监控语音加载、窗口抓图与按键脚本；profile 在 `tools/debug/profiles/ymir-marica` |
| `tools/build-release.py` | 一键发布：`import-text --code-map` → `import-font` → `patch-subtitle-hook` → `verify-subtitle-hook` → `check-assets` → `build-disc-image` → `verify-disc-build`（`--no-subtitles` 可关掉字幕） |
| `tools/sync-translation-events.py` | 把 `apply-units.py` 的汇总结果写回逐文件人工输入，只改最后一个 `|` 后的译文列 |

详见[提取流程](docs/extraction-workflow.md)。

**翻译文本组织**（对齐 `E:/HH/Wachenroeder-CNTool` 的按资源目录形式）：
提取产物与人工译文**物理隔离**，一个资源一个文件、局部编号，不再用全局大表。

| 路径 | 角色 |
| --- | --- |
| `work/text/catalog/japan/<资源>.json` | 只读元数据（源 sha256、偏移、长度、`kind`、局域 id → catalog id 映射），自动生成；TXT 原文副本需按研究选项导出 |
| `work/translation/events/<资源>.txt` | **唯一人工译文输入**，双栏 `[0000] @0x01040c len=20 kind=dialogue \| 原文 \| 译文`；只改最后一个 `\|` 后面 |
| `analysis/translation-sentence-groups.csv` | 句群分组及上下文元数据，不重复保存中文正文 |
| `work/build/data/translations.csv` / `translation-units.txt` | 自动汇总，供校验器与回写器消费，**不人工编辑** |

一条记录只是一屏幕行，翻译时应结合句群上下文，按中文语义安排分行，
最终中文统一编辑在 `events/`。句群汇总表自动生成，不再保留重复的 `units/` 正文。
专用名词表先行、动态补录，`#N` 控制符严格保持。

**后面发现漏掉的文本怎么办**（已实测）：`extract-text.py --preserve-ids` 追加
新记录 → `build-translation-catalog.py` 只在**对应那一个** `events/` 文件末尾
追加一行空模板，其余 24 个文件哈希不变 → 人工只填这一行 →
`assemble-translations.py` → `validate-translation.py` → `import-text.py`。
已填译文永不覆盖，原文/偏移变化会报错要求人工合并，未经 catalog 更新的
野行会被汇总器拒绝。

**翻译已完成**（2026-11-09）：**4,161 / 4,165 行、2,577 / 2,581 个句群单元**，
`validate-translation.py` 0 错误 0 警告。剩余 4 行是已归档图形噪声
（依据见 `work/text/catalog/export-audit.txt`），按"不硬翻乱码"保留原盘字节。
反查噪声时确认是**导出缺陷**：修复了区内图形岛误提取 4 条，并用
`LITERAL_RUN {2,}` 补回 34 条 2–3 字真文本（短地名、状态属性名、战斗模板
主语片段），详见 `work/text/catalog/export-audit.txt`。
历史译文字典已证明与正式译文重复并删除；现有专用名词表去重后为466条。
上下文例外登记在 `analysis/translation-context-exceptions.csv`。`tools/check-assets.py` 通过。

**第八步（字库反写）已完成**：按 `0257 = 愛` 起全量重绘，**不保留任何日文汉字**。
汉字区 1,119 个可分配槽 + 借前缀空闲槽 57 个（全角小写/未用数字/符号，不碰假名）
= **1,176 个简体中文字模**（SimSun 12 px 点阵，16×14 格、28 B/字），
`work/fonts/chinese/font-16x14-cn.bin`。`import-text.py --code-map` 现已
**4,161 行全部写入、0 编码错误**（原先 3,253 条清零），端到端反解 0 mismatch，
`check-assets.py` 全绿。口径与限制见[字库需求统计](analysis/font-demand.md)。

**第九步（镜像重建）已完成**：做法与参考项目 `Wachenroeder-CNTool` 一致——
**不重排 ISO，只原地覆盖**。逐文件校验「新尺寸 == 原尺寸」（32 个文件全部等长，
字库是固定 1,377 × 28 B、文本按槽位补齐），因此目录记录、LBA、其余 2,475 个文件
一个字节都不动；随后对**被改过的 3,376 个扇区**重算 Mode 1 的 header 地址、EDC 和
ECC（`tools/mode1_ecc.py`，等价于参考项目的 `chd-disc-tool rewrite-ecc`），
再拼轨出 `Marica-CN.bin`（644,763,168 B / 274,134 帧 / 2 轨）+ `Marica-CN.cue`。

`tools/verify-disc-build.py` 从成片镜像回读验证：
32 个译文文件与构建树逐字节一致、61 个抽样未改文件与原盘一致、音轨位对位、
`SEN_DATA.DAT @0xE000` 的 38,556 B 中文字库与 `font-16x14-cn.bin` 相同、
**3,820 条记录经随镜像发布的码表反解回中文**、3,376 个被改扇区 EDC/ECC 全过、
整轨抽样无坏扇区。剩下只有模拟器实机确认。详见[镜像重建规范](docs/disc-build.md)。

**第十步（语音字幕 hook，第一版）已落地**：不搬 DRAM、不读 CD，
只在 `SEN.BIN` 内部 1182 B 的一个零填充洞里放 trampoline，
把脚本 op `0x1D` 的语音入口 `0x0600FB5C` 改成 12 字节跳转，
回调引擎自己的文本渲染器 `0x06004ECA(r4=40, r5=3, r6=字幕, r7=VDP1 纹理槽)`。
字幕先写死一句「字幕测试」，用现有 1,176 个中文字模，不新增字库。
成品镜像里 `SEN.BIN` 只有 **111 字节**与原盘不同（hook 12 + trampoline 110，重叠 11），
`verify-disc-build.py` 已确认它们随镜像正确落盘。
方案、汇编清单与现场判读见[语音字幕 Hook 方案](docs/subtitle-hook.md) §9。

**⚠️ 上述 hook 在实机未生效，根因已查明**：Marica 是**多程序覆盖架构**，7 个可执行
文件轮流加载到同一个地址 `0x06002000`，每个界面对应一个。补丁只写在 `SEN.BIN`，
而开场/室内场景运行的是 `OPEN.BIN`（运行时 2 KiB 指纹 2048/2048 匹配），
所以 `0x0600FB5C` 那段代码根本不会被执行。另外**文本渲染器与字库引用只存在于
`SEN.BIN`**，`OPEN`/`TITLE`/`LAST` 里一处都没有。
各程序的基址、语音构造器位置见[多程序覆盖架构](docs/overlay-architecture.md)，
机器可读版为 `work/build/data/program-map.json`（`python tools/analyze-programs.py` 重建）。

**字幕续查（2026-11-09）**：修复第一版 trampoline 的 PR 恢复顺序错误与 r2/r3
未保护问题；新增执行模拟校验、5 项回归测试和只读现场诊断工具
`tools/debug/marica-subtitle-status.py`。修复版 `work/build/japan/SEN.BIN` 已生成并通过
静态验证，**既有 BIN/CUE 未更新，屏幕出字尚未验收**。下一步先在 SEN 场景确认
计数与可见字幕，再接语音编号、长对话分段时间轴和清屏，见 [字幕推进记录](docs/subtitle-hook.md#10-2026-11-09-续查先修执行正确性再验证画面)。

### 第二步产物

| 命令 | 产物 |
| --- | --- |
| `analysis/probe-images.py` | 全盘 2,507 文件分类 → `analysis/image-candidates.csv`、`work/extracted/image-probe.json` |
| `tools/export-vdp.py` | 预置精灵参数模板 `work/imageori/sprites-template.csv`；`--self-test` 只写 `temp/`，不污染真实产物 |
| `tools/check-assets.py` | 抽样读回原盘校验 MD5、字库逐字节比对、文本往返解码；独立复核图形判据、34 个 `.PAC` 字节级重建、像素 codec 与导出流水线自测；再校验 4,188 个图像块清单与官方格式排除结论 |

**第二步的历史结论已被第六步修正**：当时判断「盘上图形是自定义压缩流、静态无法解码」，实际是没认出 **LHA 头 + LArc `-lz5-`**。现在图片走 `analysis/scan-images.py` + `tools/export-images.py` 的纯离线路线；本节保留的是旧的运行时候选路线（当某张图既不是整幅视口、又拿不到调色板时才用）：

1. **Ymir** 载入原盘 → `Debug → Dump all memory` 取 `vdp1-vram.bin` / `vdp2-cram.bin` / `vdp2-vram.bin`，再 dump VDP2 寄存器。
2. **Yabause** 跑到同一画面 → `Debug → VDP1` 记下每张精灵的 Texture address、宽高、Color mode、Color bank。
3. 把参数填进 `work/imageori/sprites.csv`，执行 `python tools/export-vdp.py --vram ... --cram ... --sprites work/imageori/sprites.csv`，得到 PNG + 原始字节切片 + manifest。每张 PNG 都做 `PNG → raw` 逐字节往返断言，参数填错会中止而不是静默出错图。

完整操作步骤、参数字段、颜色字节序排错与三条备选路线见[图形导出方案](docs/image-export.md)。

### 第三步产物

| 命令 | 产物 |
| --- | --- |
| `analysis/probe-headers.py` | 2,507 文件按**头部结构**分类、严格 magic 检查、官方格式排除 → `analysis/header-signatures.csv`、`analysis/container-blocks.csv`（4,188 行）、`work/extracted/header-probe.json` |
| `tools/saturn_cmp.py` | 按 Sega 官方规范实现的 CMP 游程编解码 + BGCon delta/Huffman 头判据（含 Kraft 校验），`--self-test` 含 8 项正/负例 |
| `tools/container_codec.py` | 944 个 B 容器的 BE32 偏移表拆分与字节级无损校验，`--self-test` 含 2 个负例 |
| `tools/check-assets.py` | 追加校验：从原盘抽样重算 25 个图像块的 SHA256、官方格式 0 命中、两个 codec 自测 |

**这一轮的结论**：盘上图形文件没有文本 magic（全文搜到的 `GIF/BMP/PNG/CPK/LZO` 等都是压缩载荷里的随机字节巧合，不能当格式证据）；944 个 `SEN/Bxx/B####.DAT` 是统一容器，`0x20–0x3F` 全 `0xFF`、`0x40` 起是 BE32 偏移表，**944/944 可无损拆出 4,188 个图像块**，每块的 offset / size / SHA256 已登记。按官方 SDK 实现的 CMP 与 delta-Huffman 解码器在 1,010 个文件头、4,188 个子块、64 KiB 窗口上 **0 命中**，因此是自研压缩。可借鉴的开源方案与一手来源链接见[文件头取证](docs/file-signatures.md)。

### 第四步：IDA + Ymir 逆向链路（已搭好，未找到解压函数）

| 命令 / 工具 | 产物 |
| --- | --- |
| `C:\Users\AMD\.workbuddy\mcp.json` | `idalib-mcp --stdio`，66 个 IDA 工具；WorkBuddy 需在连接器管理页点 Trust |
| `tools/debug/ida_mcp_client.py` | 脚本化调用 IDA MCP 的 stdio 客户端（握手、自检、`survey_binary`） |
| `tools/debug/ymir_rpc.py` | Ymir 命名管道 RPC 的纯同步客户端（`instance.ready` / `debug.stopped` / 长连接） |
| `analysis/probe-decompressor.py` | 静态签名扫描 → `analysis/decompressor-candidates.csv`、`work/reverse/ida-jobs.json` |
| `analysis/ida-marica-probe.py` | IDA headless 反汇编（`sh3`、大端）→ `work/reverse/ida-disasm-*.json` |
| `analysis/capture-parser.py` | 热身 + 写监视点自动捕获解析代码 → `work/reverse/capture-parser.json` |

**已核实的硬结论**：Wachenroeder 解压器的签名在 Marica 里 5 处命中，IDA 反汇编证实**全是软件浮点库**；沿用其 `0x06004000` 加载基址对 Marica **不成立**（实机 `0x06004000` 全零）；一次 12 秒实机运行抓到 64 条 CD 扇区读取（`fad` 150–281）与 SCU DMA `0x060F0000`/`0x060FC000` → VDP1 VRAM `0x05C00000`/`0x05C0C000`；但 CPU 写监视点在进入游戏后 **0 命中**，说明数据由 DMA 搬运，下一步要盯 DMA 配置代码而非缓冲区。完整证据、四次自我纠错与下一步操作见[逆向工作流](docs/reverse-engineering-workflow.md)。

### 第五步：用 Ymir 定位图片位置（参考 DarkSavior 的调试文档）

| 命令 / 工具 | 产物 |
| --- | --- |
| `analysis/locate-images.py` | 完整 CUE + 独立 profile + 调试 RPC；`input.set` 按键时间线推进；`cdblock.trace.save` / `scu.trace.save` 服务端落盘 |
| `tools/disc_map.py` | FAD → ISO9660 文件/字节偏移映射，`payload_prefix` 逐字节校验 → `analysis/cd-read-map.csv`、`work/extracted/cd-read-summary.json` |
| `analysis/locate-ram.py` | 分块 RAM 快照 + 三锚点签名 → 文件运行时驻留地址 |
| `analysis/probe-parser-reads.py` | 驻留地址读监视点探测（本轮 **5/5 零命中**，否证） |
| `analysis/compare-vram.py` | VDP1/VDP2/CRAM 快照与载荷锚点对照 → `temp/debug/image-location/vram-comparison.json` |

**这一轮的结论**：游戏按裸 FAD 直读，模拟器内建 `data_file` 映射 **467/467 全空**，必须自己按原盘目录表算（`LBA = FAD − 150`）。按键推进到第一个场景后拿到 1,956 条扇区读取，**1,929 条映射、1,929 条逐字节验证、0 不符**；图形来自 `FLD/SPAC/FLD001.PAC`（FAD 269341–269478）与 `SEN/MRCTAIKI.DAT`（FAD 4151–4247）。四个文件的运行时驻留地址由 head/+0x1000/tail 三锚点闭合确认，`FLD001.PAC` 不驻留（读完即拆）。拆容器得到 24 条 PAC 记录与 9 个 MRCTAIKI 块（3 种头部按 3×3 循环）。VRAM/CRAM 快照里 44 个盘上载荷锚点 **0 命中**，且显存熵 4.70–5.82 / 相邻相同率 0.65–0.72，盘上载荷熵 7.58–7.71 / 相邻相同率 0.01–0.02 → **确有解码阶段，解码结果在显存**，显存快照可作解码器的逐字节标准答案。方法来源、全部数字、五条否证与三条解析路线见[图片定位](docs/image-location.md)。

### 第六步：图片导出与回写（已闭环）

| 命令 / 工具 | 产物 |
| --- | --- |
| `tools/larc_lz5.py` | LArc `-lz5-` 解码器（移植自 Lhasa 的参考实现）+ 反向编码器，`self_test()` 正负例自检 |
| `tools/lha_codec.py` | LHA level-0 头解析、`-lz5-` 解压、原位重压（`rebuild` / `rebuild_with_size`） |
| `analysis/scan-images.py` | 全盘 5,370 条资源分类（`image-8bpp` / `image-4bpp` / `table` / `data`）、像素跨度判定、调色板配对 → `analysis/image-scan.csv`、`analysis/palette-blocks.csv` |
| `analysis/scan-by-palette.py` | 用「调色板在 `entry-512`」这条容器规律补回立绘/背景，只收 `.DA`/`.DT` → `analysis/image-layout-auto.csv` |
| `analysis/image-headroom.py` | 逐图重压余量（回写前先看这张图还能塞多少字节）→ `analysis/image-headroom.csv` |
| `tools/export-images.py` | 导出到 `work/imageori/<类别>/<源路径>/`（预览 + 索引图 + 调色板 CSV）+ `work/imageori/manifests/image-manifest.csv`；`--layout` 可给多次，layout 行覆盖同条目的扫描行 |
| `tools/make-previews.py` | 重建 `work/imageori/previews/` 分类缩略拼图 |
| `tools/crop-title-logo.py` | 从标题 logo 层裁出透明底字标：`TITL_WK-logo-alpha.png` / `TITL_WK-logo-title.png` |
| `tools/validate-image-edits.py` | 编辑区预检：路径映射、尺寸、模式、颜色是否落在调色板内 |
| `tools/import-images.py` | 回写：重压 → 原位填充 → 四项逐字节校验 → `work/build/japan/` |

**关键结论（都可复现）**

- 盘上图片不是自研压缩，而是 **LHA level-0 头 + LArc `-lz5-`**（4 KiB 滑动窗口、最长匹配 18 B、bitmap LSB 优先）。`TITLE.BIN 0x38A00` 的完整头 `20 6f -lz5- csize=92257 usize=339264 namelen=0A "TITL_WK.DT"` 就是证据。
- 容器布局是 `[文件/块头][512 B BGR555 调色板]*N [LHA 条目]…`；`SEN/MRCTAIKI.DAT` 的 9 个块都是「自带调色板 + 一张 320×240」。
- 盘上字节 → 像素的闭环已验证：`TITLE.BIN` → `TITL_WK.DT` → 解压 → `0x12C00` 起 76,800 B，与运行时 VDP1 VRAM 的标题全屏精灵 **76,800/76,800 完全相同**；调色板 `TITLE.BIN 0x38000` 与 `CRAM[0x200:0x400]` 逐字节一致。
- 回写已验证 7 张：模块长度不变、槽位外 0 字节改动、重新解压像素与编辑结果一致、`Fits=yes`。
- **调色板通道顺序**：土星 CRAM 是 `0BBBBBGGGGGRRRRR`（红在低 5 位）。早期读反导致红蓝互换——金色标题字变红、晴天城市变灰、人物脸色发蓝；对着实机标题截图才发现。全量已按正确顺序重导。
- 标题 logo 在 `TITL_WK.DT` 的第 4 个窗口（`0x37000`，320×256，调色板 `0x38200`）；四张图同宽不同高（240/240/224/256），按 240 行切会把 logo 顶部切掉。
- **每个条目的调色板就在它正前方 512 字节**（`[32 B 描述头][512 B 调色板][LHA 条目]`，1,196/1,215 个容器成立）。立绘从 30 张扩到 142 张全靠这一条；原先的「调色板块必须平滑」检验只对按色相排序的色板有效，按使用频率排序的（如 `FACE044`）会被误拒。
- **`palette_score` 判不了窗口高度**：`TITL_WK.DT` 在 `y=0` 处，高度 240 到 64 得分全是 0.00；704 行那道边界两侧都是纯黑，逐行差分只有 13。——多窗口只能人工定位，这条已写进规范的「已否证判据」。
- **`.CB`/`.CS`/`.CSB` 不是整屏图**：`FM070A.CB` 解压 341,504 B 是图块池，按 320 宽切出来必然是横条纹；它们的调色板也不在 `entry-512`（`BBG043.CSB` 套用会变彩色雪花）。只有解压长度正好一个视口时才收。

完整字段定义、编辑约定与验收标准见[图片导出与回写规范](docs/image-export-spec.md)。

### 全量图片集合（不筛选，供人工挑选）

`tools/export-all-images.py` **不做任何质量筛选**：盘上 **5,370 条 LHA 资源全部**渲染成 PNG，
输出到独立的 `work/imageall/`，与 `work/imageori/` 的 312 张已验证图互不干扰。

| 项 | 值 |
| --- | --- |
| 主图 | 5,370 张（`<扩展名>/<源路径>/<条目>@<偏移>.png` + `-indexed.png` + `.palette.csv`） |
| 已定位窗口 | `windows/` 下 312 张，与 `imageori` 逐像素一致 |
| 预览拼图 | `previews/` 183 页，按扩展名分类 |
| 清单 | `work/imageall/manifests/image-all-manifest.csv`（5,370 行，记录全部渲染假设） |

**颜色规则**：全链路只用 `image_scan.word_to_rgb`（土星 CRAM `0BBBBBGGGGGRRRRR`，**红在低 5 位**）；
色板块必须 **bit15 全 0**、≥40 种颜色、且不落在任何压缩载荷内；候选位置同时取 512 对齐点
与 `entry.offset - 512`——容器有 32 B 描述头，色板常在 `0x20` 而非 `0x0`，只扫对齐点会让
颜色索引整体错 16 位。已验证的 311 条沿用原色板；找不到可信色板时用**中性灰度**，不猜颜色。
实测：`TITLE.BIN 0x38000` 与实机 `vdp2-cram.bin[0x200:0x400]` 逐字节一致，
5,366 份 `.palette.csv` 的 bit15 全 0，312/312 个已验证窗口逐像素一致。

清单里的 `Kind` / `PaletteSource` / `PaletteCandidates` / `StrideMode` **只作标注，不用于过滤**。
`.PT`/`.P1` 是索引表、`.CB`/`.CS`/`.CSB` 多为图块池，按 320 宽渲染成条纹属预期现象。

```powershell
python tools/export-all-images.py --jobs 8
python tools/make-previews.py --manifest work/imageall/manifests/image-all-manifest.csv --out work/imageall/previews
```

## 目录结构

| 目录 | 用途 |
| --- | --- |
| `rom/` | 自备原版 BIN/CUE（不入库） |
| `analysis/` | 一次性解包脚本与生成清单 |
| `tools/` | 可复用工具与公共模块（`saturn_iso.py`、`text_codec.py`、`font_codec.py`、`pac_codec.py`、`image_codec.py`、`saturn_cmp.py`、`container_codec.py`、`disc_map.py`） |
| `tools/debug/` | 逆向调试客户端：`ida_mcp_client.py`（IDA MCP stdio）、`ymir_rpc.py`（Ymir 命名管道 RPC） |
| `work/reverse/` | 可执行文件分析副本、IDA 反汇编 JSON、实机捕获报告（不入库） |
| `unpacked/japan/` | 从数据轨解出的 ISO 文件，保留原目录层级（不入库） |
| `work/extracted/` | 解包元数据、报告、字库后段待分析数据、VRAM 原始字节切片（不入库） |
| `work/fonts/original/` | 原版字模、字表、接触表（不入库） |
| `work/fonts/chinese/` | 后续中文字库与稳定字码分配（入库） |
| `work/imageori/` | 盘上解出的原图：`<类别>/<源路径>/<条目>.png` + `-indexed.png` + `.palette.csv`，清单在 `manifests/`（CSV 入库，PNG 不入库） |
| `work/imageall/` | 全量不筛选集合：全部 5,370 条 LHA 资源的 PNG + 清单 + 183 页预览拼图（不入库） |
| `work/imageedit/` | 人工修改后的图片，镜像 `imageori` 的相对路径（入库） |
| `work/build/` | 构建区（不入库）：`japan/` 回写模块、`release-staging/` 暂存树、`voice-subtitle-assets/` DRAM 资产、`final/` 成品镜像、`data/` 汇总表、`reports/` 校验报告、`previews/` 预览图、`archive/` 历史资料 |
| `work/decoded/` | LHA 条目解压缓存，可删（不入库） |
| `work/text/japan/` | 逐源原文脚本（不入库） |
| `work/text/catalog/` | `text-catalog.csv` 全局索引 + `japan/` 按资源原文与元数据 + 审计清单（不入库） |
| `work/translation/events/`、`work/translation/voice/` | **按资源的有效人工译文输入（入库）** |
| `work/translation/专用名词表.txt` | 去重后的有效名词表（入库）；重复词典、旧报告及噪声已清理 |
| `docs/` | 结构结论与操作文档 |
| `temp/` | 临时探测图与自测产物（不入库） |

`.gitignore` 采用白名单：只跟踪工具、文档与人工维护的译文/字码表/精灵参数表；镜像、解包数据、字体与构建产物一律本地保留。

## 已知限制与下一步

1. **字码映射已确定，不是阻塞项**：`SEN.BIN` `0x630E8` 起是 **1,377 项严格递增的大端 SJIS 码表**（`0x8140`–`0xE8F2`），第 N 项就是字库 slot N 的码位；已用 `0x8C79`（idx 512 = 「軽」）定位，并与接触表 idx 512–527、全盘文本逐项核对。`font-map.csv` 的 `char` 与 `font-code-template.csv` 的 `index/char/sjis` 已由 `tools/build-font-map.py` 从原盘生成，`check-assets.py` 每次全量回归。**旧版「映射未定、需反汇编 SH-2 或人工标注接触表」的结论已作废**，不要再按它规划工作。字模反写与镜像重建均已完成，剩余的是模拟器实机确认。
2. **回插长度**：脚本流紧凑且头部有绝对段偏移表，**不能随手改长度字段**。默认 `--mode slot` 固定槽位、零偏移漂移，变短用游戏原生全角空格 `0x8140` 补齐，超长行报 `overflow` 跳过；`--mode reflow` 用同文件其他行省下的字节支持真正变长，自动重定位头部 BE32 段表，但会移动文本区内记录起点，**需实机确认**。详见[文本回写规范](docs/text-writeback.md)。
3. **成对重复**：多组 `MAC*.DAT` 文本内容完全相同，翻译需批量同步。
4. **语音剧情**：原版无字幕，可见文本汉化与语音剧情处理是两件事，不要混做。同游戏英化项目已验证文本回插可行、字幕注入未成功。盘上复核：1,214 个 AIFF / 303 分钟语音；`SEN` 的 1,008 个过场脚本含 775 条语音指令、**文本记录 0 条**；`OPEN.BIN` / `LAST.BIN` / `LAST/*.D` 同样无文本——字幕在原版数据里根本不存在，不是汉化漏做。详见 [ROM 结构 §7](docs/rom-structure.md)。**加字幕的可行路径已定位**：复用 DarkSavior 的 CD→DRAM 加载器与 1M/4M 卡识别，数据轨尾部 150 个空闲扇区（300 KiB）放载荷，`SEN.BIN` 基址 `0x06002000`、语音构造 `0x0600FB5C` / `0x06003BEC`、字模绘制 `0x060049D2`，码表/索引表/字库/计数四个字面量各只有一处引用可整体重定向到 DRAM。方案、补丁字节与风险见[语音字幕 Hook 方案](docs/subtitle-hook.md)。
5. **空间**：剩余约 0.5 MiB。优先"复用原字位重绘"零扩容；不够再考虑加速卡 RAM 或腾挪非必需文件。
6. **图片导出 312 张，覆盖面止于「行优先整屏图」**：立绘 `.DA` 与背景/标题 `.DT` 可按 `entry-512` 取色板整屏导出，图块类只在解压长度正好等于一个视口时才收（规范见[图片导出与回写规范](docs/image-export-spec.md)）。**不在覆盖内**：`.CB`/`.CS`/`.CSB` 图块池（`FM070A.CB` 341,504 B）、`.PT`/`.P1` 索引表、动画帧序列。多图容器（`TITL_WK.DT` 的四张图）必须人工写 `analysis/image-layout.csv`——**不要用字节统计自动猜窗口偏移**，那条路已两次否证（判据失效原因见规范 §10.1）。仍有 5 条读错待人工核对（`FM140A.CB` 纯色块、`B1002`/`B1102`/`B1202` 文本偏蓝）。
7. **压缩算法已确认**：不是自研 codec，而是 LArc `-lz5-`（LHA 家族公开方法）。此前把 `-lz5-` 当作「压缩块签名」、把 `.PAC` 当作唯一容器、把官方 CMP/Huffman 当作候选，都属于误判，已在文档中更正。剩余未解的是 LHA 头 byte1 的非标准校验字段与载荷前 2 字节前缀的用途（回写时原样保留）。
8. **镜像只能原地覆盖，不能扩容**：数据轨剩约 0.5 MiB，且游戏按固定 FAD 读资源。`build-disc-image.py` 因此硬性要求「输出尺寸 == 原尺寸」，尺寸不符直接拒绝——不要为了塞内容去改 ISO 目录或搬家文件。
9. **字库"零余量"指编址槽用尽，不是空间用尽**：1,176 个中文字模占满汉字区 1,119 + 借用的 57 个前缀空闲槽（假名 161 个刻意不碰），全部落在 index 0–1376 内。码表（`SEN.BIN 0x630E8`）只有 1,377 项，第 1,378 项起是 `0x0000` 加另一张小表，**不是 SJIS**；而 `0x1769C`–`0x18FFC` 还有 232 个 28 B 全零块（物理上可排到 1,609 槽）**没有码位可指**。要扩容只能扩码表（需搬走表尾小表）或动假名槽，详见 [ROM 结构](docs/rom-structure.md#字库到底有几个槽1377不是-1536)。

建议的下一步只剩实机验证：`work/build/final/Marica-CN.cue` 直接拖进 Ymir/Yabause/Mednafen，
先看标题与开场对白的中文显示（字模是否贴合 16×14 格、全角空格补齐有没有露字），
再走一遍菜单与战斗；若某处仍显示日文，说明该资源不在本轮 32 个文件内，
按「提取 → 翻译 → 回写 → 重打包」补一轮即可，流程本身不需要改。

汉化补丁仅用于学习交流，版权归原厂商；发布时只提供补丁，不提供镜像。
