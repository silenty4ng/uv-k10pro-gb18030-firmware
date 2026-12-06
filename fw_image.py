"""
UV-K10Pro 升级镜像（publish.bin）解包 / 回封。

格式（来自官方 CPS `_k7decomp/UV-K10 Pro.decompiled.cs` 的 PareUpdataFile /
ContentNorOr / Util.CRC16XMODEM）：

  publish.bin = XOR(buf) + CRC16(buf)          CRC 小端，覆盖 XOR 后的前 len-2 字节
  buf = image[0:0x2000] + "8.01.49\\0..." (16B) + image[0x2000:]

XOR 表为 128 字节常量（CPS 里 ContentNorOr 的数组）。
解包后得到 120,812 B 的裸镜像，装载地址 0x08000000。
"""
import struct
from pathlib import Path

XOR_KEY = bytes([
    71, 34, 192, 82, 93, 87, 72, 148, 177, 96, 96, 219, 111, 227, 76, 124,
    216, 74, 214, 139, 48, 236, 37, 224, 76, 217, 0, 127, 191, 227, 84, 5,
    233, 58, 151, 107, 176, 110, 12, 251, 177, 26, 226, 201, 193, 86, 71, 233,
    186, 241, 66, 182, 103, 95, 15, 150, 247, 201, 60, 132, 27, 38, 225, 78,
    59, 111, 102, 230, 160, 106, 176, 191, 198, 165, 112, 58, 186, 24, 158, 39,
    26, 83, 91, 113, 177, 148, 30, 24, 242, 214, 129, 2, 34, 253, 90, 40,
    145, 219, 186, 93, 100, 198, 254, 134, 131, 156, 80, 28, 115, 3, 17, 214,
    175, 48, 244, 44, 119, 178, 125, 187, 63, 41, 40, 87, 34, 214, 146, 139,
])

VER_POS = 0x2000
VER_LEN = 16
LOAD_ADDR = 0x08000000


def crc16_xmodem(data):
    crc = 0
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def unpack(publish):
    if len(publish) < VER_POS + VER_LEN + 2:
        raise ValueError('文件过短')
    # CRC 覆盖的是混淆后的原始字节，且在去混淆之前校验（与 CPS 一致）
    stored = struct.unpack_from('<H', publish, len(publish) - 2)[0]
    calc = crc16_xmodem(publish[:-2])
    if stored != calc:
        raise ValueError('CRC 校验失败：文件里 0x%04X，计算得 0x%04X' % (stored, calc))
    buf = bytes(b ^ XOR_KEY[i % len(XOR_KEY)] for i, b in enumerate(publish))
    version = buf[VER_POS:VER_POS + VER_LEN].rstrip(b'\x00')
    image = buf[:VER_POS] + buf[VER_POS + VER_LEN:-2]
    return image, version


def pack(image, version=b'8.01.49'):
    ver = (version + b'\x00' * VER_LEN)[:VER_LEN]
    plain = image[:VER_POS] + ver + image[VER_POS:]
    obf = bytes(b ^ XOR_KEY[i % len(XOR_KEY)] for i, b in enumerate(plain))
    # CRC 覆盖混淆后的字节，CRC 字段本身不再混淆（与 CPS 校验顺序一致）
    return obf + struct.pack('<H', crc16_xmodem(obf))


def self_test(publish_path):
    publish = Path(publish_path).read_bytes()
    image, ver = unpack(publish)
    rebuilt = pack(image, ver)
    return len(image), ver, rebuilt == publish
