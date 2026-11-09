# 镜像重建规范（BIN/CUE）

工具：`tools/build-disc-image.py`、`tools/mode1_ecc.py`、`tools/verify-disc-build.py`，
一键入口 `tools/build-release.py`。做法对齐参考项目 `Wachenroeder-CNTool`：
**不重排 ISO、不搬家文件、只原地覆盖数据轨，再重算 Mode 1 校验码**。

## 为什么必须原地覆盖

游戏不是通过 ISO 文件系统 API 读资源，而是按 **FAD（固定帧地址）** 直接读扇区
（`tools/disc_map.py` 实测：1,956 次读取映射到 1,929 个扇区，逐字节验证 0 不符）。
一旦移动文件或搬动目录记录，引擎缓存里的地址就全部失效。因此：

- 每个译文文件必须写回**它原来的 LBA**；
- 翻译资源输出尺寸必须**等于原尺寸**；
- 唯一受控例外是 [DRAM 加载器](dram-loader.md) 的 BOOT 追加：仍在原 19 扇区内，
  只更新原目录记录的两个长度字段，不移动 LBA 或记录位置；
- 只有 BOOT 与指定 MDRS 载荷逐字节配对通过，构建器才允许该例外。

2026-11-10 当前构建修改 28 个文件：27 个文本模块保持原尺寸，BOOT 在原分配扇区内
追加加载器。MAC 文本逐操作数重建并重定位分支，固定界面字符串按原槽位补齐。
共享中文字库已扩至 2,280 槽，随字幕一起装入 DRAM；盘内旧字库恢复原盘内容。

## 流程

```
python tools/build-release.py --out-dir work/build/final-verified
```

入口依次完成译文汇总、共享字库、MDRS v2、完整文本反写、原生函数补丁、BOOT、
SH-2 测试、资源审计、明确列出的文件暂存、BIN/CUE 和成品回读。
正文或语音有待翻译项时停止。历史 `work/build/japan/` 中未被列入暂存的试验文件
不会进入镜像。具体结果见 [打包验收记录](release-validation.md)。

## Mode 1 / 2352 扇区

覆盖 user data 会让扇区失效，必须重算三层结构：

| 偏移 | 长度 | 内容 |
| --- | --- | --- |
| `0x000` | 12 | sync `00 FF×10 00` |
| `0x00C` | 4 | 地址（分/秒/帧 BCD）+ mode `0x01` |
| `0x010` | 2048 | user data |
| `0x810` | 4 | EDC：`0x000–0x80F` 的 CRC-32，小端 |
| `0x814` | 8 | 保留 0 |
| `0x81C` | 172 | ECC P（86×24，step 86） |
| `0x8C8` | 104 | ECC Q（52×43，step 88，源含 P） |

要点（`tools/mode1_ecc.py`）：

- ECC 的码字起点是**地址域 `0x00C`**，P 覆盖 `0x00C–0x81B`、Q 覆盖 `0x00C–0x8C7`；
- 地址按实际值参与运算，**不置零**（置零是 Mode 2 的写法，用错会全校验失败）；
- 反查表键是 `i ^ F[i]`，写成 `F[i]` 会得到"看着像但不是"的校验值；
- 地址的帧号 = `LBA + 150`（150 帧预间隙）。

自检：`python tools/mode1_ecc.py verify-raw "<原盘 Track 1>.bin" --step 997 --limit 300`
必须 `bad 0`——原盘本身就是合格的 Mode 1 盘，这是算法正确性的唯一可信基准。

## 产物

| 路径 | 说明 |
| --- | --- |
| `work/build/temp/track01-patched.bin` | 覆盖后的数据轨中间件（可删） |
| `work/build/final/Marica-CN.bin` | 644,763,168 B / 274,134 帧 / 2 轨（数据轨 + CD-DA） |
| `work/build/final/Marica-CN.cue` | `TRACK 01 MODE1/2352 INDEX 01 00:00:00`、`TRACK 02 AUDIO INDEX 00 60:45:09 / INDEX 01 60:47:09` |
| `work/build/final/build-manifest.json` | 源 CUE、每个文件的 LBA/尺寸/扇区/MD5、回读结果、输出轨表 |

CUE 里的音轨起点由帧数算出（数据轨 273,384 帧），音轨文件自带 150 帧预间隙，
所以 `INDEX 00` 与 `INDEX 01` 相差正好 00:02:00，与原盘 CUE 语义一致。

## 验证项（`verify-disc-build.py`）

| 项目 | 断言 |
| --- | --- |
| 轨结构 | 2 轨、总帧数与源盘相同 |
| 音频 | 成片 BIN 里的音轨与源 `Track 2.bin` 位对位相同 |
| 译文文件 | 从成片 ISO 树读出 28 个暂存文件，MD5 与构建记录一致 |
| 未改文件 | 最终回读抽样 60 个，与 `unpacked/japan/` 一致 |
| 字库 | MDRS v2 中 63,840 B 共享字库与 `font-16x14-cn.bin` 相同 |
| 文本 | 5,316 条译文在最终重定位地址逐条核对编码后的 SHA256 |
| 扇区 | 3,707 个被改文件扇区 EDC/ECC 全过，载荷和目录另行检查；整轨抽样无坏扇区 |

最终文本核对包含控制符记录，不再因控制符跳过。MAC 入口、412 个条件分支、
指令数量和操作码也在反写后核对。

## 常见失败

| 报错 | 原因 |
| --- | --- |
| `size ... != original ...` | 译文变长且没走槽位/reflow 模式，或改了字库窗口大小 |
| `needs N sectors, disc reserves M` | 同上，文件跨出了原分配区 |
| `ISO record moved` | 有人动过 `analysis/file-manifest.csv` 或手工改了目录 |
| `patched sectors fail EDC/ECC` | 扇区重写漏了（例如只写了数据没走 `rewrite_sector`） |
| `audio tracks differ` | 拼轨顺序错，或音轨被当成数据轨处理 |

## 与参考项目的对应关系

| Wachenroeder | Marica |
| --- | --- |
| `chd-disc-tool rewrite-ecc` / `verify-raw` | `tools/mode1_ecc.py rewrite-ecc` / `verify-raw` |
| `build-disc-image.py`（`patch_data_track` + `verify_patched_iso`） | `tools/build-disc-image.py` |
| `verify-translation-build.py`（从 BIN 回读资源） | `tools/verify-disc-build.py` |
| `build-full-translation.ps1` | `tools/build-release.py` |

差异只有两处：参考项目的源盘是 CHD，要先 `extract_cue_bin` 拆轨；Marica 本来就是
CUE + 2 BIN，直接读。参考项目会按需把放大的 PAC 挪到空闲区，Marica 由于
「等长 + 固定 FAD」两条约束，一律原地覆盖，不做搬迁。
