# 第三阶段：用 IDA + 带调试的 Ymir 定位图形解析例程

目标从「把显存里的像素 dump 出来」改成「**找到游戏自己的解压/解析代码**」，这样图片才能从 ISO 文件静态解码、并且能重新编码回插。本文记录本轮已完成的工具链搭建、三轮实证（含全部否证结果）和下一步的精确入口。

所有结论都可复核：静态结论来自 IDA 反汇编，动态结论来自 Ymir 调试 RPC 的原始返回值，证据文件在文末列出。

---

## 1. 工具链（本机已装并验证）

| 组件 | 位置 / 版本 | 状态 |
| --- | --- | --- |
| IDA Pro | `C:\Program Files\IDA Professional 9.3`（含 `procs/sh3.dll`、`idalib`） | 可用，SH-2 按 `sh3` 处理器加载 |
| IDA MCP | `ida-pro-mcp 2.0.0`（`uv tool install` 自 GitHub main） | 已配置到 `C:\Users\AMD\.workbuddy\mcp.json` |
| MCP 服务端 | `C:\Users\AMD\.local\bin\idalib-mcp.exe --stdio` | stdio 握手成功，66 个工具 |
| IDA GUI 插件 | `%APPDATA%\Hex-Rays\IDA Pro\plugins\ida_mcp.py` + `ida_mcp\` | 与 2.0.0 包内文件**逐字节一致**（loader + 24 模块），本就配套 |
| Ymir 调试版 | `D:\CN\Ymir-src-VDP\out\build\Full-x86-64-AVX2-MSVC-Release\apps\ymir-sdl3\ymir-sdl3.exe`（0.4.0-dev） | 命名管道调试 RPC 可用 |
| BIOS | `D:\CN\Ymir-src-VDP\ymir-profile\roms\ipl\bios.bin` | 已复制到本项目隔离 profile |
| 本项目 RPC 客户端 | `tools/debug/ymir_rpc.py` | 纯同步实现，已实机验证 |
| 本项目 MCP 客户端 | `tools/debug/ida_mcp_client.py` | 66 工具、握手/自检通过 |

**为什么不是 Hex-Rays 官方 IDA MCP**：官方文档要求 **IDA 9.4+ 且 idalib 已激活**，本机是 9.3，不兼容。`mrexodia/ida-pro-mcp` 要求 8.3+（9 推荐），其 README 的 Windows 激活命令路径正好是 9.3，且明确推荐 `idalib-mcp`（headless）而非 GUI 插件路线。

```powershell
# 安装 / 激活（已完成，仅作记录）
uv run "C:\Program Files\IDA Professional 9.3\idalib\python\py-activate-idalib.py"
uv tool install --force "ida-pro-mcp @ https://github.com/mrexodia/ida-pro-mcp/archive/refs/heads/main.zip"
```

`ida-pro-mcp --install` 是**交互式**命令，在非交互 shell 里会挂住；本机插件已是同一版本，不需要执行。旧插件已备份在 `temp/reference/ida-plugin-backup/`。

`mcp.json` 内容（WorkBuddy 需在连接器管理页对新服务器点 **Trust** 才会启用）：

```json
{ "mcpServers": { "ida-pro-mcp": {
    "command": "C:\\Users\\AMD\\.local\\bin\\idalib-mcp.exe",
    "args": ["--stdio"] } } }
```

需要 GUI 联动时，把 `command/args` 换成 `ida-pro-mcp --config` 输出的 stdio 段（连 `127.0.0.1:13337/mcp`）；同一会话只启用一个 IDA MCP，避免两套同名工具混淆。

---

## 2. Wachenroeder 项目可直接复用的方法论

`D:\CN\Wachenroeder-CNTool` 已经完整走过这条路，本轮只迁移方法、不搬代码：

- `docs/ymir-debug-workflow.md`：启动参数 `--profile <dir> --disc <cue> --paused --debug-rpc`，管道 `\\.\pipe\ymir-debug-<PID>`，第一条必须是 `instance.ready`，长连接同时处理 response 与 `debug.stopped` 异步事件。
- `analysis/ida-probe.py` + `ida-probe.json`：IDAPython 设 `inf_set_be(True)`、`sh3`、基址 `0x06004000`，对候选地址 `create_insn` 后导出反汇编。
- `analysis/verify-ymir-decoder.ps1` + `ymir-decoder-verification.json`：**黄金验证范式**——在解压函数 `0x060343A0` 入口下断，读 `r4`(源)/`r5`(目标)/`pr`(返回)，在 `pr` 下断继续，把 PowerShell/Python 解码结果与 RAM 里的实际输出逐字节比对并核对 SHA256（`FirstMismatch: -1`，3836 → 14624 字节）。
- `tools/pac_codec.py`：字典/BPE 解压与配对编码器的实现范例。

---

## 3. 命令速查

```bash
# 静态候选扫描（生成 analysis/decompressor-candidates.csv + work/reverse/ida-jobs.json）
python analysis/probe-decompressor.py

# IDA headless：SH-2 大端、按 0x06004000（段基址，注意见 §4.2 的修正）
"/c/Program Files/IDA Professional 9.3/idat.exe" -A -c -psh3 -b600400 \
  -S"D:\CN\Marica-CNTool\analysis\ida-marica-probe.py" \
  "D:\CN\Marica-CNTool\work\reverse\binaries\SEN.BIN"

# 通过 MCP 客户端做概览（不需要 GUI）
python tools/debug/ida_mcp_client.py --self-test
python tools/debug/ida_mcp_client.py --survey unpacked/japan/SEN.BIN --json-out work/reverse/ida-survey.json

# 启动 Ymir 调试版（--debug 打开 tracing，断点/watchpoint 才生效）
"<ymir-sdl3.exe>" --profile "D:\CN\Marica-CNTool\temp\debug\ymir-profile" \
  --disc "D:\CN\Marica-CNTool\rom\Marica - Shinjitsu no Sekai (Japan).cue" \
  --paused --debug-rpc --debug

# 连接现场 / 自动捕获
python tools/debug/ymir_rpc.py --self-test --pid <PID>
timeout 120 python analysis/capture-parser.py --pid <PID> --warmup 8 --max-stops 12
```

> RPC 客户端是**纯同步**的，必须用外层 `timeout` 兜底；watchpoint 未命中时会一直等。

---

## 4. 三轮实证

### 4.1 静态签名：命中了，但**不是**解压器（负结果）

用 Wachenroeder 已确认的 `DecodePS` 前 8 字节（`2F 86 2F 96 2F A6 2F B6` = SH-2 `mov.l r8..r11,@-r15`）扫 6 个可执行文件，得到 5 处「保存 r8–r14」强命中：

| 文件 | 文件偏移 | 假设地址 |
| --- | --- | --- |
| `DEBUG.BIN` | `0x5E88` | `0x06009E88` |
| `LAST.BIN` | `0x3364` | `0x06007364` |
| `OPEN.BIN` | `0x34FC` | `0x060074FC` |
| `SEN.BIN` | `0x32CB8` | `0x06036CB8` |
| `TITLE.BIN` | `0x7138` | `0x0600B138` |

`idat.exe` 按 `sh3`/大端加载后反汇编，**5 处全是同一份软件浮点库例程**（`sts.l macl, @-r15`、`shlr16`、`#h'7FF00000` IEEE 指数掩码、`div0s`/`cmp/pz`）；`SEN.BIN` 另两处是浮点除法。`wachen_exact_16` 和「3 字节大端长度读」模式 **0 命中**。

结论：**「保存大量寄存器」特征太宽泛，不能当解压器证据**。这一步的价值是否证，不是候选清单。

### 4.2 基址校准：抄来的 `0x06004000` 对 Marica 不成立

Wachenroeder 的程序加载在 `0x06004000`，但实机 RAM 快照显示：

- 启动暂停时 PC = `0x20000200`（IPL 复位向量），RAM 全零；
- 继续运行后 PC = `0x060101B8` / `0x060F2A7C`，`0x06004000` 处 **64 字节全零**；
- 取 PC 附近 64 字节做锚，在 6 个 `.BIN` 里 `find()` **全部无匹配**（连前 8 字节也没有）。

说明当前执行的是运行时代码（IPL/自解压/重定位产物），不是某个 `.BIN` 的直接映射。**后续 IDA 分析必须先用实机 RAM 对齐基址**，不能沿用 Wachenroeder 的地址。

### 4.3 实机动态：拿到了数据通路，也确认了 CPU 监视点的边界

一次 12 秒受控运行（`cdblock.trace` + `scu.trace` + RAM 快照）：

- **CD 扇区读取 64 条**，`fad` 150–281；首条 `payload_prefix = 53454741205345474153415455524E20` 即 `"SEGA SEGASATURN "`（IP.BIN）。
- **SCU DMA**：`0x060F0000` → `0x05C00000`（约 23,584 B/帧）、`0x060FC000` → `0x05C0C000`（约 2,936 B/帧），目标是 VDP1 VRAM。
- **压缩数据落点**：CD 扇区 `fad 150` 的内容在 RAM `0x06000C00`；`fad 279` 的 `A0 A8 40 08 E0 C8 A0 A5 …` 在 `0x06089CC`。
- Low Work RAM `0x00200000–0x00280000` 全程全零；High RAM `0x06000000–0x06080000` 有 34,999 非零字节。

Watchpoint 结果（`temp/debug/watchpoint-dma-src.json`、`capture-parser.json`）：

| 地址 | flags | 结果 |
| --- | --- | --- |
| `0x060F0000` | write | 3 次命中，PC `0x2B0` / `0x2664` 全在 **IPL 初始化阶段**；热身进入游戏（PC `0x06002242`）后 **0 命中** |
| `0x06089CC` | read | `exec.reset` 后 **0 命中** |

结论：**这块数据的搬运由 SCU DMA / CD Block 完成，不由 SH-2 CPU 逐字节读写**，所以 CPU watchpoint 抓不到解析循环。下一步的锚点必须是 **DMA 配置代码 / DMA 完成中断 / CD 读取回调**，而不是缓冲区本身。

---

## 5. 本轮自我纠错记录

1. 宽松签名命中被当作解压器 → IDA 反汇编否证（§4.1）。
2. 照搬 Wachenroeder 基址 → 实机 RAM 否证（§4.2）。
3. DMA 源曾误读为 `0x060E0000`，实际是 `0x060F0000`（十进制 101646336），导致首个写监视点设错地址、0 命中。
4. RPC 客户端最初用「每请求一个读线程」+ 内部超时，超时残留线程会吞掉下一个响应；改成单读线程 + 队列后，又在 Windows 命名管道上出现同一 `FileIO` 多线程读写死锁。最终改为**纯同步单线程**、超时交给外层 shell。

---

## 6. 下一步（按优先级，均可直接执行）

1. **确认 DMA 搬的是压缩数据还是解压后像素**：用 `scu.trace.start(capture_data=True)` / `scu.trace.save(directory=...)` 保存 DMA 源数据，与 `analysis/container-blocks.csv` 里的块做 SHA256 / 字节包含比对。
2. **IDA 里定位 DMA 发起方**：先用实机 RAM 与 `.BIN` 做全量滑动匹配确定真实基址，重新建库；再找 SCU DMA 通道寄存器（`0x25FE00xx`）写入点和 DMA 完成中断向量，对它们下断，`regs.read` 抓 `pr` 得到调用者。
3. **套用 Wachenroeder 的黄金验证**：在候选函数入口下断，读 `r4`/`r5`/`pr`；在 `pr` 下断，把 Python 解码结果与 RAM 目标区逐字节比对 + SHA256。只有 `FirstMismatch = -1` 且多个块都通过，才算找到真正的解压器。
4. **配对实现编码器**，回插 ISO、重建镜像、实机画面验收。验收判据：解码输出熵显著低于压缩块、同一例程能解多个不同块、回插后画面与日文原版一致（只有目标区域变化）。
5. ~~仍需解决的老问题：字库 glyph index → 字符映射（翻译前置阻塞项）~~ **已解决并关闭**：盘上 `SEN.BIN` `0x630E8` 自带 1,377 项严格递增的 SJIS 码表，第 N 项即字库 slot N 的码位，`font-map.csv` / `font-code-template.csv` 已按此填满。详见 [ROM 结构](rom-structure.md) 第 4 节。**不再是阻塞项，不要为此安排反汇编工作。**

---

## 7. 证据文件

| 文件 | 内容 |
| --- | --- |
| `analysis/decompressor-candidates.csv` | 12 条静态签名命中及 32 字节上下文 |
| `work/reverse/ida-jobs.json` | 每个二进制的候选偏移 / 假设地址 |
| `work/reverse/ida-disasm-*.json` | 6 个 `.BIN` 的 SH-2 反汇编（`sh3`、大端） |
| `temp/debug/probe-run2.json` | CD 扇区读取、SCU DMA、寄存器、RAM 统计 |
| `temp/debug/ram-*-run2.bin` | High/Low Work RAM 原始快照（不入库） |
| `temp/debug/watchpoint-dma-src.json` | IPL 阶段 3 次写命中现场 |
| `work/reverse/capture-parser.json` | 热身后的自动捕获结果 |
| `docs/file-signatures.md`、`docs/image-export.md` | 前两阶段的容器/格式结论 |

`work/reverse/binaries/` 是可执行文件的**分析副本**，`unpacked/japan/`（原盘解包树）全程只读、未生成任何 `.i64` 或临时文件。

---

## 8. 已知限制

- 本轮**尚未找到**解压函数，也**没有**产出任何可直接编辑的 PNG；这是如实结论，不是待补的形容。
- 官方 CMP / BGCon delta-Huffman / SGA3 / DGT2 已在上一阶段用严格判据排除；本作是自研格式。
- Ymir 调试版是 Wachenroeder 项目的**本机定制编译版**（带命名管道 RPC），官方发行的 Ymir 没有 `mem.peek` / `watchpoint` / `cdblock.trace` 这些 RPC 方法，不能替换。
- 实机动态实验需要用户启动模拟器；脚本只负责连接与捕获，不负责替用户推进剧情/切换场景。
