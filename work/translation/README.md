# 翻译内容

这里只保留有效正文和统一用语所需的名词表。

| 位置 | 用途 | 2026-11-09 整理时状态 |
| --- | --- | --- |
| `events/` | 游戏文本；只修改每行最后一个 `\|` 后的中文 | 27 份资源，4,161 条已译、1,155 条待译 |
| `voice/` | 语音字幕；填写 TSV 的 `chinese` 列 | 1,072 份文件，5,717 段待译 |
| `专用名词表.txt` | 统一人名、地名及术语 | 466 条独立词条，372 条已定名、94 条待定 |

游戏文本保留原编号、偏移和控制符；语音保留来源编号、时间及日文/韩文校对参考。
已完成的译文与待译空栏放在同一资源文件中，便于对照上下文和直接回写。

重复的 `units/`、`译文字典.txt` 已核对无独有译文后删除。
句群分组和上下文例外仅作为机器元数据保存在 `analysis/translation-*.csv`；
汇总时从 `events/` 生成句群数据，不再维护第二份中文正文。
4 条图形噪声、190 段上游停用记录及142份整份停用的语音文件已移出编辑区，
它们的原始来源与排除依据仍在只读索引中。

检查和汇总：

```powershell
$ErrorActionPreference = 'Stop'
python tools/assemble-translations.py
python tools/assemble-voice-subtitles.py
```

在项目根目录执行。输出到 `work/build/`；源文本和回写索引见 `work/text/catalog/`，
完整整理说明见 [汉化工作目录](../../docs/localization-workspace.md)。
