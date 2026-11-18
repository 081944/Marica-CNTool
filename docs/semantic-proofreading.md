# 语义校对（上下文连贯与误译）工作记录

**状态（2026-11-11）**：第 1、2 轮语义校对已落盘并通过全链路回归。
本文只描述「译文对不对、上下文通不通」；菜单对齐、对白分行、字幕分页、硬切页属于
[版面校对](layout-proofreading.md)，两件事不要混做。

## 1. 目标与编辑边界

用户反馈的问题是中文译文仍有「语境不通、甚至翻错」，并授权：

- 名词表未定项由校对过程即时定名，**不逐项请示**；
- 一旦定名，**全库此前出现过的旧译法必须同步替换**；
- 允许音频核校。

只改两处人工入口，其余一律视为生成物：

| 链 | 唯一可改字段 | 格式 |
| --- | --- | --- |
| 游戏文本 | `work/translation/events/*.txt` 最后一个 `" | "` 之后的中文 | `[0000] @0x… len=… kind=… \| 原文 \| 译文`，CRLF |
| 语音字幕 | `work/translation/voice/*.txt` 的 `chinese` 列 | 9 列 UTF-8 TSV，CRLF |

`work/build/data/translations.csv`、`voice-subtitles.json`、`text-writeback.csv`、
字库码表和镜像一律由工具重建，禁止手改。

## 2. 证据优先级

| 链 | 一手证据 | 辅助证据 | 不能作为定论 |
| --- | --- | --- | --- |
| 游戏文本 | ROM 抽取的日文原文 + 同一句群/场景的上下文 | `work/translation/专用名词表.txt`、`analysis/translation-sentence-groups.csv`、菜单技能表 | 孤立一行的中文现状、机器直译 |
| 语音字幕 | 实际 WAV 音频 + 上游 `data/고침.tsv` 最终订正表 | 韩文语音表、`upstream_correction_note`、ROM 同场景文本 | `japanese_asr_original`（ASR 误听率高）、原始编剧脚本（未经音频核对） |

`japanese_asr_original` 只作线索。第一轮修掉的 `稽古／成田／アルカ／総工姉妹／従人／ライト板／人口対応／軽傷`
等，全部是 ASR 误听，靠韩文表与订正注记反查回来。

**校对单位**不是单行，而是 `analysis/translation-sentence-groups.csv` 的句群
（2,577 组：quote 1,133 / single 633 / literal 362 / narration 344 / ui_label 86 / choice_group 19）。
日文大量是跨行续句，逐行比对必然误判。语音按整份 PCM 为单位通读。

## 3. 工作台

`tools/proofread_semantics.py` 四个子命令，前三个只读：

```bash
python tools/proofread_semantics.py scan     # 基线 + 预筛 + 场景包
python tools/proofread_semantics.py check    # 字符集 / 控制标签 / 槽位
python tools/proofread_semantics.py pack --scene M00
python tools/proofread_semantics.py apply --tag round2 \
  --replace-decisions analysis/semantic-proofread/round2-term-decisions.csv \
  --line-decisions   analysis/semantic-proofread/round2-line-decisions.csv
```

`scan` 产出（均在 `work/build/proofread-semantics/`）：

- `baseline-sha256.json`：1,101 份工作表/名词表/句群文件的哈希基线；
- `char-baseline.json`：**2,117 个**已用中文字的字表；
- `duplicate-divergence.csv`、`asr-corrections.csv`（95 行）、`glossary-pending.csv`、`scene-map.csv`；
- `context-packs/*.txt`：15 个 Mxx 场景包，按「日文｜韩文｜中文｜key」并列，供整段通读。

`check` 的硬约束：

- 相对基线**不得新增汉字**（字库码表/字模槽是快照，新字要重做字库）；
- `#N` 控制标签按**资源文件**聚合比对，而不是逐行——`#1…#0` 强调可在一个句群内跨行移动；
- `fixed_text` / `ui_label` 超槽只报 warning，标签不符是硬错误。

`apply` 只吃显式决策 CSV：先做全局替换、再套精确行决策（精确决策优先），
改前把被碰文件备份到 `backup/<tag>/`，保留 CRLF、列序和所有非目标字段，写
`changelog.csv` 与 `changelog-<tag>.csv`。`--tag` 是第 2 轮补的，避免第二轮备份覆盖
第一轮改动前的状态。

## 4. 决策文件

全部落在 `analysis/semantic-proofread/`，可审计、可回滚：

| 文件 | 内容 |
| --- | --- |
| `round1-term-decisions.csv` | 13 条全局术语替换 |
| `round1-line-decisions.csv` | 81 条精确行决策（57 条人工 + 24 条由「赛琪」定名派生） |
| `round2-term-decisions.csv` | 2 条全局替换（`ＣＤ店→唱片店`、`商务饭店→商务酒店`，共 7 行） |
| `round2-line-decisions.csv` | 109 条精确行决策 |
| `round2-context-exceptions.csv` | 明令**不得**强制统一的语境分歧 |
| `round2-audio-review.csv` | 95 条 ASR 订正行的 WAV 存在性、时长与判读结论 |

`work/build/proofread-semantics/changelog-round1.csv`（141 行）与
`changelog-round2.csv`（114 行）是逐行前后对照。

## 5. 第 1 轮：ASR 误听订正与术语全局统一

**141 行 / 107 份文件**（voice 134 行、events 7 行）。

- 13 条全局替换：`总工姐妹→装甲姐妹`、`阿尔卡→奥尔加`、`马尼托德→玛尼托特`、
  `风间新岛→加妻新岛`、`西真米→西马込`、`鹿野目→卡娜美`、
  `兽神/重阵/随从→兽人`、`明小姐→明`、`面包车→厢型车`、`瞬移→传送`、`工作员→特工`。
- 逐行修 ASR 误听，例如 `FLD_M00_PCM0108:00040/00041`「练功」→「惠子」、
  `FLD_M00_PCM0603:00344/00345`「成田」→「玛丽卡／玛丽卡姐姐」。
- `サイキ` 定名为**赛琪**（与 `プシュケイ`／`サイ` 的词源呼应），
  普通日文「超能力者」仍译「超能力者」；`サイキトライアングル／サイキエンド`
  作为系统词保留「超能三角／超能终结」。`TITLE.BIN.txt` 两个章节名同步改为
  「赛琪的宿命」「战斗·三名赛琪」。
- 名词表 `待定` 94 → 91。

**结果**：新增汉字 0；控制标签问题 0；`build-release.py` 全链路通过。

## 6. 第 2 轮：重复资源对齐与术语收口

**114 行 / 9 份文件**，全部是游戏文本。

1. **M00 重复资源**：`FLD_M00_MAC000.DAT.txt` 与 `FLD_M00_MAC001.DAT.txt`
   有 164 个共同 local id，日文 164/164 完全一致，但中文曾有 **93 行分叉**。
   全库同日文投票显示 30 行有明确多数、且全部落在 MAC001 一侧（3–15 : 1），
   63 行为 1:1 平票 → 判定 **MAC001 为规范副本，MAC000 是漂移副本**。
   `0007`、`0043`、`0044`、`0045` 按语义与句群做了质量覆写
   （如 `0007` 补出「那可是晚饭的#1牛肉#0！！」，承接 0006「牛肉被抢走」）。
   对齐后 **164/164 中文一致，分叉 0**。
2. **技能名以菜单为准**：`SEN_SEN_DATA.DAT.txt` 技能列表是权威菜单名，
   合体提示行中 `ＰＫ爆弹／ＰＫ暴风雪／ＰＫ碎击／ＰＫ破坏炮／ＴＰ击打／ＰＫ治疗`
   分别对齐 `ＰＫ炸弹／ＰＫ暴雪／ＰＫ粉碎／ＰＫ破坏弹／ＴＰ重击／ＰＫ治愈`；
   `ＴＰ破坏炮`（`ＴＰバスター`）是另一个技能，保留。
3. **SEN / TITLE 场所与道具名统一**：`父亲职场→爸爸单位`、`ＣＤ店→唱片店`、
   `商务饭店→商务酒店`、`修女的布行仓库→修女布商仓库`、`定食店→套餐店`、
   `加莉娜的笛子→加莉娜之笛`，`SEN.BIN.txt:0005` 系统消息统一。
   替换后复查正文其余出现处，补做 2 条全局替换（7 行）完成「历史出现同步」。
4. **名词表收口**：余下 91 条 `待定` 全部结案 → **0 条待定**；
   片假名通用词／拟声／ASR 碎片不硬设专名，标 `（语境译）` 共 12 条。
   CRLF 与 466 条条目数保持不变。

**结果**：

| 指标 | 第 1 轮后 | 第 2 轮后 |
| --- | --- | --- |
| M00 MAC000/MAC001 中文分叉 | 93 | **0**（164/164 一致） |
| 全库「同日文多中文」组数 | 105（涉 523 行） | **7**（涉 236 行，全部为下节登记的分歧） |
| SEN / TITLE 跨系统分叉 | 8 | **2**（`いいえ`、`ＯＦＦ`，两套 UI 各自自洽） |
| 已用汉字 / 新增汉字 | 2,109 / 0 | **2,106 / 0** |
| 控制标签问题 / 槽位告警 | 0 / 0 | **0 / 0** |

两轮合计 **252 个不重复行、114 份文件**（第 1 轮 107 份、第 2 轮 9 份，
`SEN_SEN_DATA.DAT.txt`、`TITLE.BIN.txt` 两轮都动过）。

## 7. 刻意保留的语境分歧

见 `analysis/semantic-proofread/round2-context-exceptions.csv`。这些「同日文不同中文」是**正确**的，
后续自动去重不得强行合并：

| 日文 | 保留 | 理由 |
| --- | --- | --- |
| `入っていた` | `放着#1…#0` / `就在里面`（45 种，205 行） | 承接上一行道具名，统一会破坏物品名 |
| `手に入れた` / `手に入れた！！` | 随获得道具名变化 | 同上 |
| `　　　　　お使いください」` | M0B「里侧的房间吧」/ M08「请自行使用」 | 前后文不同导致重排 |
| `会社員「ここは今` | 「这儿好像」/「这儿正在施工，」 | M0A 两份资源后接句不同 |
| `いいえ` | SEN「不是」/ TITLE「否」 | 两套确认框用词体系各自自洽 |
| `ＯＦＦ` | SEN「ＯＦＦ」/ TITLE「关闭」 | SEN 与 `Ｏ　Ｎ`／单声道／立体声并列，保留字面开关 |
| `工場跡` | 6 字节固定槽位「旧工厂」/ 对话「工厂旧址」 | 「工厂旧址」8 字节会溢出槽位 |

> 注意：`analysis/translation-context-exceptions.csv` 是 `work/translation/context-exceptions.txt`
> 的**生成物**，由 `clean-translation-workspace.py` 严格比对 schema（`catalog_id,reason`），
> 不要往里追加语义校对的分歧记录。语义例外单独放在
> `analysis/semantic-proofread/round2-context-exceptions.csv`。

## 8. 音频核校

用户已授权回听。本轮做的是**可复核的音频证据核校**，而非重新跑 ASR：

- 95 条 `upstream_correction_note` 行覆盖 **84 个唯一音频 ID，WAV 缺失 0**；
- 逐条比对 WAV 实际时长与 cue 的 `start/end`，结论写入 `round2-audio-review.csv`；
- 34 条首轮未改的订正行按韩文表/上下文复核，多数判为 `confirmed_ok`；
  例：`FLD_M08_PCM5610:04572` 看似漏了「信长」，但紧接的 `04573` 就是「信长！」，无需改中文；
- 唯一异常：`FLD_M01_PCM1210:00550` cue `4.66–11.06`，而
  `work/audio/wav/FLD/M01/FLD_M01_PCM1210.wav` 只有 **9.45 s**（22,050 Hz / 单声道）；
  来源 JSON 分段同样是 `4.66–11.06`，属**上游时间轴/素材不一致**，不是中文译文问题，
  已登记，未擅自改时间轴。

**当时的限制，需如实说明**：第 1、2 轮时本机未安装 `faster-whisper` / `torch`、
也没有缓存 `large-v3`，所以没有重新识别音频、也没有做真人逐句听辨；
订正依据是一手 WAV 存在性与时长、上游 `고침.tsv` 订正表、韩文语音表和 ROM 同场景文本。
**这一限制已在后续解除**：2026-11-11 另建了项目内本地 GPU ASR 工作台，
把 5,717 句逐 cue 识别并做了第 3 轮专名统一，见
[本地 GPU 语音识别与语音文本校对](voice-asr-proofreading.md)；
本文第 1—9 节记录的是第 1、2 轮当时的口径与结果，第 3 轮改动不在本节统计内。
之后又用原编剧 1995 年初期剧本做了第 4、5 轮（27 + 8 = 35 行），
方法与限制见 [作者剧本比对](author-script-matching.md)，同样不计入本节统计。
语音工作台另有 **51 行 `timing_review_required=True`**，建议后续由真人听一遍再定；
`status` 列全 5,717 行仍是 `needs_chinese_translation`（中文已填满），
**该列不可当作进度元数据**。

## 9. 回归与验收

```bash
python tools/proofread_semantics.py check
python tools/build-release.py
```

`build-release.py` 会依次跑：改图校验 → 图像编解码回归 → `assemble-translations.py`
→ `assemble-voice-subtitles.py` → 字模计划/中文字库 → `build-voice-subtitle-assets.py`
→ `import-complete-text.py` → 图像回写 → 共享 DRAM 运行时与 hook → 引导传输
→ SH-2 传输/渲染测试 → 原始资产审计 → `build-disc-image.py`
→ `verify-disc-build.py` 成片回读。

第 2 轮后结果（退出码 0）：

- `check`：`chars baseline=2117 current=2106 added=0 removed=11`；
  控制标签问题 0 / 槽位告警 0。未新增汉字，**无需重做字库**；
  11 个汉字因改译不再使用，保留字模不影响镜像。
- DRAM 载荷 **275,848 B**（LBA 273234 + 135 扇区），距 300 KiB 上限余 31,352 B。
- 81 个文件 / 4,690 扇区回写，2,507 行清单、1,377 字模、5,316 条中文译文
  从成片镜像回读一致，坏扇区 0；两套 SH-2 测试 OK。
- 成品：`work/build/final/Marica-CN.bin`（644,763,168 B，2 轨）
  SHA256 `d314369e7c17a5adf2801ae5ac502667e55ceffb74b37ef12fb0c0d44675482d`。

## 10. 已知残留与后续建议

1. 51 行语音时间轴待真人回听；`FLD_M01_PCM1210:00550` 上游时间轴越界需单独裁定。
2. 语音 `status` 列语义失效，建议清洗为真实进度，或明确弃用。
3. 12 条 `（语境译）` 名词表项按上下文处理，不设单一专名，勿再自动统一。
4. 版面校对 [round1](layout-proofreading.md) 尚有 130 项（dangling_tail 63 /
   hard_page_cut 33 / line_imbalance 22 等），需按 `unit_id` 与语义决策合并后再做第 2 轮版面；
   本轮改了 114 行文本长度，版面数据应重跑。
5. `FLD_M02_MAC008/009:0064-0065`「你也是来这家／唱片店买ＣＤ的？」这类跨行续句，
   单行看像误译，按句群通读是正确的，勿按单行规则改。
6. 若要重跑本地 ASR，先装 `requirements-asr.txt` 并缓存 `large-v3`。
