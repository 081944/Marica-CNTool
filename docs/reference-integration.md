# 韩文项目资料整合（2026-11-09）

同日后续整理：人工语音工作台仅保留有效台词，共1,072份、5,717段，
142份整份停用文件及190条停用行已删除；原始1,214个音频的完整参考仍保留在只读来源中。
游戏文本编辑区去掉4个噪声占位后为5,316条，索引仍保留5,320个历史编号。
重复句群和译文字典不再作为人工入口，详见 [当前翻译目录](../work/translation/README.md)。

参考仓库：[hospi0/marica-kr-patch](https://github.com/hospi0/marica-kr-patch)，
固定提交 `7e2a849eeaca3c380553f50dd91b10d12afc7783`。
本地只读来源及逐文件摘要在 `work/audio/reference/hospi0-marica-kr/manifest.json`。
未运行对方构建或打包脚本；本次未重建 BIN/CUE。

## 语音表：已作为全局底稿采用

- 23 份日语识别表覆盖全部 1,214 个原盘音频，共 5,907 段。
- 采用韩文翻译表，并按 `data/고침.tsv` 的实际加载规则应用修正：同一编号最后一条生效，
  空修正同样生效。共有 273 个语音编号被修正表覆盖，不能只读取原始日文 ASR 列。
- 最终 5,717 段进入中文翻译工作台；190 段依上游最终表停用。
  原始日文列仍保留，仅作辅助参考；校订理由也随表保存。
- 51 条有效段的原始时间戳超过音频长度，保留问题标记；汇总已填中文时只裁剪末尾，
  不因此启动全量识别。未核听的短喊声不宣称为“无对白”。

实际编辑：`work/translation/voice/<完整 audio_id>.txt`，UTF-8 TSV，
与原有文本一样按资源拆分。填写 `chinese` 列，其余来源列保留。
原始表、修正表和规范化只读 JSON 在 `work/audio/`，不覆盖人工中文。

```powershell
$ErrorActionPreference = 'Stop'
python tools/audit-voice-reference.py
python tools/import-voice-reference.py
python tools/assemble-voice-subtitles.py
```

首两步用于重建参考底稿/创建缺少的工作台，不覆盖现有 `.txt`。
最后一步校验来源编号、台词参考和时间，输出 `work/build/data/voice-subtitles.json`。
未翻译的段落不生成中文字幕，不能将空结果标为完成。当前未连接运行时 DRAM 字幕表。

## 原盘文本漏项：已补入提取及回写链

已补入 1,155 个固定文本槽：

| 来源 | 新增槽 |
| --- | ---: |
| SEN/SEN_DATA.DAT 后部敌名、物品名、说明等表 | 1,019 |
| TITLE.BIN 系统菜单、地点、声音设置等 | 116 |
| SEN.BIN 提示及三个固定宽度默认角色名 | 20 |

`analysis/text-supplement-layout.csv` 冻结经过原盘字节核对的范围和原文，
之后提取不依赖网络或韩文仓库存在。`tools/supplemental_text.py` 每次核验源字节。
新增记录类型为 `fixed_text`，按原始字节槽回写，保持控制符、指针和后续偏移。

目录从 4,165 条扩充为 5,320 条；全部旧编号及已有 4,161 条中文保留。
新增译文模板在原有 `work/translation/events/`：两个 BIN 资源新建工作台，
SEN_DATA 在原文件末尾追加。新增 1,155 条仍待中文翻译。

```powershell
$ErrorActionPreference = 'Stop'
python tools/extract-text.py --preserve-ids
python tools/build-translation-catalog.py
python tools/assemble-translations.py
```

`import-text.py` 已支持源字节验证后的 `fixed_text` 固定槽；不把后部图形二进制全盘
扫描为文本。新文本仍使用原有字库需求统计和翻译汇总工具。

## 缺失字图：79 个窗口已导出，有对应回写工具

| 类型 | 数量 |
| --- | ---: |
| 战斗敌名原始 72×16 4bpp 图条 | 52 |
| CMD_DATA.DAT 战斗菜单、主角名、能力/道具分类字图 | 19 |
| 开头角色介绍姓名牌 | 4 |
| 备份 RAM 提示整幅字图平面 | 1 |
| 原标题完整区域、第二标题、遗漏的 OP_02 演职员图 | 3 |

输出使用现有 `imageori` / `imageedit` 镜像目录，补充清单单列为
`work/imageori/manifests/supplemental-image-manifest.csv`。
所有像素窗口都来自原盘，8bpp/4bpp 和原始/压缩两种存储均有明确记录。
这些补充图的调色板是**索引预览**，尚未验证为运行时 CRAM 真彩；编辑保留 P 模式、
尺寸和调色板，直接保持颜色索引，不根据灰度猜游戏颜色。

```powershell
$ErrorActionPreference = 'Stop'
python tools/supplemental-images.py export
# 把需要编辑的 -indexed.png 从 imageori 同路径复制到 imageedit，保留 P 模式后修改。
python tools/supplemental-images.py import
```

回写读取已有 `work/build/japan/` 模块作为基底，因此保留先前文字/字库改动；
压缩内容保持槽位长度，超过原压缩预算会报错；解压读回必须一致。
补充图不混入旧的自动扫描清单，避免未知调色板被误报为“自动识别成功”。
原 `import-images.py` 的 4bpp 验证也已修正：比较压缩前的打包字节，而非解包像素。
通用改图校验器已识别补充清单；构建流程按“文本 → 普通图片 → 补充图片 → 字库”
串联，图片回写保留已存在模块的译文，避免后一步覆盖前一步。

## 字库副本漏项：已修复

已由原盘确认 `TITLE.BIN@0x68800` 与 `SEN_DATA.DAT@0xE000` 的 38,556 字节
字库完全一致；TITLE 的码表也与 SEN 程序相同。
默认 `import-font.py` 现在同步写两个副本，保留各自窗口外字节。
本地工作模块已写入，成品镜像没有更新。

## 收尾验证与现有待办

原资产统一检查通过；新增翻译模板汇总通过，旧中文无丢失。
在临时目录验证了三个来源的固定槽回写、原始 4bpp 和压缩 8bpp 字图回写，
以及已有模块改动在图片回写后仍被保留。未运行发布/镜像构建。

关闭字幕的构建分支已修复：先还原 SEN.BIN、再回写文本，不再事后删除整个程序及其译文。

已有改图 `work/imageedit/face/FLD/FACE/FACE081.DAT/S50_01T.png` 仍不通过原调色板限制：
36,547 像素需吸附，最大颜色距离 164（阈值 45）。本次没有修改这张既有人工图片。
此项会阻止包含该改图的后续构建校验，需要另行处理；不是本次补充图的格式问题。
新增的文本及语音中文列、79 个字图的中文绘制仍待填写/制作，不宣称已完成翻译。
