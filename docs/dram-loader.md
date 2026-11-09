# Marica CD → DRAM 启动加载器

2026-11-10，正式 BIN/CUE 已从光盘冷启动并读入完整 MDRS v2，
275,878 B DRAM 内容逐字节匹配，CRC 通过，后续真实语音字幕正常。
本页下方的探针测试作为历史证据保留；最新完整验收见 [打包验收记录](release-validation.md)。

## 真实启动链与 Hook

`BOOT.BIN` 实际驻留于 **0x060F0000**。原盘 BOOT 的前 64 字节在该地址匹配，
IDA 以 SH-2、大端、该基址分析，调用链与 Ymir 寄存器一致：

1. `0x060F0010` 从字面量 `0x060F00EC` 装入 r14，原值 `0x06002000`。
2. `0x060F0072` 读取覆盖程序；首次为 `TITLE.BIN`。
3. `0x060F0076 jsr @r14`，延迟槽为 nop，PR=`0x060F007A`。
4. 覆盖程序入口为 `0x06002000`，同一入口之后也用于 OPEN、SEN 等程序。

**选定 Hook：只把 BOOT 文件偏移 0xEC 的四字节指针改为 0x060F9478。**
新增加载器追加在 BOOT 原文件尾部，从原尺寸 38008 B 后开始。
带 CRC 的加载器为 660 B，BOOT 新尺寸 38668 B，仍在原来的 19 个扇区
（38912 B）内，余下 244 B。保留 LBA 128，不移动目录记录或其他文件，
只更新 BOOT 原目录记录中的大端、小端文件长度。

加载器保存 r0–r13、PR、SR；暂时屏蔽中断，独占 CD 命令接口。
返回前恢复这些寄存器，设置 r14=`0x06002000` 并尾跳原入口。
原本应传给覆盖程序的 r14 正是这个值。后续 BOOT 调度继续使用原入口，
所以此加载器只执行一次，不需要每次语音或换场景重复读盘。

### 旧方案撤销

- BOOT 不是 `0x06004000`；旧地址不能作为补丁依据。
- BOOT 文件 `0x70AC–0x8F7E` 的零区是活跃状态区，包含 CD 库状态等；
  静态字面量有大量真实引用，禁止作为代码洞。
- 最初捕获的 `0x06002000` 内容是 TITLE；只有比对每个覆盖程序指纹后，
  才能判断当前运行的是 SEN、TITLE 或其他程序。
- 旧文档中从 BOOT 入口直接 bsr 到远处洞的设想还超出 SH-2 分支范围，
  且 PR 的返回值应计入延迟槽，不能继续沿用。

## 光盘传输与载荷校验

目的地址为未缓存 DRAM `0x22400000`。卡 ID 在 `0x24FFFFFF`：
加载器识别 5A / 5C；动态测试只覆盖了 4MB 卡，1MB 卡仍待验证。
无卡或超时进入失败返回，不设置校验通过标记。

CD 命令时序：终止旧读取、重置选择器并等待 ESEL、配置过滤器和连接、
设置 2048 字节扇区、通过绝对 FAD 播放数据。
每扇区查询分区实际数量，Get and Delete 一个扇区，等待 DRDY，
从 `0x25818000` 做 512 次 32 位读并写入 DRAM，结束传输并等待 EHST。
每条命令等待 CMOK，所有轮询有次数上限。

CR4 响应必须在首次确认时保存；实测再次读取会丢失分区数量响应，
误判一直没有数据。命令拒绝状态是 FF，01 是正常 pause，不能当错误位。

正式载荷仍位于 LBA `273234`，即 FAD `273384`，最多 **150 扇区 / 307200 B**。
此前生成器曾误用 `300 * 2048` 作上限，本轮已改为 `150 * 2048`。

完整传输后，SH-2 校验 MDRS 魔数、版本与 64 B 头长度、数据末端与构建长度，
再计算 `[64, payload_size)` 的 CRC32，与头部 +40 的 CRC 比较。
只有通过后，加载器自有状态区才写 `MDRV`（0x4D445256）。
原始扇区搬运探针的 `MDRO` 只代表传输完成，不能当作正式载荷已校验。
加载器状态地址由构建报告输出，属于追加代码自身，不占游戏 BSS。

## 实测证据

| 检查 | 结果 / 证据 |
| --- | --- |
| 临时入口真实读盘 4 KiB | 全部字节相同，r0–r15 / PR / SR / MACH / MACL / GBR / VBR 保持；入口已恢复。`temp/debug/cd-dram-loader/report.json` |
| BOOT 指针 Hook，真实读盘 4 KiB | 通过；TITLE 指纹、PR、r14 与原流程一致。`temp/debug/boot-dram-hook/2-sectors/report.json` |
| BOOT 指针 Hook，真实读盘 300 KiB | 150 扇区逐字节一致；SHA256=`37fce82f34b1a0820b6fb608a2de596c965458137365e7496cef06f6c3f527c1`。`temp/debug/boot-dram-hook/150-sectors/report.json` |
| 加载后切场景 | TITLE → OPEN 正常读取，DRAM 300 KiB 保持。`temp/debug/boot-dram-hook/post-load-scene.json` |
| SH-2 CRC 正例与反例 | 正常通过；翻转正文一字节、魔数错误、长度错误均拒绝；寄存器与现场恢复。`temp/debug/boot-dram-hook/crc/report.json` |
| 满容量 CRC | 300 KiB 的同样四种检查全部通过。`temp/debug/boot-dram-hook/crc/307200-bytes/report.json` |

以上真实读盘测试读取原盘 SEN.BIN 的已知扇区，便于逐字节对照。
CRC 测试使用调试器预置的 MDRS 数据，执行加载器中未修改的校验指令，
仅跳过已单独验证的 CD 传输阶段。不能把两项拼称为已完成正式 MDRS 写盘冷启动。
这些早期测试使用运行内存注入。随后已完成正式改盘冷启动，见
`temp/debug/release-coldboot/report.json`，其中 `debugger_memory_writes=false`。

## 构建接线

- `tools/dram_cd_loader.py`：绝对 FAD 加载器、MDRS 静态校验、BOOT 指纹和受控追加。
- `tools/patch-dram-loader.py --payload <payload.bin>`：准备 BOOT 构建中间文件及报告。
- `tools/build-disc-image.py --dram-payload <payload.bin>`：要求 BOOT 与该载荷逐字节匹配，
  才允许 BOOT 尺寸增加；更新原目录长度，保持 LBA/扇区数量，重算目录和数据校验。
  载荷写入后会逐扇区回读与校验。
- `tools/verify-disc-build.py`：从最终镜像回读载荷 CRC、SHA256、BOOT 配对及相关扇区。
- `tools/test-dram-cd-loader.py`：5 项边界测试通过，不生成镜像。

`build-release.py` 已切换到共享字库和韩文化字幕生命周期，包含完整反写、
运行时测试、镜像构建与成品回读，不再使用已禁用的旧 Hook。

## 验收状态

1. 完整 MDRS v2 和匹配 BOOT 已生成，载荷位于保留的 135 个扇区。
2. 改盘冷启动读取、CRC 和 TITLE → OPEN → SEN 后保留已验证。
3. 共享字库重定向、音频头摘要与语音编号组合查询、时间轴与清屏已接入。
4. Ymir 前几句真实字幕显示正常；全流程通关、实机、读档与错误恢复仍需后续回归。

当前交付以 4 MiB 扩展卡为测试配置；1 MiB 卡未作动态验收。
