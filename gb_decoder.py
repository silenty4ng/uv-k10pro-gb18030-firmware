"""
GB18030 字库取字代码（ARMv6-M / 16 位 Thumb）。

调用约定（与设备页补丁约定，非 AAPCS）：
  draw_gb(r0=b1, r1=x2, r2=&str[i], r4=x, r5=i, r6=页缓冲1, r7=页缓冲2)
  返回：r4=x2，r5=i+已消费字节数（2 或 4），r6/r7 不变
  字形直接写进 r6+x 与 r7+x 的 16 列（页0/页1），32B。

内部函数：
  decode_glyph(r0=字形号, r1=输出32B, r2=允许基准字) —— 递归深度 ≤2
  rec_offset(r0=字形号) -> r0=记录在 data 区的偏移
  nor_read = 0x08017CD0（固件自带 flash 读：r0=源地址, r1=目标, r2=长度）
"""
import struct
from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB

NOR_READ = 0x08017CD0
FONT_BASE = 0x0D7000

CENTER_TEMPLATE = '''
center_calc:
  push {r3, r4, r5, r6, r7, lr}
  movs r4, #0
  movs r5, #0
  mov  r6, r1
  mov  r7, r2
L_cu:
  ldrb r1, [r0, r5]
  cmp  r1, #0
  beq  L_cu_done
  cmp  r1, #0x80
  bhs  L_cu_wide
  adds r4, #1
  adds r5, #1
  b    L_cu
L_cu_wide:
  adds r4, #2
  adds r1, r0, r5
  ldrb r1, [r1, #1]
  subs r1, #0x30
  cmp  r1, #9
  bhi  L_cu_two
  adds r5, #4
  b    L_cu
L_cu_two:
  adds r5, #2
  b    L_cu
L_cu_done:
  mov  r0, r3
  muls r0, r4
  subs r1, r7, r6
  subs r0, r1, r0
  adds r0, #1
  lsrs r1, r0, #31
  adds r0, r0, r1
  asrs r0, r0, #1
  adds r0, r0, r6
  uxtb r0, r0
  pop  {r3, r4, r5, r6, r7, pc}

'''

TEMPLATE = '''
draw_gb:
  push {{r6, r7, lr}}
  sub  sp, #176
  str  r1, [sp, #40]
  str  r2, [sp, #44]
  str  r4, [sp, #48]
  str  r5, [sp, #52]
  ldr  r0, C_FONTBASE
  add  r1, sp, #16
  movs r2, #4
  bl   #0x08017CD0
  ldr  r0, [sp, #16]
  ldr  r1, C_MAGIC
  cmp  r0, r1
  bne  L_legacy
  ldr  r2, [sp, #44]
  ldrb r0, [r2]
  ldrb r1, [r2, #1]
  lsls r1, r1, #8
  orrs r0, r1
  str  r0, [sp, #0]
  movs r0, #2
  str  r0, [sp, #20]
  ldrb r0, [r2, #1]
  subs r0, #0x30
  cmp  r0, #9
  bhi  L_key_done
  ldr  r0, [sp, #0]
  ldr  r2, [sp, #44]
  ldrb r1, [r2, #2]
  lsls r1, r1, #16
  orrs r0, r1
  ldrb r1, [r2, #3]
  lsls r1, r1, #24
  orrs r0, r1
  str  r0, [sp, #0]
  movs r0, #4
  str  r0, [sp, #20]
L_key_done:
  movs r0, #0
  str  r0, [sp, #4]
  ldr  r0, C_GLYPHS
  str  r0, [sp, #8]
L_bs:
  ldr  r0, [sp, #4]
  ldr  r1, [sp, #8]
  cmp  r0, r1
  bhs  L_notfound
  adds r0, r0, r1
  lsrs r0, r0, #1
  str  r0, [sp, #12]
  lsls r1, r0, #2
  ldr  r0, C_INDEX
  adds r0, r0, r1
  add  r1, sp, #16
  movs r2, #4
  bl   #0x08017CD0
  movs r1, #0
L_cmp:
  add  r0, sp, #0
  ldrb r0, [r0, r1]
  add  r2, sp, #16
  ldrb r2, [r2, r1]
  cmp  r0, r2
  blo  L_less
  bhi  L_more
  adds r1, #1
  cmp  r1, #4
  blo  L_cmp
  b    L_found
L_less:
  ldr  r0, [sp, #12]
  str  r0, [sp, #8]
  b    L_bs
L_more:
  ldr  r0, [sp, #12]
  adds r0, #1
  str  r0, [sp, #4]
  b    L_bs
L_found:
  ldr  r0, [sp, #12]
  add  r1, sp, #64
  movs r2, #1
  bl   decode_glyph
  b    L_write
L_legacy:
  ldr  r3, [sp, #44]
  ldrb r0, [r3]
  cmp  r0, #0xa1
  blo  L_notfound
  subs r0, #0xa1
  uxtb r0, r0
  movs r1, #0x5e
  muls r0, r1
  ldrb r1, [r3, #1]
  subs r1, #0xa1
  uxtb r1, r1
  adds r0, r0, r1
  lsls r0, r0, #5
  ldr  r1, C_STOCK
  adds r0, r0, r1
  str  r0, [sp, #16]
  ldr  r2, [sp, #48]
  adds r1, r6, r2
  movs r2, #16
  bl   #0x08017CD0
  ldr  r0, [sp, #16]
  adds r0, #16
  ldr  r2, [sp, #48]
  adds r1, r7, r2
  movs r2, #16
  bl   #0x08017CD0
  ldr  r4, [sp, #40]
  ldr  r5, [sp, #52]
  adds r5, #2
  add  sp, #176
  pop  {{r6, r7, pc}}

L_notfound:
  add  r0, sp, #64
  movs r1, #0
  movs r2, #0
L_z:
  str  r2, [r0]
  adds r0, #4
  adds r1, #4
  cmp  r1, #32
  blo  L_z
L_write:
  add  r1, sp, #64
  ldr  r2, [sp, #48]
  movs r0, #0
L_wr:
  ldrh r3, [r1]
  strb r3, [r6, r2]
  lsrs r3, r3, #8
  strb r3, [r7, r2]
  adds r1, #2
  adds r2, #1
  adds r0, #1
  cmp  r0, #16
  blo  L_wr
  ldr  r4, [sp, #40]
  ldr  r5, [sp, #52]
  ldr  r0, [sp, #20]
  adds r5, r5, r0
  add  sp, #176
  pop  {{r6, r7, pc}}

decode_glyph:
  push {{r4, r5, r6, r7, lr}}
  sub  sp, #128
  str  r0, [sp, #0]
  str  r1, [sp, #4]
  str  r2, [sp, #8]
  bl   rec_offset
  str  r0, [sp, #12]
  ldr  r0, C_DATA
  ldr  r1, [sp, #12]
  adds r0, r0, r1
  add  r1, sp, #16
  movs r2, #6
  bl   #0x08017CD0
  add  r1, sp, #16
  ldrh r0, [r1, #2]
  add  r1, sp, #20
  ldrh r1, [r1]
  lsls r1, r1, #16
  orrs r0, r1
  str  r0, [sp, #24]
  ldr  r0, [sp, #8]
  cmp  r0, #0
  beq  L_dg_nobase
  add  r1, sp, #16
  ldrh r0, [r1]
  ldr  r1, C_FFFF
  cmp  r0, r1
  beq  L_dg_nobase
  lsls r0, r0, #1
  ldr  r1, C_BASETBL
  adds r0, r1, r0
  add  r1, sp, #64
  movs r2, #2
  bl   #0x08017CD0
  add  r1, sp, #64
  ldrh r0, [r1]
  ldr  r1, [sp, #4]
  movs r2, #0
  bl   decode_glyph
  b    L_dg_pay
L_dg_nobase:
  ldr  r0, [sp, #4]
  movs r1, #0
  movs r2, #0
L_dg_z:
  str  r2, [r0]
  adds r0, #4
  adds r1, #4
  cmp  r1, #32
  blo  L_dg_z
L_dg_pay:
  ldr  r0, [sp, #24]
  movs r2, #0
L_dg_pc:
  cmp  r0, #0
  beq  L_dg_pcd
  movs r1, #1
  ands r1, r0
  adds r2, r2, r1
  lsrs r0, r0, #1
  b    L_dg_pc
L_dg_pcd:
  str  r2, [sp, #28]
  ldr  r0, C_DATA
  ldr  r1, [sp, #12]
  adds r0, r0, r1
  adds r0, #6
  add  r1, sp, #32
  bl   #0x08017CD0
  ldr  r4, [sp, #24]
  ldr  r5, [sp, #4]
  movs r0, #0
  movs r3, #0
L_dg_exp:
  cmp  r0, #32
  bhs  L_dg_done
  movs r1, #1
  lsls r1, r0
  tst  r4, r1
  beq  L_dg_next
  add  r2, sp, #32
  ldrb r2, [r2, r3]
  adds r3, #1
  adds r1, r5, r0
  ldrb r6, [r1]
  eors r2, r6
  strb r2, [r1]
L_dg_next:
  adds r0, #1
  b    L_dg_exp
L_dg_done:
  add  sp, #128
  pop  {{r4, r5, r6, r7, pc}}

rec_offset:
  push {{r4, r5, lr}}
  sub  sp, #48
  str  r0, [sp, #0]
  lsrs r0, r0, #7
  str  r0, [sp, #4]
  lsls r1, r0, #2
  ldr  r0, C_CKPT
  adds r0, r0, r1
  add  r1, sp, #8
  movs r2, #4
  bl   #0x08017CD0
  ldr  r4, [sp, #8]
  ldr  r0, [sp, #4]
  lsls r0, r0, #7
  str  r0, [sp, #12]
L_ro:
  ldr  r0, [sp, #12]
  ldr  r1, [sp, #0]
  cmp  r0, r1
  bhs  L_ro_done
  subs r2, r1, r0
  cmp  r2, #16
  bls  L_ro_n
  movs r2, #16
L_ro_n:
  str  r2, [sp, #16]
  ldr  r0, C_LENS
  ldr  r1, [sp, #12]
  adds r0, r0, r1
  add  r1, sp, #32
  bl   #0x08017CD0
  movs r1, #0
  ldr  r2, [sp, #16]
  ldr  r3, [sp, #12]
  adds r3, r3, r2
  str  r3, [sp, #12]
L_ro_sum:
  cmp  r1, r2
  bhs  L_ro
  add  r0, sp, #32
  ldrb r0, [r0, r1]
  adds r4, r4, r0
  adds r1, #1
  b    L_ro_sum
L_ro_done:
  mov  r0, r4
  add  sp, #48
  pop  {{r4, r5, pc}}

  b    L_pool_end
  .align 2
C_FFFF:
  .word 0x0000FFFF
C_FONTBASE:
  .word 0x000D7000
C_MAGIC:
  .word 0x38314247
C_STOCK:
  .word 0x00056C00
C_GLYPHS:
  .word {glyphs}
C_INDEX:
  .word {index}
C_DATA:
  .word {data}
C_LENS:
  .word {lens}
C_CKPT:
  .word {ckpt}
C_BASETBL:
  .word {basetbl}
L_pool_end:
'''


def constants_from_font(path):
    b = open(path, 'rb').read()
    ver, cand, glyphs, index_off, data_off, base_count = struct.unpack_from('<6I', b, 8)
    font_base = struct.unpack_from('<I', b, 32)[0]
    data_len, base_count2, base_off, offset_off, stride, ckpt_off, interval = struct.unpack_from('<7I', b, 44)
    return dict(glyphs=glyphs, index=font_base + index_off, data=font_base + data_off,
                lens=font_base + offset_off, ckpt=font_base + ckpt_off,
                basetbl=font_base + base_off, interval=interval)


def assemble(addr, font_path):
    """先汇编 center_calc（起始地址 addr），再汇编取字代码，返回 (code, labels)。"""
    c = constants_from_font(font_path)
    ks = Ks(KS_ARCH_ARM, KS_MODE_THUMB)
    enc, _ = ks.asm(CENTER_TEMPLATE, addr)
    center = bytes(enc)
    labels = {'center_calc': addr}
    main_addr = addr + len(center)
    src = TEMPLATE.format(
        glyphs=c['glyphs'], index=hex(c['index']), data=hex(c['data']),
        lens=hex(c['lens']), ckpt=hex(c['ckpt']), basetbl=hex(c['basetbl']))
    enc2, count = ks.asm(src, main_addr)
    main = bytes(enc2)
    labels['draw_gb'] = main_addr
    code = center + main
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    bad = [(i.mnemonic, hex(i.address)) for i in md.disasm(code, addr)
           if i.size == 4 and i.mnemonic not in ('bl', 'blx')]
    return code, labels, bad, c


def listing(addr, code):
    out = []
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    for ins in md.disasm(code, addr):
        out.append('%08X  %-6s %s' % (ins.address, ins.mnemonic, ins.op_str))
    return out
