# fwpatch

UV-K10Pro（K10PRO_CHI v8.01.49）固件补丁工具：让文本绘制函数支持 **GB18030 L1 中文字库**，包括原厂逻辑会当作 ASCII 丢掉的 `0x81–0xA0` 引导双字节，以及 4 字节码位。

原厂字模、ASCII 7×14 路径、排版逻辑均保持不变；补丁只替换三小段代码，并把新的取字解码器追加到裸镜像末尾。

## 文件

| 文件 | 作用 |
| --- | --- |
| `font_dev.py` | 把字库源码的「行字」布局转成设备所需的「列页」布局（32B/字），写入布局标记并自检 |
| `fw_image.py` | publish.bin 解包 / 回封：128 字节循环 XOR 混淆 + CRC16/XMODEM |
| `gb_decoder.py` | 用 Keystone 汇编 `center_calc` / `draw_gb` / `decode_glyph` / `rec_offset`，从字库头读取常量 |
| `patch.py` | 主流程：校验原固件 → 打三个补丁点 → 追加解码器 → 回封并校验输出 |
| `thumb_emu.py` | 最小 ARMv6-M Thumb 解释器，实现解码器用到的 16 位指令，用于无真机验证 |
| `test_decoder.py` | 在解释器里跑解码器，与 Python 参考实现逐字节比对 |
| `test_integration.py` | 在解释器里跑补丁后的完整 `draw_text`，验证钩子、ASCII 路径和居中排版协同工作 |

## 依赖

- Python 3.9+
- `pip install keystone-engine capstone`

上级目录（`fwpatch/` 的父目录）需要预先放好：

- `K10PRO_CHI_v8.01.49_publish.bin` — 原厂升级包（只读输入）
- `uv-k10pro-gb18030-l1-font/` — 字库工程目录，至少需要
  - `gb18030_l1_font.bin`（未转换的源字库）
  - `stock_font.bin`（原厂字模，测试用）
  - `gb18030_l1_font_k10.bin`（由 `font_dev.py` 生成）

## 使用

所有命令都在 `fwpatch/` 目录下执行。

**1. 转换字库布局**（若 `gb18030_l1_font_k10.bin` 已存在可跳过）：

```bash
python font_dev.py
```

默认读取 `../uv-k10pro-gb18030-l1-font/gb18030_l1_font.bin`，输出到同目录的 `gb18030_l1_font_k10.bin`。也可以显式指定路径：

```bash
python font_dev.py <源.bin> <输出.bin>
```

字库需烧写到 `0x0D7000` 起始的 flash 区域；转换后 header `+0x48` 的布局标记置 1，刷机程序可据此拒绝未转换的字库。

**2. 生成补丁固件**：

```bash
python patch.py
```

输出 `../K10PRO_CHI_v8.01.49_gb18030.bin`，并打印镜像大小、版本串、补丁地址、解码器地址、差异字节数等校验信息。若差异落在预期位置之外会给出 `!! 意外差异` 警告。

**3. 刷机**：将生成的固件按常规升级方式刷入，字库写入 `0x0D7000`。刷机有变砖风险，请自行确认地址与备份。

## 验证

```bash
python test_decoder.py        # 5 个码位：2 字节、4 字节、0x81 引导、未收录字
python test_integration.py    # 补丁后 draw_text 的整段渲染
```

镜像解包/回封一致性检查：

```bash
python -c "import fw_image; print(fw_image.self_test('../K10PRO_CHI_v8.01.49_publish.bin'))"
```

## 技术细节

镜像装载地址 `0x08000000`；publish.bin 格式为 `XOR(buf) + CRC16(buf)`（CRC 小端，覆盖混淆后的字节），版本串插在裸镜像 `0x2000` 处，共 16 字节。解包后裸镜像 120,812 B。

补丁点（位于 `0x08012834` 的文本绘制函数内）：

- `0x08012886`：`cmp r0,#0xA1` → `cmp r0,#0x81`，使 `0x81–0xA0` 引导的双字节也进入字库分支
- `0x0801286C–0x0801287F`：居中计算改为按显示宽度（4 字节字符算 2 个单元），而非按字节数
- `0x08012894–0x080128C7`：原 52 字节的「算偏移 + 两次 flash 读」替换为 `bl draw_gb` + `b 0x080129FE`

新代码追加在镜像末尾 `0x0801D7EC`（4 字节对齐）。解码器复用固件自带的 flash 读取例程 `0x08017CD0`（`r0=源地址, r1=目标, r2=长度`），直接读取 `0x0D7000` 处的字库，不占用额外 RAM 缓冲。

调用约定（与设备页补丁约定，非 AAPCS）：

```
draw_gb(r0=b1, r1=x2, r2=&str[i], r4=x, r5=i, r6=页缓冲1, r7=页缓冲2)
返回 r4=x2, r5=i+已消费字节数（2 或 4），r6/r7 不变
```

字形直接写入 `r6+x` 与 `r7+x` 的 16 列（页0/页1）；字库记录用「基准字 + 异或差分」压缩，`decode_glyph` 递归深度不超过 2。字库索引的偏移定位使用检查点表，避免线性扫描。
