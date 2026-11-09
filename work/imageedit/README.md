# 人工图片编辑区

边缘复核发现的字体／灰阶、预览配色及压缩问题已修复，83 张生成稿已更新。
旧稿保留在 `work/build/image-edge-fix-backup/`。具体修复及检查见 `docs/image-edge-audit.md`。
尚未进行本轮游戏内验收，不把文件校验代替实际场景与配色检查。

2026-11-10：已按韩文化的资源布局生成 83 个中文索引字图，放在本目录对应原图的路径。
包括战斗 UI 19 个、敌名 52 个、开场姓名牌 4 个、RAM 提示平面 1 个、
两处标题 2 个和开场演职员表 5 个。演职员表保留原版官方人名像素，只替换职位文字。
用户已删除的旧测试图不再生成。

查看效果请打开 `work/build/image-localization/` 下的原图／中文对照 PNG；
索引 PNG 现已使用按类别的参考显示配色；部分动态调色板仍是近似预览，
不能作为已经采集游戏内 CRAM 的依据。
后续已按用户要求打包测试镜像：`work/build/test-images-20261110/Marica-CN.cue`。
83 个窗口均已从成品 BIN 独立解压核对；实际游戏内颜色与观感尚未验收。

生成工具：`python tools/localize-image-text.py`。
仅刷新上次生成且未被人工修改的图片：
`python tools/localize-image-text.py --refresh-generated`。
任何与生成记录不符的已有 PNG 都会保留并报错，不自动覆盖人工修改。
逐图中文、字体、源偏移及整块压缩校验记录在 `work/build/image-localization/report.json`。
额外的报纸和结尾演职员表尚未制作，不代表全游戏图片汉化完成。

这里镜像 `work/imageori/` 的相对路径：把要改的图复制到**相同相对路径**再编辑。

    work/imageori/face/FLD/FACE/FACE059.DAT/S50_05T.png
    work/imageedit/face/FLD/FACE/FACE059.DAT/S50_05T.png

也可以用工具复制：

    python tools/import-images.py --stage face/FLD/FACE/FACE059.DAT/S50_05T.png

改完：

    python tools/validate-image-edits.py
    python tools/import-images.py

普通图也支持对应的 `-indexed.png` 编辑路径，并直接保留像素索引；
同一窗口不能同时放置 RGB 命名和 indexed 命名的两个编辑文件，以免含义冲突。

规范见 `docs/image-export-spec.md`。

`supplemental/` 下的补充字图使用 `-indexed.png`，复制到相同相对路径后保留 P 模式、
尺寸和调色板；由 `python tools/supplemental-images.py import` 回写。
当前图片范围及重建命令见 `docs/localization-workspace.md`。
