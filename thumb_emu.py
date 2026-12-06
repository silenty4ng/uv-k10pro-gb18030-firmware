"""
最小 ARMv6-M Thumb 解释器：只实现本补丁解码器用到的 16 位指令，
用来在没有真机的情况下验证汇编语义（寄存器、标志位、栈帧、分支）。
"""
FLASH_BASE = 0x0D7000
NOR_READ = 0x08017CD0


class EmuError(Exception):
    pass


class Thumb(object):
    def __init__(self, code, code_addr, flash, ram_base=0x20000000, ram_size=0x10000,
                 flash_base=FLASH_BASE):
        self.code = code
        self.code_addr = code_addr
        self.flash = flash
        self.flash_base = flash_base
        self.ram = bytearray(ram_size)
        self.ram_base = ram_base
        self.r = [0] * 16
        self.z = self.n = self.c = self.v = 0
        self.pc = code_addr

    # ---- memory ----
    def _ram(self, addr, size=1):
        off = addr - self.ram_base
        if off < 0 or off + size > len(self.ram):
            raise EmuError('RAM 访问越界 0x%08X' % addr)
        return off

    def read(self, addr, size):
        if self.code_addr <= addr < self.code_addr + len(self.code):
            off = addr - self.code_addr
            return int.from_bytes(self.code[off:off + size], 'little')
        if self.flash_base <= addr < self.flash_base + len(self.flash):
            off = addr - self.flash_base
            return int.from_bytes(self.flash[off:off + size], 'little')
        off = self._ram(addr, size)
        return int.from_bytes(self.ram[off:off + size], 'little')

    def write(self, addr, size, val):
        off = self._ram(addr, size)
        self.ram[off:off + size] = (val & ((1 << (8 * size)) - 1)).to_bytes(size, 'little')

    def fetch(self, addr):
        if self.code_addr <= addr < self.code_addr + len(self.code):
            off = addr - self.code_addr
            return int.from_bytes(self.code[off:off + 2], 'little')
        raise EmuError('PC 跑出代码区 0x%08X' % addr)

    # ---- flags ----
    def _flags_logic(self, v, bits=32):
        self.z = 1 if v == 0 else 0
        self.n = (v >> (bits - 1)) & 1

    def _add_flags(self, a, b):
        u = a + b
        s = u & 0xFFFFFFFF
        self.z = 1 if s == 0 else 0
        self.n = (s >> 31) & 1
        self.c = 1 if u > 0xFFFFFFFF else 0
        self.v = 1 if (~(a ^ b) & (a ^ s)) & 0x80000000 else 0
        return s

    def _sub_flags(self, a, b):
        u = a - b
        s = u & 0xFFFFFFFF
        self.z = 1 if s == 0 else 0
        self.n = (s >> 31) & 1
        self.c = 1 if u >= 0 else 0
        self.v = 1 if ((a ^ b) & (a ^ s)) & 0x80000000 else 0
        return s

    def _cond(self, c):
        t = {0: self.z == 1, 1: self.z == 0, 2: self.c == 1, 3: self.c == 0,
             4: self.n == 1, 5: self.n == 0, 8: self.c == 1 and self.z == 0,
             9: self.c == 0 or self.z == 1, 10: self.n == self.v, 11: self.n != self.v}
        if c not in t:
            raise EmuError('未实现条件码 %d' % c)
        return t[c]

    def _push(self, hw):
        regs = [i for i in range(8) if hw >> i & 1]
        if hw & 0x100:
            regs.append(14)
        sp = self.r[13] - 4 * len(regs)
        for k, reg in enumerate(regs):
            self.write(sp + 4 * k, 4, self.r[reg])
        self.r[13] = sp

    def _pop(self, hw):
        sp = self.r[13]
        for i in range(8):
            if hw >> i & 1:
                self.r[i] = self.read(sp, 4)
                sp += 4
        pc = None
        if hw & 0x100:
            pc = self.read(sp, 4)
            sp += 4
        self.r[13] = sp
        return pc

    # ---- 单步 ----
    def step(self):
        hw = self.fetch(self.pc)
        nxt = self.pc + 2
        r = self.r

        if hw == 0x4770:
            self.pc = r[14] & 0xFFFFFFFE
            return
        if hw == 0xBF00:
            self.pc = nxt
            return

        if (hw & 0xF800) == 0xF000:
            h2 = self.fetch(self.pc + 2)
            if (h2 & 0xD000) == 0xD000:                 # bl
                S = (hw >> 10) & 1
                imm10 = hw & 0x3FF
                J1 = (h2 >> 13) & 1
                J2 = (h2 >> 11) & 1
                imm11 = h2 & 0x7FF
                i1 = 1 - (J1 ^ S)
                i2 = 1 - (J2 ^ S)
                imm = (S << 24) | (i1 << 23) | (i2 << 22) | (imm10 << 12) | (imm11 << 1)
                if imm & 0x1000000:
                    imm -= 0x2000000
                r[14] = (nxt + 2) | 1
                self.pc = (self.pc + 4 + imm) & 0xFFFFFFFF
                return
        if (hw & 0xF800) == 0xE000:                     # b
            imm = hw & 0x7FF
            if imm & 0x400:
                imm -= 0x800
            self.pc = (self.pc + 4 + imm * 2) & 0xFFFFFFFF
            return
        if (hw & 0xF000) == 0xD000:                     # b<cond>
            imm = hw & 0xFF
            if imm & 0x80:
                imm -= 0x100
            self.pc = (self.pc + 4 + imm * 2) & 0xFFFFFFFF if self._cond((hw >> 8) & 0xF) else nxt
            return
        if (hw & 0xF800) == 0x2000:                     # movs imm8
            r[(hw >> 8) & 7] = hw & 0xFF
            self._flags_logic(hw & 0xFF)
            self.pc = nxt
            return
        if (hw & 0xF800) == 0x2800:                     # cmp imm8
            self._sub_flags(r[(hw >> 8) & 7], hw & 0xFF)
            self.pc = nxt
            return
        if (hw & 0xF800) == 0x3000:                     # adds imm8
            d = (hw >> 8) & 7
            r[d] = self._add_flags(r[d], hw & 0xFF)
            self.pc = nxt
            return
        if (hw & 0xF800) == 0x3800:                     # subs imm8
            d = (hw >> 8) & 7
            r[d] = self._sub_flags(r[d], hw & 0xFF)
            self.pc = nxt
            return
        if (hw & 0xF800) == 0x1800:                     # adds/subs reg or imm3
            d, n, m = hw & 7, (hw >> 3) & 7, (hw >> 6) & 7
            op = (hw >> 9) & 3
            if op == 0:
                r[d] = self._add_flags(r[n], r[m])
            elif op == 1:
                r[d] = self._sub_flags(r[n], r[m])
            elif op == 2:
                r[d] = self._add_flags(r[n], m)
            else:
                r[d] = self._sub_flags(r[n], m)
            self.pc = nxt
            return
        if (hw & 0xFC00) == 0x4000:                     # ALU
            op, m, d = (hw >> 6) & 0xF, (hw >> 3) & 7, hw & 7
            if op == 0:
                r[d] &= r[m]
                self._flags_logic(r[d])
            elif op == 1:
                r[d] ^= r[m]
                self._flags_logic(r[d])
            elif op == 2:
                sh = r[m] & 0xFF
                r[d] = (r[d] << sh) & 0xFFFFFFFF if sh < 32 else 0
                self._flags_logic(r[d])
            elif op == 3:
                sh = r[m] & 0xFF
                r[d] = (r[d] >> sh) if sh < 32 else 0
                self._flags_logic(r[d])
            elif op == 8:
                self._flags_logic(r[d] & r[m])
            elif op == 10:
                self._sub_flags(r[d], r[m])
            elif op == 12:
                r[d] |= r[m]
                self._flags_logic(r[d])
            elif op == 13:
                r[d] = (r[d] * r[m]) & 0xFFFFFFFF
                self._flags_logic(r[d])
            else:
                raise EmuError('未实现 ALU op=%d @0x%08X' % (op, self.pc))
            self.pc = nxt
            return
        if (hw & 0xFC00) == 0x4400:                     # 高寄存器
            op = (hw >> 8) & 3
            d = (hw & 7) | ((hw >> 4) & 8)
            m = (hw >> 3) & 0xF
            if op == 0:
                r[d] = self._add_flags(r[d], r[m])
                if d == 15:
                    self.pc = r[15] & 0xFFFFFFFE
                    return
            elif op == 1:
                self._sub_flags(r[d], r[m])
            elif op == 2:
                r[d] = r[m]
            else:
                self.pc = r[m] & 0xFFFFFFFE
                return
            self.pc = nxt
            return
        if (hw & 0xF800) == 0x4800:                     # ldr 字面量
            d = (hw >> 8) & 7
            base = ((self.pc + 4) & 0xFFFFFFFC) + (hw & 0xFF) * 4
            r[d] = self.read(base, 4)
            self.pc = nxt
            return
        if (hw & 0xF000) == 0x9000:                     # str/ldr [sp,#imm]
            d = (hw >> 8) & 7
            addr = r[13] + (hw & 0xFF) * 4
            if hw & 0x0800:
                r[d] = self.read(addr, 4)
            else:
                self.write(addr, 4, r[d])
            self.pc = nxt
            return
        if (hw & 0xF000) in (0x6000, 0x7000):           # str/ldr/strb/ldrb imm5
            byte = (hw & 0x1000) != 0
            load = (hw & 0x0800) != 0
            n, d = (hw >> 3) & 7, hw & 7
            imm = (hw >> 6) & 0x1F
            if byte:
                if load:
                    r[d] = self.read(r[n] + imm, 1)
                else:
                    self.write(r[n] + imm, 1, r[d])
            else:
                if load:
                    r[d] = self.read(r[n] + imm * 4, 4)
                else:
                    self.write(r[n] + imm * 4, 4, r[d])
            self.pc = nxt
            return
        if (hw & 0xF000) == 0x8000:                     # strh/ldrh
            load = (hw & 0x0800) != 0
            n, d = (hw >> 3) & 7, hw & 7
            imm = ((hw >> 6) & 0x1F) * 2
            if load:
                r[d] = self.read(r[n] + imm, 2)
            else:
                self.write(r[n] + imm, 2, r[d])
            self.pc = nxt
            return
        if (hw & 0xF000) == 0x5000:                     # 寄存器偏移访存
            op, n, d, m = (hw >> 9) & 7, (hw >> 3) & 7, hw & 7, (hw >> 6) & 7
            addr = r[n] + r[m]
            if op == 0:
                self.write(addr, 4, r[d])
            elif op == 1:
                self.write(addr, 2, r[d])
            elif op == 2:
                self.write(addr, 1, r[d])
            elif op == 4:
                r[d] = self.read(addr, 4)
            elif op == 5:
                r[d] = self.read(addr, 2)
            elif op == 6:
                r[d] = self.read(addr, 1)
            else:
                raise EmuError('未实现访存 op=%d @0x%08X' % (op, self.pc))
            self.pc = nxt
            return
        if (hw & 0xF800) == 0x0000:                     # lsls imm5 / movs
            d, m, imm = hw & 7, (hw >> 3) & 7, (hw >> 6) & 0x1F
            r[d] = (r[m] << imm) & 0xFFFFFFFF
            self._flags_logic(r[d])
            self.pc = nxt
            return
        if (hw & 0xF800) == 0x1000:                     # asrs imm5
            d, m, imm = hw & 7, (hw >> 3) & 7, (hw >> 6) & 0x1F
            v = r[m]
            r[d] = (v >> imm) if not (v & 0x80000000) else ((v >> imm) | (0xFFFFFFFF << (32 - imm)))
            r[d] &= 0xFFFFFFFF
            self._flags_logic(r[d])
            self.pc = nxt
            return
        if (hw & 0xFF00) == 0xB200:                     # 符号/零扩展
            op = (hw >> 6) & 3
            m, d = (hw >> 3) & 7, hw & 7
            v = r[m]
            if op == 0:
                r[d] = ((v & 0xFF) ^ 0x80) - 0x80
            elif op == 1:
                r[d] = ((v & 0xFFFF) ^ 0x8000) - 0x8000
            elif op == 2:
                r[d] = v & 0xFF
            else:
                r[d] = v & 0xFFFF
            self.pc = nxt
            return
        if (hw & 0xF800) == 0x0800:                     # lsrs imm5
            d, m, imm = hw & 7, (hw >> 3) & 7, (hw >> 6) & 0x1F
            r[d] = (r[m] >> imm) if imm else 0
            self._flags_logic(r[d])
            self.pc = nxt
            return
        if (hw & 0xF800) == 0xA800:                     # add Rd,sp,#imm8*4
            r[(hw >> 8) & 7] = (r[13] + (hw & 0xFF) * 4) & 0xFFFFFFFF
            self.pc = nxt
            return
        if (hw & 0xF800) == 0xA000:                     # add Rd,pc,#imm8*4
            base = ((self.pc + 4) & 0xFFFFFFFC)
            r[(hw >> 8) & 7] = (base + (hw & 0xFF) * 4) & 0xFFFFFFFF
            self.pc = nxt
            return
        if (hw & 0xFF80) == 0xB000:                     # add sp,#imm7*4
            r[13] = (r[13] + (hw & 0x7F) * 4) & 0xFFFFFFFF
            self.pc = nxt
            return
        if (hw & 0xFF80) == 0xB080:                     # sub sp,#imm7*4
            r[13] = (r[13] - (hw & 0x7F) * 4) & 0xFFFFFFFF
            self.pc = nxt
            return
        if (hw & 0xFE00) == 0xB400:                     # push
            self._push(hw & 0x1FF)
            self.pc = nxt
            return
        if (hw & 0xFE00) == 0xBC00:                     # pop
            pc = self._pop(hw & 0x1FF)
            self.pc = (pc & 0xFFFFFFFE) if pc is not None else nxt
            return
        raise EmuError('未实现指令 0x%04X @0x%08X' % (hw, self.pc))

    def call_nor_read(self):
        src, dst, ln = self.r[0], self.r[1], self.r[2]
        if not (self.flash_base <= src < self.flash_base + len(self.flash)):
            raise EmuError('nor_read 源地址超出字库 0x%08X' % src)
        off = src - self.flash_base
        for k in range(ln):
            if off + k >= len(self.flash):
                raise EmuError('nor_read 越界 0x%08X +%d' % (src, k))
            self.write(dst + k, 1, self.flash[off + k])
        self.pc = self.r[14] & 0xFFFFFFFE

    def run(self, stop_pc, max_steps=200000):
        stop_pc &= 0xFFFFFFFE
        for _ in range(max_steps):
            if (self.pc & 0xFFFFFFFE) == stop_pc:
                return
            if (self.pc & 0xFFFFFFFE) == NOR_READ:
                self.call_nor_read()
                continue
            self.step()
        raise EmuError('超过步数上限，PC=0x%08X' % self.pc)


def draw_once(code, code_addr, flash, seq, x, i, string_addr=0x20000100, sp=0x20008000,
              flash_base=FLASH_BASE, entry=None):
    """跑一次 draw_gb，返回 (r4, r5, 页缓冲)"""
    e = Thumb(code, code_addr, flash, flash_base=flash_base)
    e.r[13] = sp
    data = bytes(seq) + b'\x00' * 4
    for k, b in enumerate(data):
        e.write(string_addr + k, 1, b)
    e.r[0], e.r[1], e.r[2] = seq[0], x + 16, string_addr
    e.r[4], e.r[5], e.r[6], e.r[7] = x, i, 0x20001000, 0x20001080
    stop = 0x0000DEAE
    e.r[14] = stop | 1
    e.pc = entry if entry is not None else code_addr
    e.run(stop)
    fb1 = bytes(e.read(0x20001000 + j, 1) for j in range(128))
    fb2 = bytes(e.read(0x20001080 + j, 1) for j in range(128))
    return e.r[4], e.r[5], fb1, fb2, e.r[13]
