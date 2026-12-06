"""在解释器里跑补丁里的解码器，与 Python 参考实现逐字节比对。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import gb_decoder
import thumb_emu
from font_dev import Font

FONT = Path(__file__).resolve().parent.parent / 'uv-k10pro-gb18030-l1-font' / 'gb18030_l1_font_k10.bin'
CODE_ADDR = 0x0801D7EC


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


def expected(f, seq):
    key = bytes(seq[:4]) + b'\x00' * 4 if len(seq) < 4 else bytes(seq[:4])
    if seq[0] < 0x81:
        raise ValueError('ASCII 不走这条路')
    if len(seq) >= 4 and 0x30 <= seq[1] <= 0x39:
        key = bytes(seq[:4])
    else:
        key = bytes(seq[:2]) + b'\x00\x00'
    idx = find_index(f, key)
    if idx is None:
        return None
    return f.words(idx)


def run_case(code, f, seq, x=0, i=0, entry=CODE_ADDR):
    r4, r5, fb1, fb2, sp = thumb_emu.draw_once(code, CODE_ADDR, f.b, seq, x, i, entry=entry)
    return r4, r5, fb1[x:x + 16], fb2[x:x + 16], sp


def main():
    code, labels, bad, consts = gb_decoder.assemble(CODE_ADDR, FONT)
    assert not bad, bad
    entry = labels['draw_gb']
    f = Font(FONT.read_bytes())
    cases = [
        (b'\xd6\xd0', '中 (2B)'),
        (b'\xd7\xd6', '字 (2B)'),
        (b'\x82\x35\x8f\x33', '4字节样例'),
        (b'\x81\x40', 'GBK 首字节 0x81'),
        (b'\xfe\xfe', '未收录码位'),
    ]
    ok = 0
    for seq, name in cases:
        r4, r5, fb1, fb2, sp = run_case(code, f, seq, x=3, i=0, entry=entry)
        exp = expected(f, seq)
        if exp is None:
            want1 = bytes(16)
            want2 = bytes(16)
        else:
            want1 = bytes(w & 0xFF for w in exp)
            want2 = bytes(w >> 8 for w in exp)
        good = fb1 == want1 and fb2 == want2 and r4 == 19 and r5 == len(seq)
        print('%-16s 2B=%-3s r4=%-3d r5=%-2d %s' % (name, seq.hex(), r4, r5, 'OK' if good else 'FAIL'))
        if not good:
            print('  fb1', fb1.hex(), 'want', want1.hex())
            print('  fb2', fb2.hex(), 'want', want2.hex())
        else:
            ok += 1
    print('\n%d/%d 通过' % (ok, len(cases)))
    return 0 if ok == len(cases) else 1


if __name__ == '__main__':
    sys.exit(main())
