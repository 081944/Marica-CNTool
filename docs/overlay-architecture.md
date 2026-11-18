# 多程序覆盖（overlay）架构

> **最新现场结果**：OPEN 是开头角色介绍，不是对白。SEN 中已截获
> `0x06003E2C(r4=103)` → `PCM0103.AIF`；旧 `0x0600FB5C` 是 FACE 路径，
> 旧代码洞实际被游戏使用。下文关于第一版补丁可用性的判断已被
> [字幕现场记录 §11](subtitle-hook.md#11-2026-11-09-ymir-对白现场调试旧方案作废) 取代。

> 结论先行：**Marica 不是单一可执行文件**。它把 7 个程序轮流加载到同一个地址
> `0x06002000`，每个界面对应其中一个。任何按文件偏移计算的补丁地址，只在
> 对应的那一个程序里成立。字幕 hook 之前"打了但没反应"，根因就在这里。

## 1. 七个程序

| 文件 | 大小 | 加载基址 | 作用 |
| --- | --- | --- | --- |
| `BOOT.BIN` | 38,008 | 运行时被覆盖，未取到 | 启动器 |
| `OPEN.BIN` | 200,764 | `0x06002000` | 开场 |
| `TITLE.BIN` | 473,088 | `0x06002000` | 标题 / 菜单 |
| `SEN.BIN` | 501,908 | `0x06002000` | 剧情场景（B01–B66） |
| `FIELD.DAT` | 66,481 | 未验证 | 地图 / 场景数据 |
| `LAST.BIN` | 200,736 | `0x06002000` | 结局 |
| `DEBUG.BIN` | 249,856 | 未验证 | 调试 |

`FIELD.DAT` 与 `DEBUG.BIN` 里**没有** `PCM0000.AIF` 字符串，也就没有语音文件名的
构造代码——它们不负责播语音。

## 2. 怎么确认当前跑的是哪一个

文件头不足以区分：`OPEN.BIN`、`LAST.BIN`、`TITLE.BIN`、`DEBUG.BIN` 的前 8 字节
**完全一样**（`2fe62fd62fc62fb6`），只有 `SEN.BIN` 是 `...2fb64f22`。

用 2 KiB 指纹比对才可靠：

```python
live = rpc.peek(0x06002000, 2048)
for name in ('BOOT.BIN','DEBUG.BIN','OPEN.BIN','TITLE.BIN','SEN.BIN','LAST.BIN','FIELD.DAT'):
    d = (JAPAN / name).read_bytes()[:2048]
    same = sum(1 for i in range(len(d)) if d[i] == live[i])
```

实测两次采样：

| 时刻 | 内存 `0x06002000` 匹配 |
| --- | --- |
| 开场、室内场景 | `OPEN.BIN` 2048/2048 |
| 更早某刻 | `SEN.BIN` 64/64 |

同一次会话里两者都出现过，证实是**运行时切换**，不是加载失败。

## 3. 各程序的语音构造器

每个 overlay 都有一份自己的「数字 → `PCMdddd.AIF`」代码，位置各不相同。
定位方法：从 `PCM0000.AIF` 字符串出发，找引用它的 `mov.l @(disp,PC)`，反推基址，
再从引用点往前找 `sts.l pr,@-r15` 加一串 `mov.l Rm,@-R15` 的序言。

| 程序 | 字符串偏移 | 构造器入口 |
| --- | --- | --- |
| `OPEN.BIN` | `0x1822C` | **`0x06003388`** |
| `TITLE.BIN` | `0x2296F` | **`0x06004688`** |
| `SEN.BIN` | `0x33BCF` | **`0x06003BE4`** |
| `LAST.BIN` | `0x18070` | **`0x060030E0`** |
| `BOOT.BIN` / `DEBUG.BIN` | 无 | — |

四个程序的基址全部反推为 `0x06002000`，互相印证。

一键重建这份表：

```bash
python tools/analyze-programs.py --json work/build/data/program-map.json
```

## 4. 文本渲染器只在 SEN.BIN

用渲染器序言字节 `6053D32E2FE62FD62FC62FB62FA62F966A632F864F22` 逐个搜索：

| 程序 | 渲染器 | 字库基址 `0x060CE000` 引用 |
| --- | --- | --- |
| `SEN.BIN` | `0x06004ECA` | 1 处 |
| `OPEN.BIN` / `TITLE.BIN` / `LAST.BIN` / `DEBUG.BIN` | 无 | 0 处 |

结论：**只有 SEN 场景有能力按码表逐字绘制文本**。标题、开场、结局里的字
大概率是预渲染图片。这意味着字幕功能天然只能落在 SEN 场景，其他场景需要
另写渲染路径（VDP1 精灵或 VDP2 位图），不在当前范围内。

## 5. 对已有补丁的影响

`tools/patch-subtitle-hook.py` 打的是 `SEN.BIN 0x0600FB5C`，运行时验证过补丁字节
确实在内存里（`d001 402b 0009`），但只要当前场景是 `OPEN.BIN`，`0x0600FB5C`
属于另一份代码，永远不会执行——所以「没有任何字幕出现」是**场景不对**，
还不能排除补丁自身的问题。续查发现第一版 PR 恢复顺序错误且未保护 r2/r3，
现已修复并通过执行模拟验证，见 [字幕方案 §10](subtitle-hook.md#10-2026-11-09-续查先修执行正确性再验证画面)。

要验证必须走到 **SEN 场景**（剧情过场），并且确认运行时指纹是 `SEN.BIN`。

## 6. 调试环境（已打通）

| 项 | 值 |
| --- | --- |
| 模拟器 | `E:\HH\Ymir-src-VDP\out\build\Wachenroeder-RPC-Release\apps\ymir-sdl3\Release\ymir-sdl3.exe` |
| profile | `tools/debug/profiles/ymir-marica`（含 BIOS，`[Cartridge] Type='None'`） |
| 启动 | `-d <cue> -p <profile> -R`（`-R` 开 RPC，`-P` 启动即暂停） |
| 管道 | `\\.\pipe\ymir-debug-<PID>`，**独占**，同一时刻只能有一个客户端 |
| 能力 | `breakpoint.*` / `mem.peek` / `mem.poke` / `regs.read` / `exec.*` / `input.set` / `cdblock.trace.*` / `vdp1.snapshot.save` |

现成脚本：

| 脚本 | 用途 |
| --- | --- |
| `tools/debug/ymir_cmd.py` | 发单条 RPC 请求 |
| `tools/debug/marica-probe.py` | 自动按键推进，命中即停 |
| `tools/debug/marica-watch.py` | 后台轮询，命中自动 dump 现场 |
| `tools/debug/marica-cdwatch.py` | 监控 CD 读取，标出 `PCM*.AIF` 加载时刻 |
| `tools/debug/capture_ymir_window.ps1` | 抓窗口画面（`PrintWindow`，不抢焦点） |
| `tools/debug/ymir-press.ps1` | 单次按键（保持一条连接，避免连跳） |

### 断点是否有效的自检

断点工具本身要先验证，否则"没命中"毫无信息量。做法：暂停后读 PC，就在该地址
设断点，再 continue——应当立刻命中、`stop_sequence` 加一。

已实测通过（`stop_sequence` 0 → 1）。

### 管道独占

RPC 只有一个客户端。后台监听器运行时，第二个连接会报
`OSError: [Errno 22] Invalid argument`。要先停监听器再单独查询。

## 7. 当前状态与下一步

已完成：

- 7 个 overlay 的基址、语音构造器位置全部定位并写入 `work/build/data/program-map.json`
- 确认渲染器与字库引用仅存在于 `SEN.BIN`
- 调试链路（断点、读内存、按键、抓图、CD trace）全部可用

未完成：

1. **走到 SEN 场景复验补丁**。当前补丁只对 SEN 有效，需要运行时指纹为 `SEN.BIN`
   时触发语音，读计数器 `0x0607C3E8` 与画面。
2. **确认语音构造器的调用者**。`0x06003BE4` 是「构造文件名」，真正发起播放的是
   它的调用者；hook 放在调用者处能同时拿到 voice id 与播放时机。
3. **其余 overlay 的字幕方案**。`OPEN`/`TITLE`/`LAST` 无文本渲染器，若也要字幕，
   只能自绘 VDP1 精灵，属独立工程。
4. **开场无语音的疑问**。在 `OPEN.BIN` 场景做过 3 次 CD trace，扇区读取为 0，
   说明那一段没有从光盘加载语音；需确认开场是否本来就没有语音。

## 8. 复现命令

```bash
# 1. 起模拟器（另开终端）
"E:/HH/Ymir-src-VDP/out/build/Wachenroeder-RPC-Release/apps/ymir-sdl3/Release/ymir-sdl3.exe" \
  -d "work/build/final/Marica-CN.cue" -p "tools/debug/profiles/ymir-marica" -R -P

# 2. 认当前程序
python tools/analyze-programs.py

# 3. 断点 + 监听
python tools/debug/ymir_cmd.py --pid <PID> --method breakpoint.set \
  --params '{"target":"sh2.master","address":"0x06003388"}'
python tools/debug/marica-watch.py --pid <PID> --seconds 200
```
