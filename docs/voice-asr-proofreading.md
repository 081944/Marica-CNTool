# 本地 GPU 语音识别与语音文本校对

**状态（2026-11-11）**：项目内已落地一套可复现的本地 GPU 日文 ASR 工作台，
并用它把 `work/translation/voice/` 的 5,717 段台词逐句核过一遍。
本文只讲「日文听写稿对不对、中文有没有跟着错」；版面分行、字幕分页、
游戏文本译文语义另见 [版面校对](layout-proofreading.md) 与
[语义校对工作记录](semantic-proofreading.md)。旧的 CPU / 网站 ASR 备用流程仍记在
[语音导出、识别与时间轴](voice-asr.md)。

## 为什么要重做识别

上游韩文项目给的是**日文机器听写稿**（`japanese_asr_original`）和韩文参考，
不是原编剧的台词本。已登记的 `upstream_correction_note` 里就有
`稽古→ケイコ`、`成田→マリカ`、`アルカ→オルガ`、`総工姉妹→装甲姉妹` 一类误听，
说明中文若直接照听写稿翻译，会把错词带进成品。原编剧公开的
[初期剧本](voice-text-sources.md) 是散文体草稿、没有语音编号，只能作语义参考，
不能当听写定稿。2026-11-11 已把它与全库逐句对齐量化过：强匹配 25.3%、
逐字相同仅 6.2%，见 [作者剧本比对](author-script-matching.md)。
第 4、5 两轮据其改正 35 行（27 + 8），全部靠韩文参考 / ROM / 名词表二次印证，
只有剧本单方支持的 172 条实词差异一律没动。

因此本地 ASR 的定位是**第三方意见**，不是真理。最终判定链始终是：

```
实际 WAV 音频 + 上游 고침.tsv / 韩文参考 + ROM 日文原文
        ↓
      人工判定
        ↓
  只改 voice/*.txt 的 chinese 列
```

机器稿一律不自动写回。

## 环境与模型

本机 RTX 2070 / 8 GiB，驱动 610.88，无系统 CUDA Toolkit。选 Python 3.12.8
（机器默认 3.13/3.14 没有对应 Windows wheel），虚拟环境和模型都放在工程内、
由白名单仓库忽略：

| 路径 | 内容 |
| --- | --- |
| `work/asr/venv/` | 独立 Python 3.12 venv |
| `work/asr/models/kotoba-whisper-v2.0-faster/` | 主模型，约 1.5 GiB |
| `work/asr/models/faster-whisper-large-v3/` | 交叉复核模型，约 2.9 GiB |
| `work/asr/drafts/` | 每次识别的机器稿 JSON |
| `work/asr/proofread/` | 比对报告、复核队列 |
| `work/asr/review-audio/` | 按句导出的抽听 WAV 片段 |

主模型用 `kotoba-tech/kotoba-whisper-v2.0-faster`：完整 large-v3 编码器 +
2 层蒸馏解码器，日语专用，官方 15 秒分窗、`condition_on_previous_text=False`；
在日语听写基准上优于 large-v3，速度快得多。第二模型用
`Systran/faster-whisper-large-v3`，只在疑点句上做独立复核。

Windows 上 CUDA 12 / cuDNN 9 的 DLL 由 pip wheel 提供，不装系统 CUDA Toolkit；
`tools/asr-proofread.py` 在 import 之前把 `nvidia/cublas/bin`、`nvidia/cudnn/bin`、
`nvidia/cuda_nvrtc/bin` 加入 DLL 搜索路径。

复现命令：

```powershell
py -3.12 -m venv work/asr/venv
work/asr/venv/Scripts/python.exe -m pip install -r requirements-asr-gpu.txt
work/asr/venv/Scripts/python.exe tools/fetch-asr-model.py
work/asr/venv/Scripts/python.exe tools/fetch-asr-model.py --model Systran/faster-whisper-large-v3
```

### 两个必须避开的坑

1. **Kotoba v2.0 不能开 `word_timestamps=True`**。它是 2 层解码器，
   但 `config.json` 仍带 large-v3 的对齐头，faster-whisper 会去索引不存在的层，
   直接段错误。工作台全程 `word_timestamps=False`，只用句段级时间。
2. **整段 WAV 识别不能直接拿来逐句校对**。模型的自然分句和工作表的 cue 边界
   会漂移，试点 7 个文件里只有 36/64 句判为一致、29 句进了复核队列；
   改成逐 cue 窗口识别后是 59/64 一致、复核队列降到 6 句。
   整段模式只适合做粗筛，逐句证据必须用 cue 模式。

另外，cue 的 `end` 可能超过 WAV 实际时长（全库 87 段），
`BatchedInferencePipeline` 会因 `duration - duration_after_vad` 为负而断言失败。
工作台把所有窗口夹到真实时长、丢弃空窗口、超过 30 秒的 cue 切成多片。
这 87 段**不是数据缺陷**：`tools/assemble-voice-subtitles.py` 本来就会
`min(original['end'], duration)` 并打 `end_clipped` 标记，
`start`/`end` 属于上游不可改字段，改动会触发 `Changed source fields` 校验失败。

## 工作台

`tools/asr-proofread.py` 有五个动作，全部不修改 `work/translation/voice/*.txt`：

| 动作 | 作用 |
| --- | --- |
| `transcribe --mode whole` | 整段 WAV 识别，快速粗筛 |
| `transcribe --mode cue` | 按工作表 cue 窗口逐个识别，产出**逐句**证据 |
| `compare --runs A,B` | 与 `japanese_asr_original` 比对，产出复核队列 |
| `shortlist` | 内容感知地筛出值得第二模型复核的句子 |
| `clips --cue-filter F` | 把疑点句原样切出 WAV（默认前后各 0.35 秒）供抽听 |

cue 模式把 `clip_timestamps` 一次喂给 `BatchedInferencePipeline`，
每个 cue 恰好返回一段文本，文本被**锁在**该 cue 的时间窗内，
不需要再做「ASR 句段 → 台词句」的重叠分配，边界漂移消失。

```powershell
$py = 'work/asr/venv/Scripts/python.exe'
& $py tools/asr-proofread.py transcribe --run kotoba-all --model kotoba --mode cue --scope all --batch-size 16
& $py tools/asr-proofread.py compare --runs kotoba-all
# 内容感知筛出的疑点句，以及人工补入的专名句：
& $py tools/asr-proofread.py shortlist
#   -> shortlist.csv / shortlist-review.csv；人工补 13 行后另存 crosscheck.csv
& $py tools/asr-proofread.py transcribe --run largev3-crosscheck --model large-v3 `
      --mode cue --scope all --cue-filter work/asr/proofread/crosscheck.csv `
      --batch-size 8 --beam-size 3
& $py tools/asr-proofread.py compare --runs kotoba-all,largev3-crosscheck
# 证据互相矛盾的 4 句切出 WAV 供真人抽听：
& $py tools/asr-proofread.py clips --cue-filter work/asr/proofread/listening-queue.csv --pad 0.45
```

`shortlist` 不是单纯按相似度排序：单纯的低分会被 `え?`、`ん?`、`くそ`、`痛っ!`
这类单音节语气词淹没。它另外挑出长句低相似、上游订正行仍不一致、
**ASR 听到但工作表日文里没有的名词表专名**，以及**中文里缺了名词表专名**的句子。
最终 188 句 / 156 文件，人工补入 13 句重要专名后成 `crosscheck.csv`
（197 句 / 163 文件）。

`compare` 输出：

| 文件 | 内容 |
| --- | --- |
| `asr-comparison.csv` | 每句的日文听写稿／韩文参考／中文／两个模型识别文本／相似度／判定 |
| `review-candidates.csv` | 按优先级排序的复核队列 |
| `timing-anomalies.csv` | 超长 cue 与上游时间标记 |
| `file-triage.csv` | 按文件聚合的相似度，便于定位整段听写质量差的资源 |
| `summary.json` | 本次运行的模型、阈值、统计 |

判据：相似度 ≥ 0.80 记 `agree`，≥ 0.45 记 `partial`，否则 `differ`；
无识别文本记 `uncovered`。优先级 1 = 上游订正行但本地识别不一致，
2 = 两个模型彼此一致却不认同工作表，3 = 单模型不认同，
4 = 时间异常／无覆盖，5 = 局部措辞差异，6 = 名词表专名未出现在中文里（提示）。
**优先级不是自动改稿指令**，只是排队顺序。

## 从复核队列到中文改动

人工判读时按四类分流：

- **A 类｜工作表对、模型错**：如 `成田!`／`ケイコって返しが` 这种，
  两个模型都把 `ケイコ` 听成同音的 `稽古`，但韩文参考 `케이코`、
  上游订正记录和上下文都支持工作表。**不改中文**。
- **B 类｜工作表听写错、中文跟着错**：两个模型独立听到同一个词、
  韩文参考和上下文也支持，且现有中文按错词翻译。**改中文**。
- **C 类｜工作表对但中文译错**：模型 similarity 高，靠名词表专名、
  上下文和韩文参考发现中文语义偏差。**改中文**。
- **D 类｜证据互相矛盾**：机器稿与韩文参考都碎、或模型与韩文冲突。
  **不改**，导出 WAV 片段留待抽听。

改稿仍走 `tools/proofread_semantics.py apply`，决策文件为
`chain,key,new_text,reason`，`key` 是 `audio_id:source_row_id`；
它只写 `chinese` 列、保留 CRLF 与其他字段，并生成备份和 changelog。
改完必须跑 `check`（不新增汉字、控制标签不变）和
`tools/build-release.py` 全链路回归。

## 结果与回归

### 识别覆盖

| 阶段 | 范围 | 结果 |
| --- | --- | --- |
| 试点整段模式 | 7 文件 / 64 句 | `agree=36 differ=14 uncovered=7 partial=7`，复核队列 29 句 |
| 试点逐 cue 模式 | 7 文件 / 64 句 | `agree=59 partial=2 differ=3`，复核队列 6 句 |
| `kotoba-all` 全库逐 cue | 1,072 文件 / 5,717 句 / 17,740 秒音频 | 2,161 秒完成（8.2× 实时），`done=1072 skipped=0 failed=0` |
| `largev3-crosscheck` 疑点复核 | 197 句 / 163 文件 | 102 秒完成（39.3× 实时），`done=163 skipped=0 failed=0` |

`large-v3` 全量逐 cue 在试点只有 0.4× 实时（169 秒音频跑 405 秒），
不适合全库；`--cue-filter` 把它压到只跑疑点句才实用。

### 双模型比对（5,717 句）

| 指标 | 仅 `kotoba-all` | 加 `largev3-crosscheck` |
| --- | --- | --- |
| `agree` | 4,916 | **4,987** |
| `partial` | 484 | **449** |
| `differ` | 317 | **281** |
| 复核候选 | 864 | **796** |
| 时间异常行 | 51 | 51 |

第二模型只在疑点句上跑，却让 71 句从「不一致」升到「一致」、
候选队列减少 68 句——这些多数是 Kotoba 单独听错、而工作表本来就对的行。
**候选队列不是待改清单**：优先级 1／2 的 57 行里，绝大多数是上游已订正的
`成田→マリカ`、`アルカ→オルガ`、`総工姉妹→装甲姉妹` 一类，
中文在第 1 轮语义校对时已经改对，属 A 类（工作表听写错、中文没跟着错），不改。

### 第 3 轮落盘改动

从复核队列、名词表提示和 ROM 事件交叉比对中，确认了 10 组**跨链条专名漂移**：
ROM／名词表是一套写法，语音表中文是另一套。按用户「定名后同步所有既有出现」
的要求，用 `tools/proofread_semantics.py apply --tag asr-round3` 落盘：

| 决策文件 | 内容 | 行数 |
| --- | --- | --- |
| `analysis/semantic-proofread/round3-asr-term-decisions.csv` | 10 条全局替换，仅作用于 `voice` 链 | 35 次匹配 |
| `analysis/semantic-proofread/round3-asr-line-decisions.csv` | 7 条逐句改写（无法用安全子串替换的） | 7 |

合计 **40 行 / 32 份语音表**（changelog 42 条，其中 2 行被两条替换规则各记一次）：

- `阿露美 → 晴美`（3 行）：ROM 事件／名词表 `はるみ｜晴美`；
  `FLD_M01_PCM2313:00758` 两个模型都听到 `はるみ`，上游 `アルミ`／韩文 `아루미` 是同一误听链。
- `东道 → 东堂`（10 行）：ROM `東堂かなめ｜东堂卡娜美`、`東堂家｜东堂家`；
  上游订正注记已核定 «東堂カナメ»。
- `影文 → 影踏`（4 行）：`カゲフミ` 同音异字；ROM 事件与另外 4 行语音都用 `影踏`。
- `数据室 → 资料室`（6 行）、`品川帝国酒店 → 品川帝国饭店`（2 行）、
  `武藏野Rise → 武藏野莱斯`（2 行）、`真实联赛作战 → 真实同盟作战`（1 行）：
  均为 ROM 事件／名词表已定名、语音表单独漂移。
- `魔导小队／康斯 → 杀人小队／混沌`（3 行）＋ `混沌小队登场 → 杀人小队混沌`（1 行）：
  ROM 固定标签 `マーダーチーム・カオス｜杀人小队·混沌`、韩文 `머더 팀 카오스`；
  上游把 `マーダー` 听成 `モード`／`魔導`、`カオス` 听成 `カウンス`。
- `ファクト期間` 两行的中文补回「机关」：韩文 `팩트 기관`、名词表
  `ファクト機関｜法克特机关`；同一句在 `FLD_M08_PCM5404:04512` 本来就是「法克特机关！」。
- `为守 → 替阿守`（2 行）＋ 4 行裸「守」补成「阿守」：名词表 `マモル｜阿守`、
  ROM 事件 `マモル「…」｜阿守「…」`；顺便消除「为守」被读成「为了守护」的歧义。

**刻意不改**（避免把语境译当成错误统一）：
`工場跡` 固定槽位「旧工厂」对对话「工厂旧址」（已登记例外）、
`ファクト機関` 在长句里的简称「法克特」、`丢弃／扔`、`老板`（`マスター` 作动词）、
`破坏炮` 系列技能名、`捨てる`、以及 51 行 `timing_review_required`。
`status` 列 5,717 行仍是 `needs_chinese_translation`，**不能当进度元数据**。

### 抽听队列

4 句机器证据互相矛盾、或短到无法可靠判读的句子，已用 `clips` 切出
`work/asr/review-audio/`（前后各 0.45 秒），索引见 `index.csv`：

| 句 | 矛盾点 | 本次判定 |
| --- | --- | --- |
| `FLD_M01_PCM2304:00678` | Kotoba 听 `ほらあるね`、large-v3 无提示时 `ほら あれに`、带人名提示时 `ほら、はるみ` | 依韩文人名与同场景另两行，取「晴美」；仍建议真人听 |
| `FLD_M02_PCM4604:01422` | 两模型分别听 `盲導チームカウス`／`モードチームカオス!` | 依韩文与 ROM 定名取「杀人小队混沌」 |
| `FLD_M05_PCM3604:03406` | 1 秒碎片，Kotoba 听 `カズ`、large-v3 听 `カウンス` | 依韩文 `카오스…` 与上一句取「混沌……」 |
| `FLD_M09_PCM6307:04713` | 无提示时两模型都听 `モードチームカウンス`（与工作表一致），但 ROM 只有 `マーダーチーム・カオス` | 按 ROM 定名取「杀人小队混沌」；**这条最需要真人复核** |

做过一次「提示偏置对照」：先在 `initial_prompt` 里写入 `はるみ`／
`マーダーチーム・カオス` 再识别，模型果然跟着提示走；去掉提示重跑后
`04713` 回到 `モードチームカウンス`。因此**带专名提示的识别结果不能当独立证据**，
本文的决策仍以 ROM／韩文／上游订正为主，ASR 只作旁证。

### 回归

```bash
python tools/proofread_semantics.py check
python tools/build-release.py
```

- `check`：`chars baseline=2117 current=2106 added=0 removed=11`；
  控制标签问题 **0** / 槽位告警 **0**。字库集合与第 2 轮完全一致，**无需重造字**。
- `build-release.py` 退出码 **0**：81 文件 / 4,690 扇区回写，
  2,507 行清单、1,377 字模、5,316 条中文译文从成片回读一致，坏扇区 0；
  两套 SH-2 传输／渲染测试 OK；EDC/ECC 全通过。
- DRAM 载荷 **275,854 B**（LBA 273234 + 135 扇区），
  较第 2 轮 +6 B，距 300 KiB 上限尚余 31,346 B。
- 成片 `work/build/final/Marica-CN.bin` SHA256
  `48cb2c6f6d24dfdada80b1950b1bad1c312139c2492b2ff5afdde4278fcc44c7`。
- 决策与备份：`analysis/semantic-proofread/round3-asr-*.csv`、
  `work/build/proofread-semantics/changelog-asr-round3.csv`、
  `work/build/proofread-semantics/backup/asr-round3/`。

## 已知限制

- Kotoba 与 large-v3 都是通用日语模型，对游戏里的造词、人名、故意含混的
  台词会稳定地犯同一个错（同音词尤其明显）。两个模型一致 ≠ 一定正确。
- **`initial_prompt` 会带来确认偏置**：把候选专名写进提示，模型就会「听」到它。
  若要用提示辅助断句，必须再用无提示的中性配置跑一遍作对照，否则等于自己证明自己。
- 韩文参考本身也源自上游机器听写，不能当作独立原文。
- 本工作台只回答「听写稿／中文对不对」，不回答字幕分屏好不好看。
- 51 行 `timing_review_required` 与 4 句抽听队列仍需真人听辨；机器不能替代最终判定。
- `work/asr/` 全部是本地忽略目录；换机器重跑需要重新下载模型。
- 8 GiB 显存被桌面程序占用一部分时，`--batch-size 16` 仍可跑通，
  但更稳妥用 8；large-v3 全量逐句识别约 0.4× 实时，只适合疑点复核。
- `--cue-filter` 生成的 cue 稿仍列出被选中音频文件的**全部**工作表行
  （未选中行 `asr_text` 为空），`compare` 会忽略空文本；日志里的 `asr_cues`
  只统计真正送进识别窗口的 cue，不要拿它和 5,717 直接比。
