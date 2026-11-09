# 从盘上文件解析图片（已跑通）

> 本页只记录**从 `unpacked/japan/` 的字节出发**得到的结论。模拟器显存只用于
> 校验，不是数据来源，也不是交付物。

## 结论

盘上图片资源是 **LHA level-0 容器 + LArc `-lz5-` 压缩**的条目，嵌在程序/数据
模块内部，不是独立图片文件。全盘严格扫描得到 **5370 个条目，分布在 1215 个文件**，
方法全部是 `-lz5-`。

已完整验证并导出的第一张图片：

| 项 | 值 |
|---|---|
| 盘上文件 | `TITLE.BIN` |
| LHA 条目 | `TITL_WK.DT` @ `0x38A00`（`-lz5-`，csize 92,257 / usize 339,264） |
| 像素窗口 | 解压后 `0x12C00`，320×240，8bpp 索引，76,800 B |
| 调色板 | `TITLE.BIN` `0x38000` 起 256 个 BGR555 大端字 |
| 校验 | 与 Ymir 抓到的 VDP1 VRAM `0x13C00` **76,800 / 76,800 字节完全一致** |
| 导出 | `work/images/exported/TITLE_TITL_WK.png`（RGB 可编辑）<br>`...-indexed.png`（P 模式，回插用） |

画面内容是一张黄昏城市俯瞰照片（标题画面的背景层）。

## 格式

LHA level-0 头（本作 byte 1 不是标准校验和，是游戏自定义值，解析时不当过滤条件）：

```
0   1  header size        1   1  checksum (game-specific)
2   5  method "-lz5-"     7   4  compressed size  LE32
11  4  uncompressed size 15   4  timestamp
19  1  attribute          20  1  level
21  1  name length        22  n  name
```

压缩载荷前 **2 字节是游戏自定义前缀**，用途未确定；LZ5 流从第 3 字节开始。
回插时原样保留这 2 字节。

`-lz5-` 是公开的 LArc 方法（4 KiB 滑动窗口，最大匹配 18 字节），不是自研算法：
字节导向 LZSS，8 个命令一组前置 bitmap（LSB 优先），`1` = 1 字节字面量，
`0` = 2 字节 `lo,hi`，`start = ((hi&0xF0)<<4)|lo`，`len = (hi&0x0F)+3`。
4096 字节环形字典用固定 "LArc image" 预置，写游标从 `4096-18` 起。
参考实现：Lhasa `lib/lz5_decoder.c`（ISC），已移植为 `tools/larc_lz5.py`。
**自重叠复制**（读写窗口相交）会显著影响输出，编码器必须逐字节模拟。

## 工具

```bash
# 全盘资源清单
python analysis/index-lha.py                       # -> analysis/lha-entries.csv

# 按布局导出可编辑 PNG（纯离线）
python tools/extract-images.py --layout analysis/image-layout.csv \
       --out work/images/exported --summary analysis/image-export.csv

# 改完 PNG 回插（保持文件长度与所有下游偏移不变）
python tools/repack-images.py --layout analysis/image-layout.csv \
       --png work/images/exported/TITLE_TITL_WK-edited.png \
       --out work/images/repacked/TITLE.BIN

# 批量导出 frame-sized 资源为灰度字节阵列（未配调色板，仅供参考）
python tools/extract-images.py --batch --limit 48 --out work/images/batch
```

`analysis/image-layout.csv` 一行描述一张图：文件、条目名/偏移、宽高、
解压后像素偏移、调色板所在文件与偏移。新增图片只需加一行。

## 回插验证（实测）

把导出的索引 PNG 左上角画上白/绿两个矩形后回插，输出
`work/images/repacked/TITLE.BIN`，校验结果：

- 文件 `473088 -> 473088` 字节，**长度不变**
- LHA 槽位外改动字节数 **0**
- 重新解压后像素窗口与修改后的 PNG **逐字节一致**
- 解压后的其余数据与原始资源 **逐字节一致**
- 从回插文件重新导出 PNG，白/绿矩形清晰可见，城市主体完好

重压缩流 91,785 B（含 2 B 前缀），小于原槽位 92,255 B，尾部补零。

## 尚未完成 / 不要夸大

- **只有 `TITL_WK.DT` 这一张**经过「解压 → 显存逐字节校验 → 渲染 → 回插」完整闭环。
  清单里另有 253 个解压尺寸恰好等于常见 8bpp 画面尺寸的资源，未逐一确认。
- `--batch` 导出的 `.PT` 等 256×256 灰度图是有结构的字节阵列，但**没有配调色板、
  未验证像素语义**，很可能是图块/属性表，不能当作已提取的图片。
- VDP1 framebuffer 未能与索引图逐像素对齐（VDP2 合成 / 多帧命令表），
  因此验证依据是 **VDP1 VRAM 逐字节比对**，不是 framebuffer 比对。
- `TITL_WK1.DT`、`.CB`、`.CS`、`.P1` 等资源的图像语义与调色板来源仍未确定。
