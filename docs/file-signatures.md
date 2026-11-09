# 文件头取证与「网上有没有现成解析方式」

> 本轮回答两个问题：① 重新逐个解析解包文件，按**头部结构**判断哪些像图片；② 拿实测到的特征联网查有无对应的公开格式/解码器。所有结论都来自字节级判据，不依赖看缩略图。
>
> 复现：`python analysis/probe-headers.py` → `analysis/header-signatures.csv`、`analysis/container-blocks.csv`、`work/extracted/header-probe.json`。

## 1. 结论速览

| 结论 | 证据 |
| --- | --- |
| **盘上图形文件没有文本 magic**，靠数值头识别 | 前 32 字节严格检查：2,507 个文件里只有 `FORM`（1,214 个 AIFF）是真 magic；全文搜到的 `GIF/BMP/PNG/CPK/CEL/LZO/VDP/SBL` 等全部是压缩载荷里的随机字节巧合 |
| **944 个 `SEN/Bxx/B####.DAT` 是同一种统一容器**，可精确拆块 | 944/944 满足「`0x20–0x3F` 全 0xFF + `0x40` 起 BE32 单调偏移表」，拆出 **4,188 个**独立图像块，逐字节无损 |
| 另有 142 个 `FLD/FACE`、12 个 `BBG`、33 个 `MAP`、1 个 `MRCTAIKI` 属于图形相关 | 见第 3 节按头结构分类 |
| **Sega 官方 SDK 的两种压缩格式都不适用** | 按一手资料实现 CMP 游程解码器与 BGCon delta/Huffman 头判据后实测：CMP **0/1,010** 文件头、**0/4,188** 子块；DEHUFF **0** 命中（含 Kraft 校验） |
| 因此仍是**自研压缩**，但比上一阶段多了可用抓手 | 现在能定位到「第几个文件、第几个块、哪个字节区间」，逆向解压例程时不必再对整个文件盲试 |

这修正了 `docs/image-export.md` 里「1,099 个自定义压缩图形」的粗分类：它们不是一团无结构的高熵数据，而是**有目录、有偏移表的容器**。之前「静态无法解码」的结论不变，但可操作性大幅提升。

## 2. 方法与一条作废的判据

- **严格 magic**：只在文件**前 32 字节**找已知标识串。全文命中不算——高熵压缩流里任意 3 字节串出现的概率很高，实测对照：`GIF` 109、`BMP` 62、`CEL` 59、`CPK` 38、`PNG` 33、`PAC` 33 个文件全文命中，但**没有一个**落在头部。把它们当格式证据就是误判。
- **作废的判据**：第一轮曾用「宽松 CMP 解码（输出达到声明大小就停）」得到 66 个文件头 / 693 个子块"成功"，检查后发现随机字节流也能凑出目标长度。**已改为必须耗尽整段输入且输出大小精确相等**，严格版结果归零。这个修正过程保留在此，避免以后又拿宽松命中当证据。

## 3. 哪些文件像图片（按头结构分类）

| 类别 | 数量 | 典型头（前 8 字节） | 判断与内容 |
| --- | --- | --- | --- |
| `b_image_container` | **944** | `00 00 00 68 00 00 00 40`（474）、`00 00 00 74`（320）、`00 00 00 78`（117） | `SEN/Bxx/B####.DAT`。主立绘/剧情 CG，统一容器，拆出 4,188 个压缩块 |
| `face_sprite` | **142** | `00 02 00 00 00 01 2c 00`（85）、`00 02 00 02`（19）、全零（37） | `FLD/FACE/FACExxx.DAT`。人物表情/立绘精灵；头部有成对 16 位小值（如 `00 18 00 20`、`00 90 00 50`），疑似坐标/尺寸 |
| `bg_compressed` | **12** | `00 00 04 21 08 42 04 24` 等，无固定头 | `SEN/HAI/BBG*.DAT`。背景图，高熵压缩流 |
| `map_table` | 33 | `00 20 01 00 00 20 41 00`（33/33 完全一致） | `FLD/Mxx/MAPxxx.DAT`。低熵 tile/属性表，像素在压缩尾段，**本身不是完整图片** |
| `system_data` | 1 | `00 00 04 00 00 00 04 1c` | `SEN/SEN_DATA.DAT`：字库 + UI 文本 + 定义表 |
| `event_script` | 24 | `00 00 05 00 00 00 05 d4` 等 | `FLD/Mxx/MACxxx.DAT`：对白脚本容器（含明文），不是图片 |
| `pac_container` | 34 | `00 30 00 42 00 56 00 60` | `.PAC` 大端 16 位偏移表，音效/序列，**不是图片** |
| `audio_aiff` | 1,214 | `FORM....AIFF` | 标准 AIFF 语音，唯一有真 magic 的一类 |
| `sh2_program` / `sound_data` / `other_binary` / `text_readme` | 103 | — | SH-2 程序、声音数据、说明文本等 |

另有 **`SEN/MRCTAIKI.DAT`**（197,802 B）值得单列：开头是 10 个 BE32 偏移（`0, 0x5589, 0xADEE … 0x2BC37`），把文件切成 9 个约 16–23 KiB 的块，块熵 7.59–7.71 —— 是 9 张压缩图的容器。

### 「递减 16 位表」线索

83 个文件的 `0x20–0x90` 区间存在 ≥8 项连续递减的 BE16 序列，集中在 `FLD/FACE`（80 个）、`FIELD.DAT`、`SEN/MRCTAIKI.DAT`、`FLD/M02/*`。例（`FACE004.DAT`）：

```
2571 1d2e 190c 10c9 0ca7 0885 0464 0443
6ab7 5e54 51f1 458e 392b 2ce9 24c7 20a6
```

`MRCTAIKI.DAT` 里也有一组几乎相同的递减值（`4ebd 425b 35f9 … 0424`）。**语义尚未确认**（像量化表/码长表，也可能只是系数表），不臆断；但它是跨文件高度相似的固定数据，是 Ghidra 里定位解压例程最实用的锚点。

## 4. 944 个 B 容器的确切结构

以 `SEN/B01/B0101.DAT`（141,164 B）为例：

```
0000: 00 00 00 74 00 00 00 40 00 00 00 60 00 00 00 58
0010: 00 00 00 64 00 00 00 6c 00 65 00 01 00 00 00 39
0020: ff ff ff ff ff ff ff ff ff ff ff ff ff ff ff ff   <- 32B 全 FF
0030: ff ff ff ff ff ff ff ff ff ff ff ff ff ff ff ff
0040: 00 00 02 00 00 01 87 ec 00 01 f8 25 00 02 01 11   <- 偏移表
0050: 00 02 07 c8 00 02 10 b5 00 00 00 48 00 00 00 50
```

字段（全部大端）：

| 偏移 | 含义 | 944 文件实测 |
| --- | --- | --- |
| `0x00` | 头长度 L | 104(474) / 116(320) / 120(117) / 108(18) / 124(10) / 其它少数 |
| `0x04` | 常量 | **64，944/944 完全一致** |
| `0x08`–`0x14` | 4 个小值（尺寸/坐标类） | 84–140 区间，成组变化 |
| `0x18`–`0x1F` | 变长 ID / 标志 | 各文件不同 |
| `0x20`–`0x3F` | 8 个 `0xFFFFFFFF` 哨兵 | **944/944 完全一致** |
| `0x40`+ | BE32 偏移表 | 3 项(494) / 6 项(448) / 9 项(2)，单调递增，末项 ≤ 文件大小 |
| 首项 | 第一块起点 | `0x200`(742) / `0x400`(188) / `0x600`(12) / `0x800`(1) / `0xC00`(1) —— 512 字节扇区对齐 |
| 末项之后 | 尾部块 / 尺寸字段 | 常见 `0x48`、`0x50`（72、80） |

按偏移表切出的块熵 6.28–7.66，仍是压缩数据，但**每一块的字节区间、大小、SHA256 已全部登记**在 `analysis/container-blocks.csv`（4,188 行）。`tools/container_codec.py` 是唯一解析实现，`verify()` 会证明拆分字节无损；自测含「偏移非单调」「哨兵缺失」两个必须失败的负例。

## 5. 联网调研：有哪些公开格式与现成解析器

### 5.1 官方 SDK 格式（一手资料，已实现并实测排除）

| 格式 | 规范 | 结构 | 本作实测 |
| --- | --- | --- | --- |
| **CMP 游程**（SBL `CMP_DecRunlen`） | [Sega Saturn Developer's Manual c07 p101](https://docs.exodusemulator.com/Archives/SSDDV1R1E/c/c07/hon/p101.htm) / [p102](https://docs.exodusemulator.com/Archives/SSDDV1R1E/c/c07/hon/p102.htm)；开源兼容实现 [sega_cmp](https://docs.rs/sega_cmp)（[源码](https://github.com/studio-lucia/sega_cmp)） | 4/8 字节头 `00 <unit 0/4/C> <解压后大小 BE>`；流里命令字段宽 = 单元宽（1/2/4 B），负值拷贝 N 个单元、非负值重复 N+2 次 | **0/1,010 文件头、0/4,188 子块**，排除 |
| **BGCon delta/Huffman** | [Sega DTS BGCon 1.6 包](https://antime.kapsi.fi/sega/files/BGCON.zip) 内 `DEHUFF.S`/`DEHUFF.H`；说明见 [RetroReversing Saturn SDK](https://www.retroreversing.com/sega-saturn-sdk) | 首字节 `0xF0–0xF3`（无 delta / byte / word / longword delta）+ 3 B 解压后大小 + 512 B 的 256 组 (值, 码长) + 位流 | **0** 命中（文件头、子块、前 64 KiB 窗口，含 Kraft ∑2^-len≈1 校验） |
| **SGA3 / `FORM SGAM`** | 同上 SDK 页（IFF 风格，图像/调色板分块，**不压缩**） | 文本 magic `FORM SGAM` | 盘上 0 个 |
| **DGT2**（官方图像格式） | [Sega 图形工具手册](https://docs.exodusemulator.com/Archives/SSDDV25/segahtml/index.html?page=grph%2Ffrm%2Fmac_dgt2.htm)；实践见[世嘉土星图形技术研究3](https://babyno.top/posts/2026/09/sega-saturn-graphics-technology-research-3) | 头里直接给宽高/颜色模式，DC 模式 16-bit RGB 无调色板 | 本作无对应头 |

`tools/saturn_cmp.py` 把 CMP 与 DEHUFF 两套**按官方规范实现**并留作可复用资产：CMP 有 1/2/4 字节单元的正例往返 + 截断/错误头负例，DEHUFF 用 Kraft 等式做真伪判据。所以上面的"排除"是可复算的，不是"看着不像"。

### 5.2 可直接借鉴的开源解析方式

| 项目 | 地址 | 可借鉴之处 |
| --- | --- | --- |
| **yu-no-sega-saturn-unpacker** | [GitHub](https://github.com/Spazzery/yu-no-sega-saturn-unpacker) | 同年代 Saturn 游戏的自定义容器：`ABLINK` 头 + 文件表 + `ABZABG`（LZ77 压缩 CG）/ `ABSABG`（未压缩）/ `ABSABT`（子容器）。**"容器 + 多种子类型 + 偏移表"的组织与本作 944 容器几乎同构**，其拆分脚本是最合适的改造模板 |
| **doukoku-image-extractor** | [GitHub](https://github.com/caol64/doukoku-image-extractor) | 《慟哭そして…》三种图片格式（DGT2 / Raw 16×16 / Mapped 2×2）的完整解析与 PNG 输出源码，说明解压后像素的组织方式（16×16 宏块、Tile/Cell + 调色板） |
| **世嘉土星图形技术研究 1/2/3** | [1](https://babyno.top/posts/2026/09/sega-saturn-graphics-technology-research-1) · [2](https://babyno.top/posts/2026/09/sega-saturn-graphics-technology-research-2) · [3](https://babyno.top/posts/2026/09/sega-saturn-graphics-technology-research-3) | Ymir dump VRAM/CRAM + Yabause 读图层/精灵参数 → 还原 PNG 的完整流程；VDP2 PNT→Character→CRAM 渲染链 |
| **na_game_tool / codecs.multimedia.cx** | [Saturn EGG 格式逆向](https://codecs.multimedia.cx/2025/04/one-game-two-rare-letter-formats/) | 自研 quadtree/码本压缩的逆向范式：先在 Ghidra 里把 SH-2 二进制按 raw 载入，从动画名定位解码函数，再写解码器 |
| **Kyuutenkai 英化项目** | [SegaXtreme 讨论帖](https://segaxtreme.net/threads/kyuutenkai-english-translation-for-the-sega-saturn.38177/) | ISO9660 提取、PAC 解压、Bizhawk 直写 VDP/RAM 迭代、SH-2 反汇编做代码注入 |
| **同游戏英化项目（Evoco）** | [RetroGameTalk 帖](https://retrogametalk.com/threads/marica-shinjitsu-no-sekai-sega-saturn-very-early-wip.72209/latest) | 2026-10 起，v0.2 已替换对白与部分 UI，字幕未做成改走英文配音；**未发布图形解码工具**，说明本作图片逆向尚无现成方案 |
| **Saturn 文件格式总览** | [RetroReversing: Sega Saturn File Formats](https://www.retroreversing.com/sega-saturn-file-formats) | 可执行文件/系统区格式，用于区分 SH-2 程序与数据文件 |
| **本作 debug 菜单** | [Sega Saturn Shiro](https://www.segasaturnshiro.com/2025/01/04/under-the-microscope-grandia-digital-museum-samurai-spirits-bushido-retsuden-marica-the-real-world/) | Option 界面 `L+R+X → Y → Z`，`FIELD TEST` 跳任意场景，便于逐画面 dump 验证 |

## 6. 结论与下一步

1. **可复用的"现成方案"是方法论，不是现成解码器**：官方 SDK 的 CMP / delta-Huffman 经实测排除；同年代开源项目证明「容器拆分 → 子类型分类 → 逐子块解码」是可行路径，但没有针对本作压缩算法的现成实现。
2. **已经拿到两个实质抓手**：① 4,188 个图像块的精确字节区间（回插时按 `container-blocks.csv` 定位）；② 跨 83 个文件重复的递减 16 位表，可作为 Ghidra 定位解压例程的锚点。
3. **建议的下一步**（按成本排序）：
   - 用 `analysis/container-blocks.csv` 挑一个最小的块（几百字节到 2 KB），在 Ghidra 载入 `SEN.BIN`/`BOOT.BIN`（SH-2 大端），以 `0xFF` 哨兵和递减表的立即数为锚点找解码函数；
   - 参照 `yu-no-sega-saturn-unpacker` 先写 `decode_block()`，要求 `decode(encode(x)) == x` 且与原盘字节双向比对；
   - 同时按 `docs/image-export.md` 路线 A 做一次实机 VRAM dump，拿到一张**已知正确**的画面，用来验证解压结果的像素布局（4/8/16bpp、调色板、16×16 宏块还是 Tile/Cell）。
4. **仍然不变**：VRAM dump 出来的 PNG 要写回 ISO，必须先实现配对编码器；零风险例外仍只有字库拼出的 UI 与未压缩字节等长覆盖。

## 7. 新增产物与复现

| 文件 | 内容 |
| --- | --- |
| `tools/saturn_cmp.py` | 官方 CMP 编解码 + DEHUFF 头判据，`--self-test` 含 8 项正/负例 |
| `tools/container_codec.py` | 944 B 容器拆分/无损校验，`--self-test` 含 2 个负例 |
| `analysis/probe-headers.py` | 全盘头部分类、严格 magic、官方格式排除、块清单导出 |
| `analysis/header-signatures.csv` | 2,507 行：类别、头 16 字节 hex、BE32 字段、严格 magic、容器偏移、体部熵 |
| `analysis/container-blocks.csv` | 4,188 行：每块的 offset / size / entropy / SHA256 |
| `work/extracted/header-probe.json` | 汇总统计与结论 |

```powershell
python tools/saturn_cmp.py --self-test
python tools/container_codec.py --self-test
python analysis/probe-headers.py
python tools/check-assets.py        # 统一校验，含上述三项
```
