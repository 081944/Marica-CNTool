# 图形资源检查与图片导出方案

本文回答"这个游戏的图片怎么导出来"。结论基于 `analysis/probe-images.py` 对 2,507 个解包文件的实测统计，所有判据都是数值的，不依赖肉眼看图。

> **路线更新（第四步）**：本文第 4 节的 VRAM/CRAM dump 是当时的可行兜底方案，**现在不再作为主路线**。按「找到游戏自己的解压/解析例程」的目标，已装好 IDA 9.3 + `idalib-mcp`，并用带调试 RPC 的 Ymir 实机定位到 CD 扇区读取与 SCU DMA 数据通路；详见 [逆向工作流](reverse-engineering-workflow.md)。dump 只保留作验证解码结果的对照手段。

> **后续复核（重要）**：按用户建议又做了逐字节头部取证，详见 [文件头取证](file-signatures.md)。第 1 节「1,099 个自定义压缩图形」是按熵做的**粗粒度**分类，结论仍成立但偏粗：其中 944 个 `SEN/Bxx/B####.DAT` 是同一种 BE32 偏移表容器，可无损拆出 4,188 个独立图像块；并且按 Sega 官方 SDK 实现的 CMP 游程 / delta-Huffman 解码器已实测 0 命中，确认是自研压缩。回插定位请改用 `analysis/container-blocks.csv`。

> **图片位置已实机定位（第五步）**：用 Ymir CD trace 把第一个场景的图形定位到 `FLD/SPAC/FLD001.PAC` 与 `SEN/MRCTAIKI.DAT`，并确认盘上载荷（熵 7.58–7.71）与 VRAM 内容（熵 4.70–5.82、相邻相同率 0.65–0.72）之间存在解码阶段。本文第 4 节的 VRAM 快照现在有了明确用途：**作为解码器输出的逐字节标准答案**，而不是解析结果本身。详见 [图片定位](image-location.md)。

## 1. 检查结论：ISO 文件里没有可直接解码的位图

| 类别 | 文件数 | 说明 |
| --- | --- | --- |
| `audio_aiff` | 1,214 | `PCM*.AIF`，标准 AIFF 8-bit/22050 Hz 单声道 |
| `compressed_graphics` | 1,099 | `SEN/Bxx/B####.DAT`（944）、`FLD/FACE/FACExxx.DAT`（142）、`SEN/HAI/BBG*.DAT`（12）、`MRCTAIKI.DAT` 等 —— **立绘、背景、剧情图** |
| `compressed_binary` | 55 | 其它高熵数据 |
| `sh2_program` | 41 | `BOOT.BIN` / `SEN.BIN` / `TITLE.BIN` / `SDDRVS.TSK` 等 SH-2 程序 |
| `audio_seq_container` | 34 | `.PAC`，见第 2 节 |
| `tilemap_table` | 33 | `FLD/Mxx/MAPxxx.DAT`，低熵 tile/属性表，像素在压缩尾段 |
| `event_script` | 24 | `FLD/Mxx/MACxxx.DAT`，含对白明文 |
| `system_data` | 1 | `SEN/SEN_DATA.DAT`，字库 + UI 文本 + 定义表 |

**三条数值判据**（`work/extracted/image-probe.json`）：

1. **图形体部熵 7.06–7.83、零字节率约 2%**：接近随机，是压缩流，不是未压缩像素。
2. **BE16 的 bit15 置位比例 0.28–0.53**：若是未压缩 16bpp RGB555，bit15 应恒为 0。这一条排除了"其实是非压缩真彩图"的可能。对照 `SEN_DATA.DAT` 的 `0x2E000` 段：BE16 bit15 = 0.000、最大值 `0x0FFF`，那是 4,096 项 12-bit 查找表，同样不是像素。
3. **0 个已确认的自包含位图**：没有任何文件声明"宽 × 高 × 位深 ≈ 文件自身大小"且体部为低熵像素。

**两个试过但作废的判据**（明确记录，避免以后又拿它们当证据）：

- 512 字节滑窗找 BGR555 CRAM 调色板：低熵表格会大量误命中（>10 万），无法区分。
- `宽×高×位深 ≈ 文件大小`：165 个命中 / 103 个文件，全部是"头部确实写了精灵尺寸 + 压缩后大小恰好接近像素大小"的数值巧合，体部仍是高熵流。CSV 里保留为 `size_field_coincidences_advisory`，**仅作参考列**。

> 与参考项目 `Wachenroeder-CNTool` 的关键差异：那里的资源解压后是带三指针头的 320×224 tilemap 和 8bpp 线性像素，可以直接渲染；Marica 盘上**没有**这样的中间产物。因此不能照搬其 `export-image-candidates.py` 的像素渲染逻辑。

## 2. 已解决的部分：`.PAC` 容器

34 个 `.PAC` 全部是**大端 16 位偏移表**，第一个表项同时等于表字节数（= 条目数 × 2），也就是第一个 entry 的起点；最后一个 entry 延伸到 EOF：

```
FLD/SPAC/FLD001.PAC
00 30 00 42 00 56 00 60 00 64 01 68 ...
^^^^ table = 0x30 = 48 = 24 entries × 2
     ^^^^ entry0 @ 48
```

`tools/pac_codec.py` 是唯一实现，`split_pac` / `build_pac` 对全部 34 个文件**拆分→重建逐字节一致**。各 entry 前几个是 18/20/10/4 字节的小定义块，最后一个是高熵压缩载荷（音效序列/采样），**不是图片**。这个模块的价值是：将来写出解码器后，可以只替换一个 entry 而不动其它部分。

`FLD/FACE/FACExxx.DAT` 头部含成对的 16 位小值（如 `00 10 00 18`、`00 78 00 38`），疑似精灵坐标/尺寸，可作为逆向解压例程时的线索，但**尚未验证**。

## 3. 三条导出路线

| 路线 | 能拿到什么 | 工作量 | 能否回插修改 |
| --- | --- | --- | --- |
| **A. 模拟器 VRAM/CRAM dump（推荐先做）** | 游戏运行时**已解压**的真实像素，PNG | 低：装两个模拟器 + 填一张 CSV | 导出即可；回插另需压缩编码器 |
| **B. 反汇编 SH-2 找解压例程** | 全量、可批量的原始图，且能定位盘上偏移 | 高：需 Ghidra + SH-2 汇编 | 可行（需写配对编码器） |
| **C. 模拟器截图** | 成品画面，够用于翻译参考 | 极低 | 不可回插 |

**推荐 A**：本作是 1997 年静止 CG + 立绘的冒险/RPG，画面停留在某一帧时 VRAM 内容稳定，用 Ymir dump 内存 + Yabause 读图层/精灵参数即可还原，社区已有同年代 Saturn 游戏的完整验证案例。C 可同时用来做翻译对照，但不是"导出资源"。

> ⚠️ **回插的现实约束**：VRAM dump 是运行时数据，改完 PNG 只能编码回 VDP 像素格式；要写进 ISO，还必须把改后的像素**重新压回该文件的自定义压缩格式**。所以"导出图片"和"汉化图片回插"是两件事。只有两条零风险例外：① UI 若由字库拼出，改 `font-16x14.bin` 即可（字模编解码、码表与校验已就绪：`font_codec.py` / `build-font-map.py`；**但尚无字库回插与镜像重建工具**）；② 等长原位覆盖未压缩字节。

## 4. 路线 A 操作步骤

### 4.1 抓取原始数据

1. 用 **Ymir** 载入原盘 CUE，进游戏到目标静止画面（标题、菜单、对话、立绘）。
   - 可用本作调试菜单快速跳场景：Option 界面按 `L+R+X → Y → Z` 开启 debug，`FIELD TEST` 可跳任意地点。
2. `Debug → Dump all memory`，在安装目录的 `dumps/` 下取：
   - `vdp1-vram.bin`（VDP1 精灵纹理）
   - `vdp2-cram.bin`（调色板）
   - `vdp2-vram.bin`（VDP2 背景数据）
3. `Debug → Open memory viewer` → 展开 `Main address space` → `VDP2 registers` → `Dump`，把导出文件改名 `vdp2-registers.bin`。四个文件放同一目录。
4. 用 **Yabause** 运行到**同一画面**：
   - `View → Layer` 逐个勾选 Vdp1 / NBG0..NBG3，确认每张图属于哪一层。
   - `Debug → VDP1`：记下每个 Scaled Sprite 的 `Texture address`、`Texture width/height`、`Color mode`（4 BPP / 8 BPP / 16 BPP）、`Color bank`。
   - `Debug → VDP2`：记下背景层配置。

### 4.2 填参数表并导出

把第 4 步读到的数值填进 `work/imageori/sprites.csv`：仓库已预置同目录的 `sprites-template.csv`，复制一份改名即可；模板里那行 `dialog_bg_left` 是示例值，务必替换成实测参数。

| 字段 | 含义 | 示例（来自社区验证案例） |
| --- | --- | --- |
| `name` | 输出文件名 | `dialog_bg_left` |
| `offset` | Texture address，支持 `0x` | `0x10B40` |
| `width` / `height` | Texture width / height | `320` / `64` |
| `bpp` | Color mode：4 / 8 / 16 | `8` |
| `color_bank` | Color bank（4bpp 加到 nibble，8bpp 128 色模式乘 0x80） | `0` |
| `palette_offset` | 该图调色板在 CRAM 中的字节偏移 | `0` |
| `transparent_index` | 透明索引，留空表示不透明 | `0` |

```powershell
# 先看整体 VRAM 和调色板色卡，确认字节序/通道序是否正确
python tools/export-vdp.py --vram dumps/vdp1-vram.bin --cram dumps/vdp2-cram.bin `
    --overview --palette-preview

# 填好 sprites.csv 后导出逐张 PNG
python tools/export-vdp.py --vram dumps/vdp1-vram.bin --cram dumps/vdp2-cram.bin `
    --sprites work/imageori/sprites.csv
```

如果颜色明显不对，换 `--word-order little` 或 `--channel-order rgb` 再导出，用 `palette-preview.png` 与 Yabause 的 CRAM viewer 对照确认。

### 4.3 产物与校验

| 路径 | 内容 |
| --- | --- |
| `work/imageori/vdp1/*.png` | 可编辑 PNG（含 `vram-overview-8bpp-512w.png` 整幅 VRAM 概览、`palette-preview.png`） |
| `work/extracted/japan/vdp1/*.bin` | 每张 PNG 对应的**原始字节切片**，回插时按它写回 |
| `work/imageori/manifests/vdp1-image-manifest.csv` | name / offset / 尺寸 / bpp / color bank / PNG / raw / SHA256 / roundtrip_ok |

导出时会对每张 PNG 做 `PNG → raw` 逐字节往返断言：只要 bpp、color bank 或调色板字节序填错，就会报错中止而不是静默生成错图。`tools/image_codec.py --self-test` 另有正例 + 三个负例（调色板外颜色、错误 bpp、错误字节序都必须被拒绝）；`python tools/export-vdp.py --self-test` 用合成数据跑完整流水线。自测产物只写 `temp/`，不会覆盖 `work/` 里的真实导出结果。

## 5. 路线 B 的入手点（若需要批量/可回插）

1. 在 Ghidra 中加载 `SEN.BIN` / `BOOT.BIN`（SH-2，大端），定位 CD 文件读取后调用的第一个数据变换例程。
2. `FLD/FACE/FACExxx.DAT` 与 `SEN/MRCTAIKI.DAT` 的 `0x20` 起有约 96 字节**跨文件高度相似**的递减 16 位值表（如 `7f 9d 5e 95 52 32 3d b7 … 00 02 00 01`），像是固定量化/码长表，是定位解压例程的好锚点。
3. 参照 `Kyuutenkai` 英化项目的做法：Bizhawk 直写 VDP/RAM 做快速迭代，用 RAM 命令解释器做代码注入验证。
4. 解码器写成 `decode_entry(raw)`，并**必须**同时实现配对的 `encode_entry()`，用 `decode(encode(x)) == x` 和原文件字节比对双重验证（参考项目 `pac_codec.py` 的做法）。

## 6. 工具清单

| 文件 | 用途 |
| --- | --- |
| `analysis/probe-images.py` | 全盘分类与数值证据 → `analysis/image-candidates.csv`、`work/extracted/image-probe.json` |
| `tools/pac_codec.py` | BE16 `.PAC` 容器拆分/重建，34/34 字节级自洽 |
| `tools/image_codec.py` | Saturn VDP 像素编解码（BGR555 CRAM、4/8/16 bpp），含正例+负例自检 |
| `tools/export-vdp.py` | VRAM/CRAM dump → PNG + raw + manifest，含全流程自测 |
| `tools/check-assets.py` | 统一校验（与第一步的字库/文本校验一起跑）：从 CSV 独立重算 1,099 个图形候选的熵与 BE16 bit15 范围并与报告比对、遍历 34 个 `.PAC` 逐个拆分→重建做字节级比对、跑像素 codec 正例 + 3 个负例、跑导出流水线 `PNG→raw` 自测、核对 `sprites-template.csv` 列名；再复核 4,188 个图像块 SHA256 与官方格式排除结论 |
| `analysis/probe-headers.py` / `tools/saturn_cmp.py` / `tools/container_codec.py` | 文件头取证、官方 SDK 格式排除、944 容器拆块，见 [文件头取证](file-signatures.md) |

## 7. 参考来源

| 来源 | 类型 | 用途 |
| --- | --- | --- |
| [Ymir](https://github.com/ymir-emu/Ymir) / [Yabause](https://github.com/Yabause/yabause) | 官方仓库 | VRAM dump 与图层/精灵调试 |
| [世嘉土星图形技术研究1](https://babyno.top/posts/2026/09/sega-saturn-graphics-technology-research-1)（2026-09-07） | 技术实践 | 同年代 Saturn CG 的 VDP1 8bpp 解码流程与偏移验证 |
| [Romhacking.net: Help with SEGA Saturn editing programs](https://www.romhacking.net/forum/index.php?topic=32385.0) | 社区问答 | 「压缩图形无法用 tile 编辑器找到，应 dump VRAM」 |
| [Saturn 4bpp Graphics Converter](https://segaxtreme.net/resources/saturn-4bpp-graphics-converter.370/) | 工具 | 4bpp ↔ BMP 对照校验 |
| [Mednafen Saturn Debug Fork](https://github.com/AJBats/mednafen-saturn-debug) | 工具 | 批量自动抓帧/内存/截图 |
| [Kyuutenkai 英化项目](https://segaxtreme.net/threads/kyuutenkai-english-translation-for-the-sega-saturn.38177/) | 社区项目 | SH-2 逆向与 VDP/RAM 直写方法论 |
| [Sega Saturn Shiro: Marica debug 菜单](https://www.segasaturnshiro.com/2025/01/04/under-the-microscope-grandia-digital-museum-samurai-spirits-bushido-retsuden-marica-the-real-world/) | 社区 | `FIELD TEST` 跳场景，逐画面抓图 |

## 8. 待确认清单

1. 图形压缩算法本身（决定能否批量导出与回插）。容器结构已解析（4,188 个块的字节区间见 `analysis/container-blocks.csv`），入口锚点与可借鉴的开源项目见 [文件头取证](file-signatures.md) 第 5–6 节。
2. `SEN_DATA.DAT` `0x400` 起 16 位字序列的真实语义（已排除"字形索引"）。
3. `SEN_DATA.DAT` `0x2E000` 的 4,096 项 12-bit 表。
4. VDP2 背景层（NBG0..3）的调色板偏移与 tile 排列，需实机 dump 后确认。
