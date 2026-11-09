# 待汉化图片原图

共 94 个窗口，对照韩文化项目的实际绘制/回写范围筛选。

- `cinema/`：开头与结尾制作人员文字图，6 张。
- `face/`：报纸 1 张、结尾演职员表 7 张、现有人工改图对应原图 1 张。
- `supplemental/`：完整标题、第二标题、开头姓名牌、遗漏的制作表、存档提示、战斗 UI 和敌名，共 79 个窗口。
- `manifests/`：两份回写映射清单。
- `previews/`：普通图片的缩略预览，可由 `tools/make-previews.py` 重建。

普通图复制到 `work/imageedit/` 同路径后编辑；补充字图复制 `-indexed.png`，
保持索引模式和尺寸。补充图的灰度仅用于展示像素索引，不代表游戏实际配色。
旧的不完整标题裁切已清除，使用 `supplemental/TITLE.BIN/TITL_WK.DT-title-logo-complete-indexed.png`。

详细范围与命令见 [汉化工作目录](../../docs/localization-workspace.md)。
