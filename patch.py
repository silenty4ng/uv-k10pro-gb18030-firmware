"""
生成「GB18030 字库 + 新取字路径」的 K10Pro 固件（v8.01.53）。

改动点（仅两处，都在 0x0801299C 的文本绘制函数里）：
  1) 0x080129EE  cmp r0,#0xA1  ->  cmp r0,#0x81
     让 0x81–0xA0 引导的 GBK 双字节也进字库分支（原逻辑当 ASCII 丢掉）。
  2) 0x080129FC 起 52 字节的「算偏移 + 两次 flash 读」替换成
     bl draw_gb / b 循环尾部；新取字代码追加在镜像末尾 0x0801D9A0。

未改动：ASCII 7×14 路径、居中/左对齐排版、页缓冲约定、原厂字模。
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fw_image
import gb_decoder
from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / 'K10PRO中文_v8.01.53_publish.bin'
FONT = ROOT / 'uv-k10pro-gb18030-l1-font' / 'gb18030_l1_font_k10.bin'
OUT = ROOT / 'K10PRO中文_v8.01.53_gb18030.bin'

LEAD_CMP = 0x080129EE
CENTER = 0x080129D4
CENTER_END = 0x080129E8
HOOK = 0x080129FC
HOOK_END = 0x08012A30      # 原代码 0x08012A30 是 b 0x08012B66，保留
LOOP_TAIL = 0x08012A6E


def assemble_stub(code_addr):
    src = '''
      ldr  r1, [sp, #0xc]
      ldr  r2, [sp, #0x14]
      adds r2, r2, r5
      bl   #%d
      b    #%d
    ''' % (code_addr, LOOP_TAIL)
    ks = Ks(KS_ARCH_ARM, KS_MODE_THUMB)
    enc, cnt = ks.asm(src, HOOK)
    return bytes(enc)


def assemble_center(center_addr):
    src = '''
      ldr  r0, [sp, #0x14]
      mov  r1, r5
      mov  r2, r4
      ldr  r3, [sp, #0x38]
      bl   #%d
      uxtb r4, r0
      b    #%d
    ''' % (center_addr, CENTER_END)
    ks = Ks(KS_ARCH_ARM, KS_MODE_THUMB)
    enc, cnt = ks.asm(src, CENTER)
    return bytes(enc)


def build():
    publish = SRC.read_bytes()
    image, ver = fw_image.unpack(publish)
    img = bytearray(image)
    code_addr = fw_image.LOAD_ADDR + len(image)
    assert code_addr % 4 == 0, hex(code_addr)

    code, labels, bad, consts = gb_decoder.assemble(code_addr, FONT)
    if bad:
        raise SystemExit('汇编里出现 32 位 Thumb-2 指令：%r' % (bad,))

    # 1) 首字节阈值
    off = LEAD_CMP - fw_image.LOAD_ADDR
    old = bytes(img[off:off + 2])
    if old != b'\xa1\x28':
        raise SystemExit('首字节比较指令不符合预期：%s' % old.hex())
    img[off:off + 2] = b'\x81\x28'

    # 2) 居中：按显示宽度（4 字节字符算 2 个单元）而不是字节数
    off = CENTER - fw_image.LOAD_ADDR
    end = CENTER_END - fw_image.LOAD_ADDR
    if bytes(img[off:off + 2]) != b'\x0e\x99':
        raise SystemExit('居中分支首指令不符合预期：%s' % bytes(img[off:off + 2]).hex())
    cstub = assemble_center(labels['center_calc'])
    assert len(cstub) <= end - off, (len(cstub), end - off)
    img[off:end] = cstub + b'\x00' * (end - off - len(cstub))

    # 3) 取字钩子
    off = HOOK - fw_image.LOAD_ADDR
    end = HOOK_END - fw_image.LOAD_ADDR
    stub = assemble_stub(labels['draw_gb'])
    assert 0 < len(stub) <= end - off, (len(stub), end - off)
    img[off:end] = stub + b'\x00' * (end - off - len(stub))

    # 4) 追加解码器
    img += code

    return bytes(img), code, code_addr, consts, ver, labels


def main():
    img, code, code_addr, consts, ver, labels = build()
    out = fw_image.pack(img, ver)
    OUT.write_bytes(out)

    # 校验：解包回来，除补丁点外应与原镜像一致，且解码器落在预期地址
    back, v2 = fw_image.unpack(out)
    base, _ = fw_image.unpack(SRC.read_bytes())
    diffs = [i for i in range(min(len(base), len(back))) if base[i] != back[i]]
    print('镜像        原 %d B -> 新 %d B (+%d)' % (len(base), len(back), len(back) - len(base)))
    print('版本串      %s' % ver.decode())
    print('补丁点      0x%08X(cmp) 0x%08X–0x%08X(居中) 0x%08X–0x%08X(取字)' % (
        LEAD_CMP, CENTER, CENTER_END - 1, HOOK, HOOK_END - 1))
    print('解码器      0x%08X, %d B' % (code_addr, len(code)))
    print('差异字节数  %d（应只落在补丁点与追加区）' % len(diffs))
    print('输出文件    %s (%d B)' % (OUT.name, len(out)))
    stray = [d for d in diffs if d < len(base) and not (
        fw_image.LOAD_ADDR + d == LEAD_CMP or fw_image.LOAD_ADDR + d == LEAD_CMP + 1
        or CENTER <= fw_image.LOAD_ADDR + d < CENTER_END
        or HOOK <= fw_image.LOAD_ADDR + d < HOOK_END)]
    if stray:
        print('  !! 意外差异', [hex(fw_image.LOAD_ADDR + s) for s in stray[:8]])
    else:
        print('  差异全部落在预期位置')
    # 断言新镜像里确实是编好的代码
    start = code_addr - fw_image.LOAD_ADDR
    if back[start:start + len(code)] != code:
        raise SystemExit('解码器未正确落盘')
    print('  解码器字节一致')


if __name__ == '__main__':
    main()
