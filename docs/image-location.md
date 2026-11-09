# 用 Ymir 调试定位图片位置（并判断怎么解析）

本文回答两件事：**游戏里正在显示的图片，对应盘上哪个文件、哪个字节区间、运行时在哪里**；以及**找到位置后该往哪个方向解析**。

方法来自 `D:\CN\DarkSavior-CNTool` 的文档，不是照搬它的代码：

| DarkSavior 文档 | 提炼出的方法 |
| --- | --- |
| `docs/ymir-invocation.md` | 完整 CUE、固定 profile、实际 PID 的 pipe；一条长连接走完整个会话；先 `instance.ready` → `instance.status` → 断点/监视点/事件清单 |
| `docs/ymir-debug-workflow.md` | 断点命中后核对 `event_sequence`、`target`、PC、寄存器；不轮询 status 猜命中；大内存请求要分块 |
| `docs/tail-image-palette-path.md` | **资源 → 色板 → 图块** 三者用逐字节对照闭环：驻留模块与盘上文件一致、CRAM 与源色板一致、解压图块在 VRAM 中找到；并明确"引擎会改写 RAM，不能整段 RAM 与文件直接做 SHA" |
| `docs/generic-image-scanner.md` | 从 SH-2 复制函数反推指针表、宽高、源地址和模块基址；运行时交叉验证只把**单场景单槽位**提升为已观察事实 |
| `docs/wall-mural-next-steps-20261105.md` | 用 `cdblock.trace` 的真实 FAD 把读盘映射到具体文件（例：FAD 44657 → PROGRAM.514，FAD 28788 → PROGRAM.507）；`cdblock.trace.save` 导出扇区、`mem.peek` 分 4096 字节读避免断管道 |

与 "直接从显存 dump 当解析结果" 的区别：显存快照在这里只用来**验证链路终点和给出解码标准答案**，图片的身份、边界、归属全部由盘上文件 + 运行时内存对照确定。

## 1. 实机链路

- Ymir：`D:\CN\Ymir-src-VDP\out\build\Full-x86-64-AVX2-MSVC-Release\apps\ymir-sdl3\ymir-sdl3.exe`（0.4.0-dev 定制版，正式发行版没有这些 RPC 方法）
- 镜像：`rom/Marica - Shinjitsu no Sekai (Japan).cue`（完整 CUE，MODE1/2352 数据轨 + AUDIO 轨）
- profile：`temp/debug/ymir-profile`（从 Ymir 源码 profile 复制的独立副本，含 `roms/ipl/bios.bin`）
- 启动参数：`--profile "..." --disc "..." --paused --debug-rpc --debug`
- 会话 PID：`3852`（本轮）；每次重启必须重新取 PID，不复用旧连接或旧断点

复现命令（顺序固定）：

```bash
python analysis/locate-images.py --pid <PID> --segments 1 --seconds 90 \
  --press "start@5,start@18,start@32,a@10,a@24,a@38,a@50,a@62,a@74,a@85"
python tools/disc_map.py --trace temp/debug/image-location/seg-00/cdblock/cdblock-trace.json
python analysis/locate-ram.py --pid <PID>
python analysis/probe-parser-reads.py --pid <PID>
python analysis/compare-vram.py --pid <PID> --run-seconds 8
```

`--press` 用调试 RPC 的 `input.set` / `input.clear` 脚本化按键推进游戏（键名 `start/a/b/c/...`，低电平有效），不必等人工操作。`cdblock.trace.save` / `vdp1.snapshot.save` 由模拟器直接写盘，避开命名管道的大响应限制。

## 2. 第一步：FAD → 文件 → 字节偏移

`cdblock.trace.read` 每条记录自带 `data_file` / `file_offset` / `file_size` / `file_start_fad`，来源是 Ymir 内 `m_fs.GetFileAtFrameAddress()`。但**本作按裸 FAD 直读，不走 ISO 文件 API**：实测 467/467 条记录 `data_file` 为空。所以按 DarkSavior 的办法，用原盘自己的 ISO9660 目录表离线映射（`tools/disc_map.py`）：

```
LBA = FAD - 150
file_offset = (LBA - file_lba) × 2048
```

每条映射都用 trace 的 16 字节 `payload_prefix` 与 `unpacked/japan` 中对应文件偏移逐字节比对，只有一致才算确认。

**累积 1,956 条扇区读取的结果：1,929 条映射成功、1,929 条逐字节验证通过、0 条不符**；27 条未映射是系统区/目录扇区（FAD 166–277），本来就不属于任何文件。

按读取顺序还原出的第一个场景加载序列（`analysis/cd-read-map.csv`、`work/extracted/cd-read-summary.json`）：

| 顺序 idx | FAD 区间 | 文件 | 类别 |
| --- | --- | --- | --- |
| 1001 | 650–895 | `SEN.BIN` | SH-2 程序 |
| 1257 | 1108–1140 | `FIELD.DAT` | 系统数据 |
| 1304 | 4248–4343 | `SEN/SEN_DATA.DAT` | 字库 / UI |
| 1400 | 4151–4247 | `SEN/MRCTAIKI.DAT` | **图形容器** |
| 1500 | 76260–76398 | `FLD/M00/MAC000.DAT` | 事件脚本 |
| 1641 | 269341–269478 | `FLD/SPAC/FLD001.PAC` | **图形容器** |
| 1780 | 76534–76677 | `FLD/M00/MAP000.DAT` | 地图表 |
| 1927 | 76816–76844 | `FLD/M00/PCM0101.AIF` | 语音 |

前面还有开场阶段的 `LAST/O01.D`、`SND/SND33.PAC`、`SND/SND18.PAC` 等。**这就是"图片在游戏里的位置"的盘上答案**：这一屏的图形来自 `FLD/SPAC/FLD001.PAC` 与 `SEN/MRCTAIKI.DAT`，不是随便挑一个 `.DAT`。

## 3. 第二步：文件 → 运行时内存地址

按 DarkSavior 的告诫，不把整段 RAM 与文件做 SHA，而是取每个文件的 **head / +0x1000 / tail 三个独立 32 字节锚点**在实时 RAM 快照里搜索（`analysis/locate-ram.py`，`mem.peek` 按 4096 字节分块，抓 `0x06000000` 与 `0x00200000` 各 1 MiB）。

| 文件 | 驻留基址 | 三锚点一致性 |
| --- | --- | --- |
| `SEN/MRCTAIKI.DAT` | `0x002CF000` | head `0x2CF000`、+0x1000 `0x2D0000`、tail `0x2FF48A` |
| `FLD/M00/MAC000.DAT` | `0x00260000` | head `0x260000`、+0x1000 `0x261000`、tail `0x2A57A8`（= 0x260000 + 284616 − 32，精确闭合） |
| `FLD/M00/MAP000.DAT` | `0x00200000` | head `0x200000`、+0x1000 `0x201000` |
| `SEN/SEN_DATA.DAT` | `0x060C0000` | head `0x60C0000`、tail `0x60EFFE0`（= 0x60C0000 + 196608 − 32，精确闭合） |
| `FLD/SPAC/FLD001.PAC` | **不驻留** | 三个锚点全部 0 命中 |

`FLD001.PAC` 读完即被拆开/解码，不原样留在 RAM——这也是它作为"输入容器"的直接证据。

## 4. 第三步：拆开容器，拿到精确载荷边界

- **`FLD/SPAC/FLD001.PAC`**（282,242 B）：`pac_codec.split_pac()` 拆出 **24 条记录**（BE16 偏移表，48 B，`byte_exact=True`）。前 23 条是 4–260 B 的低熵参数记录（熵 1.5–3.5，零率最高 60.8%），第 24 条是 **281,042 B 图像载荷**。参数记录共用同一头部模式（`02 00 xx 00 00 7F 00 2x 9F 66 00 00 00 65 ...`），`9F 66` / `00 65` 等字段重复出现，疑似尺寸/解压后大小/绘制属性，尚未确认语义。
- **`SEN/MRCTAIKI.DAT`**（197,802 B）：`0x00–0x27` 是 **10 项 BE32 偏移表**（`0, 0x5589, 0xADEE, 0x10883, 0x1495A, 0x1910E, 0x1DCE2, 0x21F43, 0x26C66, 0x2BC37`），数据区从 `0x28` 起，切出 **9 个块**（16,599–23,189 B，熵 7.589–7.708）。9 个块的头部只有 **3 种模式并按 3×3 循环**（块 0/3/6、1/4/7、2/5/8 各自相同），每块都以 `20 84` 起头——像是 3 组 × 3 帧/层的同源图像，也是找解码器时的好锚点。

这两份结构都不在 `container-blocks.csv`（那张表只覆盖 944 个 `SEN/Bxx/B####.DAT` 统一容器），属于另外两类容器。

## 5. 第四步：判断"直接搬进显存"还是"先解码"

`analysis/compare-vram.py` 抓到 4 份快照：VDP1 VRAM / framebuffer / VDP2 VRAM 各 512 KiB、VDP2 CRAM 4 KiB。取盘上载荷的 44 个 32 字节锚点在显存里搜索：**0 命中**。两个独立统计量给出一致结论：

| 区域 | 熵 | 相邻字节相同率 | 非零率 |
| --- | --- | --- | --- |
| `FLD001.PAC` 图像载荷 | 7.576 | 0.011 | 95.5% |
| `MRCTAIKI` 块 0 | 7.708 | 0.021 | 97.2% |
| VDP1 VRAM | 4.704 | **0.718** | 63.5% |
| VDP2 VRAM | 5.823 | **0.649** | 73.5% |
| VDP1 framebuffer | 1.084 | 0.852 | 14.8% |

显存里是低熵、强相邻相关的**解压后索引像素/图块**，盘上是高熵、几乎无相关性的**压缩流**。CRAM 有 1,393 个非零 BGR555 字、742 种不同颜色，前 16 项是连续亮度渐变（`5631 49CE 418C 3D6B … 1442`），是真实调色板。

**结论：存在解码阶段，解码结果在 VDP1/VDP2 VRAM 中；盘上载荷不是可以直接渲染的像素。** 因此 `docs/image-export.md` 里"从显存 dump 出可编辑 PNG"只能作为**对照标准答案**，不能当成已解析。

## 6. 否证记录（避免把工具噪声当证据）

1. `data_file` 字段全空（467/467），不能依赖模拟器的文件映射，必须离线按目录表算。
2. `cdblock.trace.read limit=8192` 的大响应会打断命名管道；改用服务端 `trace.save` 落盘。`mem.peek count=65536` 同理，统一 4096 字节分块。
3. `capture_data=True` 时 `scu.trace.save` 的大 manifest 也会断管道；脚本已降级处理，CD trace 先保存。
4. **5 个读监视点全部 0 命中**：`0x002CF000`、`0x002CF028`、`0x00260000`、`0x00200000`、`0x060C0000`，`stopped_event_count=0`、`debug.events` 为空。脚本输出里那些 PC/PR 只是 `exec.pause` 时随机停下的位置，**不是解析函数地址**。与上一轮 `0x06089CC` 的结果一致：本作的数据搬运/消费不走 CPU 监视点可见的路径。
5. 本轮 `scu.trace.read` 返回 0 条 DMA 记录（画面静止段），所以"DMA 源数据是否已解压"仍**未直接实测**，不能写成已证明。

## 7. 怎么解析：三条可执行路线

1. **静态定位解码例程（主推）**：已确认的驻留基址 `0x002CF000` / `0x00260000` / `0x00200000` / `0x060C0000` 是 IDA 里最好的立即数锚点。用已装好的 `ida-pro-mcp`（66 个工具，`~/.workbuddy/mcp.json`）在 `SEN.BIN` / `OPEN.BIN` / `FIELD.DAT` 中搜这些 32 位常量与 PC 相对引用，找消费 `MRCTAIKI` 偏移表与 PAC 参数记录的函数；比继续猜压缩格式更可靠。注意上一轮从 Wachenroeder 沿用的 `0x06004000` 基址对 Marica 不成立，本轮实测代码在 `0x06004000`–`0x0607xxxx` 区间且部分运行时代码会被搬移。
2. **用 VRAM 做解码器黄金样本**：现在已有"输入 = `MRCTAIKI` 9 个块 / `FLD001.PAC` 载荷，输出 = VDP1/VDP2 VRAM + CRAM"的配对。可以像 DarkSavior 的 `verify-ymir-decoder.ps1` 那样，对候选 LZSS/Huffman 实现做逐字节 SHA256 比对，而不是靠"看起来像图片"。优先挑 `MRCTAIKI` 块 0（21,897 B，另两块同源可作交叉验证），头部 `20 84` 与 3×3 重复模式是天然校验点。
3. **补抓 DMA 源数据**：在画面切换瞬间用 `scu.trace.start(capture_data=True)` + 分页 `scu.trace.read`（每条不含源数据，安全）/ `scu.trace.save`，确认搬运的是压缩流还是解码后像素；若 CPU 监视点始终无效，这条路比单步 `exec.stepi` 成本低。

在此之前，能无损确定的是**位置与边界**（文件、FAD、文件内偏移、运行时驻留地址、容器内载荷区间），不能宣称已解出任意一张 PNG。

## 8. 产物

| 文件 | 内容 |
| --- | --- |
| `tools/disc_map.py` | FAD → ISO9660 文件/偏移映射 + `payload_prefix` 逐字节校验；可复用模块 + CLI |
| `analysis/locate-images.py` | 分段 CD/DMA 捕获、按键时间线推进、服务端 trace 落盘 |
| `analysis/locate-ram.py` | 分块 RAM 快照 + 三锚点签名定位 + DMA 记录 |
| `analysis/probe-parser-reads.py` | 已确认驻留地址的读监视点探测（本轮为否证） |
| `analysis/compare-vram.py` | VDP1/VDP2/CRAM 快照 + 载荷锚点对照 |
| `analysis/cd-read-map.csv` | 1,956 条扇区读取的逐条映射与校验结果 |
| `work/extracted/cd-read-summary.json` | 按文件聚合的读取区间、类别、块关联 |
| `work/reverse/parser-read-probes.json` | 5 个读监视点的原始现场与否证 |
| `temp/debug/image-location/` | 原始 trace、RAM/VRAM 快照、拆分出的 PAC 子块（不入库） |

`check-assets.py` 不纳入这些实机数据：它们依赖一次具体的 Ymir 会话和 PID，不属于可离线复现的资产校验。复现步骤以本文第 1 节为准。
