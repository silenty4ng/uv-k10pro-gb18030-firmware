"""
整合测试：在解释器里跑补丁后镜像里「真实的」draw_text（0x08012834），
验证钩子 + 原 ASCII 路径 + 居中排版能一起工作。

对照：用 Python 参考实现算出每个字符应落在显存的哪一列。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fw_image
import patch
import thumb_emu
from font_dev import Font

DRAW_TEXT = 0x08012834
STRLEN = 0x080002B4
PAGE_BASE_VAR = 0x20000010
FB = 0x20002000


def find_index(f, key):
    b = f.b
    lo, hi = 0, f.h['glyphs']
    while lo < hi:
        mid = (lo + hi) // 2
        k = b[f.h['index_off'] + mid * 4: f.h['index_off'] + mid * 4 + 4]
        if k == key:
            return mid
        if k < key:
            lo = mid + 1
        else:
            hi = mid
    return None


def gb_seq_at(s, i):
    if s[i] < 0x80:
        return s[i:i + 1], 1
    if 0x30 <= s[i + 1] <= 0x39:
        return s[i:i + 4], 4
    return s[i:i + 2], 2


def expect_units(f, s):
    """返回 [(列, 页0 16B, 页1 16B)] 与总宽度（单位）"""
    out = []
    units = 0
    i = 0
    while i < len(s) and s[i] != 0:
        seq, n = gb_seq_at(s, i)
        if len(seq) == 1:
            units += 1
        else:
            units += 2
        i += n
    x = 2 + ((0x7f - 2) - units * 8 + 1) // 2
    i = 0
    while i < len(s) and s[i] != 0:
        seq, n = gb_seq_at(s, i)
        if len(seq) == 1:
            key = bytes(seq) + b'\x00\x00\x00'
        elif len(seq) == 4:
            key = seq
        else:
            key = seq + b'\x00\x00'
        if len(seq) == 1:
            g = f.b  # ASCII 用原厂 7x14，本测试不校验像素，只占位
            out.append((x, b'ASCII', 7))
            x += 8
        else:
            idx = find_index(f, key)
            if idx is None:
                out.append((x, bytes(16), 16))
            else:
                rows = f.words(idx)
                out.append((x, bytes(w & 0xFF for w in rows), 16))
            x += 16
        i += n
    return out


def run(image, font, text):
    flash = bytearray(0x1FF000)
    stock = (patch.ROOT / 'uv-k10pro-gb18030-l1-font' / 'stock_font.bin').read_bytes()
    flash[0x56300:0x56300 + len(stock)] = stock
    flash[0x0D7000:0x0D7000 + len(font.b)] = font.b
    e = thumb_emu.Thumb(bytes(image), fw_image.LOAD_ADDR, bytes(flash), flash_base=0)
    e.r[13] = 0x20008000
    s_addr = 0x20000100
    for k, b in enumerate(text + b'\x00' * 4):
        e.write(s_addr + k, 1, b)
    e.write(PAGE_BASE_VAR, 4, FB)
    e.write(0x20008000, 4, 8)      # unit
    e.write(0x20008004, 4, 1)      # centered
    e.r[0], e.r[1], e.r[2], e.r[3] = s_addr, 2, 0x7f, 0
    stop = 0x0000DEAE
    e.r[14] = stop | 1
    e.pc = DRAW_TEXT
    steps = 0
    while (e.pc & 0xFFFFFFFE) != stop:
        steps += 1
        if steps > 500000:
            raise RuntimeError('步数超限 pc=%08X' % e.pc)
        pc = e.pc & 0xFFFFFFFE
        if pc == thumb_emu.NOR_READ:
            e.call_nor_read()
            continue
        if pc == STRLEN:
            p = e.r[0]
            n = 0
            while e.read(p + n, 1):
                n += 1
            e.r[0] = n
            e.pc = e.r[14] & 0xFFFFFFFE
            continue
        e.step()
    return bytes(e.read(FB + k, 1) for k in range(256)), steps


def main():
    img, code, code_addr, consts, ver, labels = patch.build()
    font = Font(patch.FONT.read_bytes())
    text = b'\xd6\xd0A\x82\x35\x8f\x33'   # 中 + A + 一个 4 字节字
    fb, steps = run(img, font, text)
    page0 = fb[:128]
    page1 = fb[128:256]
    exp = expect_units(font, text)
    ok = True
    for x, want0, width in exp:
        if want0 == b'ASCII':
            continue
        got0 = page0[x:x + 16]
        if got0 != want0:
            ok = False
            print('  列 %d 不符: %s != %s' % (x, got0.hex(), want0.hex()))
        else:
            print('  列 %2d 字形一致 (%d 列宽)' % (x, width))
    # 4 字节字符应占 16 列，且后面没有多余字符
    widths = [w for _, _, w in exp]
    total = max(x + w for x, _, w in exp)
    print('字符数 %d，总宽 %d px，运行 %d 步' % (len(exp), total - 2, steps))
    print('ASCII 段非零字节数:', sum(1 for b in page0 if b))
    print('结论:', 'OK' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
