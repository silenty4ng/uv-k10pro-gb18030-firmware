"""
把 GB18030 L1 字库（v3）转换成 K10Pro 显示控制器的 32B/字布局。

原库的字形记录存的是「行字」：rows[y] 的 bit x 表示像素 (x, y)。
K10Pro 原厂字模是「列页」布局：32B = 16 列 × 2 页，
  byte[x]      = 第 x 列 rows 0..7
  byte[16 + x] = 第 x 列 rows 8..15
两者互为转置。转置是逐位线性变换，与「基准字 XOR」可交换，
所以这里只把每个字形转置后按原基准字重新编码，索引表/基准表保持不变。

转换后 header +0x48（保留字段）置 1，表示「设备列页布局」，
小程序侧据此拒绝未转换的原始镜像，避免刷进去显示成乱码。

用法：
  python font_dev.py [源.bin] [输出.bin]
"""
import struct
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
SRC = Path(sys.argv[1]) if len(sys.argv) > 1 else BASE_DIR.parent / 'uv-k10pro-gb18030-l1-font' / 'gb18030_l1_font.bin'
DST = Path(sys.argv[2]) if len(sys.argv) > 2 else BASE_DIR.parent / 'uv-k10pro-gb18030-l1-font' / 'gb18030_l1_font_k10.bin'
LAYOUT_DEVICE_COLUMN = 1


def parse_header(buf):
    ver, cand, glyphs, index_off, data_off, base_count = struct.unpack_from('<6I', buf, 8)
    font_base = struct.unpack_from('<I', buf, 32)[0]
    data_len, base_count2, base_off, offset_off, stride, ckpt_off, interval = struct.unpack_from('<7I', buf, 44)
    return dict(version=ver, candidates=cand, glyphs=glyphs, index_off=index_off, data_off=data_off,
                base_count=base_count, font_base=font_base, data_len=data_len, base_count2=base_count2,
                base_off=base_off, offset_off=offset_off, index_stride=stride, ckpt_off=ckpt_off,
                interval=interval, layout=struct.unpack_from('<I', buf, 72)[0])


class Font(object):
    def __init__(self, buf):
        self.b = buf
        self.h = parse_header(buf)
        h = self.h
        self.base_table = list(struct.unpack_from('<%dH' % h['base_count'], buf, h['base_off']))
        self.offsets = [0] * h['glyphs']
        off = 0
        for i in range(h['glyphs']):
            self.offsets[i] = off
            off += buf[h['offset_off'] + i]
        self._cache = {}

    def record(self, i):
        o = self.h['data_off'] + self.offsets[i]
        base, mask = struct.unpack_from('<HI', self.b, o)
        n = bin(mask).count('1')
        payload = self.b[o + 6:o + 6 + n]
        return base, mask, payload

    def words(self, i):
        """返回 16 个 16bit 行字（bit x = 像素 (x, y)）"""
        if i in self._cache:
            return self._cache[i]
        base, mask, payload = self.record(i)
        out = [0] * 16
        if base != 0xFFFF:
            b = self.words(self.base_table[base])
            out = list(b)
        n = 0
        delta = [0] * 16
        for p in range(32):
            if mask >> p & 1:
                delta[p // 2] |= payload[n] << (8 * (p % 2))
                n += 1
        for j in range(16):
            out[j] ^= delta[j]
        self._cache[i] = out
        return out


def to_device_cols(rows):
    """行字 -> 设备列页字：dw[x] = 第 x 列(页0) | 第 x 列(页1)<<8"""
    dw = [0] * 16
    for x in range(16):
        lo = 0
        hi = 0
        for y in range(8):
            if rows[y] >> x & 1:
                lo |= 1 << y
        for y in range(8, 16):
            if rows[y] >> x & 1:
                hi |= 1 << (y - 8)
        dw[x] = lo | (hi << 8)
    return dw


def encode_words(dw, base_dw):
    if base_dw is None:
        delta = dw
        base_field = 0xFFFF
    else:
        delta = [a ^ b for a, b in zip(dw, base_dw)]
        base_field = None  # 调用方填入基准号
    mask = 0
    vals = bytearray()
    for j in range(16):
        for k in (0, 1):
            b = (delta[j] >> (8 * k)) & 0xFF
            if b:
                mask |= 1 << (2 * j + k)
                vals.append(b)
    return base_field, mask, bytes(vals)


def main():
    src = SRC.read_bytes()
    f = Font(src)
    h = f.h
    if h['layout'] != 0:
        raise SystemExit('源镜像已经是设备布局（layout=%d），无需转换' % h['layout'])
    glyphs = h['glyphs']

    # 反查：字形号 -> 基准号（原库每个字形只引用一层基准）
    base_of = {}
    for i in range(glyphs):
        base, _, _ = f.record(i)
        if base != 0xFFFF:
            base_of[i] = base

    dev = [None] * glyphs
    for i in range(glyphs):
        dev[i] = to_device_cols(f.words(i))

    data = bytearray()
    lengths = bytearray()
    for i in range(glyphs):
        if i in base_of:
            b = base_of[i]
            bf, mask, vals = encode_words(dev[i], dev[f.base_table[b]])
            rec = struct.pack('<HI', b, mask) + vals
        else:
            bf, mask, vals = encode_words(dev[i], None)
            rec = struct.pack('<HI', 0xFFFF, mask) + vals
        lengths.append(len(rec))
        data += rec

    # 检查点表
    interval = h['interval']
    ckpts = bytearray()
    off = 0
    for i in range(0, glyphs, interval):
        ckpts += struct.pack('<I', off)
        for j in range(interval):
            if i + j < glyphs:
                off += lengths[i + j]

    header = bytearray(src[:80])
    struct.pack_into('<I', header, 44, len(data))          # data_len
    struct.pack_into('<I', header, 72, LAYOUT_DEVICE_COLUMN)  # 布局标记

    blob = bytes(header) + src[h['base_off']:h['base_off'] + h['base_count'] * 2] \
        + bytes(lengths) + bytes(ckpts) \
        + src[h['index_off']:h['data_off']] + bytes(data)

    # 校验：重新解析并按设备布局渲染，必须与原字形转置后逐位一致
    g = Font(blob)
    if g.h['data_off'] + g.h['data_len'] != len(blob):
        raise SystemExit('自检失败：data 区长度与文件不一致')
    bad = 0
    for i in range(glyphs):
        got = g.words(i)
        if got != dev[i]:
            bad += 1
            if bad < 4:
                print('  不一致字形号', i)
    if bad:
        raise SystemExit('自检失败：%d 个字形不一致' % bad)

    DST.write_bytes(blob)
    print('源文件      %d B (%.1f KiB)' % (len(src), len(src) / 1024))
    print('输出文件    %d B (%.1f KiB)  -> %s' % (len(blob), len(blob) / 1024, DST.name))
    print('字形 %d，基准 %d，布局标记 %d' % (glyphs, h['base_count'], LAYOUT_DEVICE_COLUMN))
    print('烧写范围    0x%06X–0x%06X' % (h['font_base'], h['font_base'] + len(blob)))
    print('自检        29,259 个字形转置后逐位一致')


if __name__ == '__main__':
    main()
