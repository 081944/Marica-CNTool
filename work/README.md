# 汉化素材入口

- `translation/events/`：游戏文本，修改每行最后的中文列。
- `translation/voice/`：语音字幕，填写 `chinese` 列；日文和韩文来源列用于核对。
- `translation/专用名词表.txt`：466 条独立术语；重复句群和译文字典已清理。
- `imageori/`：筛选后的 94 个图片窗口及回写清单。
- `imageedit/`：中文图片；镜像 `imageori` 的相对路径。
- `audio/`：核听原音、上游参考表和带时间的字幕来源。
- `text/catalog/`、`fonts/`：提取/回写需要的索引和字库。
- `build/`：构建区。`japan/` 回写模块、`release-staging/` 暂存树、`voice-subtitle-assets/` DRAM 资产、`final/` 成品镜像、`data/` 汇总表、`reports/` 校验报告、`previews/` 预览图、`archive/` 历史资料。

完整图片范围、韩文项目对照、清理与重建命令见 [汉化工作目录](../docs/localization-workspace.md)。
