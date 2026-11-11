# 语音导出、识别与时间轴

**当前策略**：中文仍以韩文项目的语音表及最终修正为填写入口，见
[韩文资料整合](reference-integration.md)。2026-11-11 起另有一套**项目内本地 GPU ASR**
用于逐句核校听写稿与中文，见 [本地 GPU 语音识别与语音文本校对](voice-asr-proofreading.md)；
本页以下 CPU / 网站 ASR 内容保留为历史备用流程，所记机型与依赖版本已不代表当前环境。

2026-11-09 已找到并下载原编剧公开的日文初期剧本（13 个文本文件），
可用于识别后的上下文及专名校正。版本差异、文件位置与使用步骤见
[剧本文本参考](voice-text-sources.md)。参考稿没有语音编号，不能直接视为正式版听写稿。

## 原音导出

`python tools/export-voice-audio.py` 导出 `work/audio/wav/`，目录和文件名前缀保留
原资源路径，例如 `FLD/M00/FLD_M00_PCM0104.wav`。

2026-11-09 已导出并逐条读回验证：**1,214 段、18,188.0566 秒（5:03:08）、
802,155,302 B WAV**。输出单声道、16-bit PCM；8-bit 原样本逐个可恢复，
没有增益、降噪、有损压缩或重采样。所有原盘文件不变。

清单：`work/audio/manifest.csv`；时长/分组/最长片段：`work/audio/summary.json`。
4 条开头样本及以下两条异常资源，另外用 FFmpeg 解码后逐字节核对 PCM 一致：

- `FLD/M08/PCM5312.AIF`：完整声音后有 116 B 非标准尾数据，导出不将尾数据当作声音。
- `SEN/P02/PCM0224.AIF`：原率为 22254.5454 Hz，WAV 只能存整数率，因此取 22255 Hz，
  样本不变，约 21 秒音频的时长变化不足 0.5 ms。其它片段的整数采样率保持不变。

开头试样：`FLD/M00` 编号 0101、0102、0103、0104，分别约 2.681、6.606、
2.038、23.127 秒。同编号在其它目录可能为不同声音，必须保留完整 audio_id。

## 网站只输出 TXT 也能用

建议流程：网站识别**日语原文** → 校对日文与专名 → 本地强制对齐音频生成时间戳
→ 按中文句意翻译/分屏 → 接游戏字幕表。
不要先将网页识别稿翻译为中文再拿去和日语音频对齐。

[Stable-ts 官方文档](https://github.com/jianfch/stable-ts#alignment) 提供 `align(audio, text, language=...)`，
能把现成文本对齐到音频，再导出 SRT。其[当前对齐代码](https://github.com/jianfch/stable-ts/blob/main/stable_whisper/alignment.py)
对日语等不依靠空格分词的语言有单独处理，也支持 faster-whisper 后端。
这是可选的后续对齐方案，本项目尚未安装或跑通 Stable-ts；不能当作已经验收的工具。
对齐结果仍需抽听检查起止点，特别是漏字、重复句、专名错误及长停顿处。

网站原始结果放 `work/audio/asr-results/`，每条按 WAV 的完整前缀命名。
例如 `FLD_M00_PCM0104.txt`。可接受纯日文 TXT，不要求网站提供 SRT。

## 本地直接识别并生成时间戳

[faster-whisper 官方文档](https://github.com/SYSTRAN/faster-whisper) 支持 CPU INT8、
句段时间及 `word_timestamps=True`。当前机器为 Ryzen 5 PRO 3500U / Vega 8 / 约 8GB RAM，
原型选 CPU INT8，一次一个文件，4 线程。`small` 首次下载不畅，实际小样使用
已经完整缓存的多语言 `base`；尚未做完整质量/速度评估。
没有使用 AMD 显卡的 CUDA 路线。

工具 `tools/transcribe-voice-audio.py`：指定 `ja` + `transcribe`，生成未校对的
日文 TXT、带句段时间的 SRT、保留词时间/概率/分段原始结果的 JSON。
每个文件独立识别，不沿用上一文件的文本；短语音默认不开 VAD。
模型首次运行需下载，音频本身不上传。

```powershell
$ErrorActionPreference = 'Stop'
$asrRoot = Join-Path $env:LOCALAPPDATA 'Marica-CNTool-ASR'
uv venv --python 3.11 (Join-Path $asrRoot 'venv')
if ($LASTEXITCODE -ne 0) { throw '识别环境创建失败' }
uv pip install --python (Join-Path $asrRoot 'venv/Scripts/python.exe') -r requirements-asr.txt
if ($LASTEXITCODE -ne 0) { throw '识别依赖安装失败' }
& (Join-Path $asrRoot 'venv/Scripts/python.exe') tools/transcribe-voice-audio.py work/audio/wav/FLD/M00/FLD_M00_PCM0104.wav --model base --offline
if ($LASTEXITCODE -ne 0) { throw '识别失败' }
```

本机 D 盘导出音频后空间不足，实际识别环境与模型缓存已放在
`C:/Users/AMD/AppData/Local/Marica-CNTool-ASR/venv` 和同目录的 `models`；
已有环境可直接用该目录的 `Scripts/python.exe` 执行工具。
模型缓存默认也指向用户 LOCALAPPDATA，下次不会再把大模型下载到 D 盘工程内。

机器稿默认在 `work/audio/asr-draft/`，和网站稿/人工稿分开；工具拒绝覆盖已有稿件。
真实对白翻译与游戏回写只能消费校对后的字幕输入，不能直接把机器稿当成定稿。

## 已完成的小样与纯文本对齐

`FLD_M00_PCM0104.wav`（23.127 秒）在本机 CPU 上用 `base` / INT8 识别为
12 个句段，识别耗时 5.594 秒，不含模型下载与加载。结果在
`work/audio/asr-pilot-base/FLD_M00_PCM0104.{txt,srt,json}`。
这是**未校对的机器稿**，存在疑似错词，不能直接用于游戏翻译。

另新增 `tools/align-voice-transcript.py`：调用已固定版本的 CTranslate2/Whisper
对齐功能，接收现成日文 TXT，不重新识别文字，不需要再安装 PyTorch。
用上述 TXT 做接口小样，4.204 秒得到 102 个词/字符单元的起止时间和 5 个初步字幕段。
全部时间在音频范围内，拼回的文本与输入完全一致；这是流程验证，不是正确日文/时间轴的人工验收。
输出在 `work/audio/aligned/`。初步分段仍需要根据句意调整，不能当成游戏分屏定稿。

```powershell
$ErrorActionPreference = 'Stop'
$asrPython = Join-Path $env:LOCALAPPDATA 'Marica-CNTool-ASR/venv/Scripts/python.exe'
& $asrPython tools/align-voice-transcript.py work/audio/wav/FLD/M00/FLD_M00_PCM0104.wav work/audio/asr-results/FLD_M00_PCM0104.txt --model base --offline --output work/audio/aligned-reviewed-input
if ($LASTEXITCODE -ne 0) { throw '日文稿时间对齐失败' }
```

**当前直接对齐原型限单条音频 ≤30 秒且文本不超过一个模型窗口**，超限会明确报错，
不会截断音频或伪造末尾时间。更长的资源需接长音频分窗对齐或另行验证 Stable-ts。
`transcribe-voice-audio.py` 的直接识别流程本身没有这个 30 秒限制。
后续更准确的网站日文 TXT 仍可替换机器稿，重新做对齐；请保留完整资源文件名前缀。
