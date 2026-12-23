# -*- coding: utf-8 -*-
"""原版 WS2 → Steam WS2 编码转换（本作 Flight Diary）。

两版引擎各自带一张 256 项操作数格式表；本模块负责：
  1. 从原版 `AdvHD.exe` 提取原版格式表（自校验 `entry[0x21]`）；
  2. 按表线性解析原版脚本；
  3. 应用两版格式差（`CONV`，**7 条**）并重定基携带「解码流内绝对偏移」的跳转
     （`0x01.a` / `0x01.b` / `0x02` / `0x06`）；
  4. 用 Steam 表（`tool/ws2dis.FORMATS`）回读校验。

格式差依据 = 两版 256 项格式表**全量差分**（2026-10-15，`resource/ws2_formats*.json`）：
实质内容差恰 7 条，且**一律是「Steam 在原版基础上追加尾部字段」**；其余差异为 Steam
独有新 opcode（原版脚本不会发出）。见 [doc/file-formats.md](../../doc/file-formats.md)「两版操作数格式表与原版脚本转换」与 [doc/restoration-route.md](../../doc/restoration-route.md) §4.3。

⚠️ `0x01.a/b`、`0x02`、`0x06` 的目标值是**解码流内的绝对字节偏移**（实测：两版语料的非零
目标 100% 落在指令起点）。值为 0 表示「无此目标」，必须跳过。`a != 0` 时优先于 `b`。
"""
import struct

from tool import ws2dis

# 原版 exe 内 256 项格式指针表的**文件偏移**（表在 .data，RVA 0x12dad8，指针为绝对 VA）
ORIG_TABLE_OFF = 0x12B4D8

# 两版格式差（本作恰 7 条，全部为「追加尾部字段」）：
#   ('mid1', n): 操作数倒数第 n 字节**前**插 1 字节 0x00
#   ('end1', None): 操作数尾插 1 字节 0x00
#   ('end4', None): 操作数尾插 4 字节 0x00（f32 0.0）
CONV = {
    0x11: ('mid1', 4),      # [6,8,5]              -> [6,8,0,5]
    0x14: ('end1', None),   # [4,6,8,6,8]          -> [4,6,8,6,8,0]
    0x15: ('end1', None),   # [6,8]                -> [6,8,0]
    0x16: ('end1', None),   # [0]                  -> [0,0]
    0x1c: ('end1', None),   # [6,8,6,8,1]          -> [6,8,6,8,1,0]
    0x1e: ('end4', None),   # [6,8,10,8,5,5,1,1,0] -> […,0,5]
    0x28: ('end4', None),   # […,1,1,0]           -> […,1,1,0,5]
}

# op → 携带「解码流内绝对偏移」的 u32 字段在操作数内的偏移列表
REBASE_OPS = {0x01: (7, 11), 0x02: (0,), 0x06: (0,)}

# 原版格式表的经验修补（`0x5f`/`0x80`）与 `tool/ws2dis.ORIG_TABLE_PATCH` 同源，勿各写一份
ORIG_TABLE_PATCH = ws2dis.ORIG_TABLE_PATCH

_ORIG_FMTS = {}


def load_orig_formats(orig_dir):
    """从原版 exe 提取 256 项操作数格式表，返回 {op: [type codes]}（不含 0xff）。"""
    from pathlib import Path
    key = str(orig_dir)
    if key in _ORIG_FMTS:
        return _ORIG_FMTS[key]
    b = (Path(orig_dir) / 'AdvHD.exe').read_bytes()
    e = struct.unpack_from('<I', b, 0x3c)[0]
    nsec = struct.unpack_from('<H', b, e + 6)[0]
    optsize = struct.unpack_from('<H', b, e + 20)[0]
    imagebase = struct.unpack_from('<I', b, e + 24 + 28)[0]
    secs = []
    off = e + 24 + optsize
    for i in range(nsec):
        _, vsize, vaddr, rawsize, rawoff = struct.unpack_from('<8sIIII', b, off + i * 40)
        secs.append((vaddr, max(vsize, rawsize), rawoff, rawsize))

    def va2off(va):
        rva = va - imagebase
        for vaddr, vsize, rawoff, rawsize in secs:
            if vaddr <= rva < vaddr + vsize:
                o = rawoff + (rva - vaddr)
                if o < rawoff + rawsize:
                    return o
        return None

    ptr21 = struct.unpack_from('<I', b, ORIG_TABLE_OFF + 4 * 0x21)[0]
    o21 = va2off(ptr21)
    assert o21 is not None and b[o21:o21 + 6] == bytes([0x06, 0x08, 0x01, 0x01, 0x01, 0xff]), \
        '原版格式表基址校验失败: op21 @%#x' % ptr21

    fmts = {}
    for op in range(256):
        ptr = struct.unpack_from('<I', b, ORIG_TABLE_OFF + 4 * op)[0]
        if not ptr:
            continue
        o = va2off(ptr)
        assert o is not None, (op, hex(ptr))
        fmt = []
        i = 0
        while b[o + i] != 0xff:
            fmt.append(b[o + i])
            i += 1
        fmts[op] = fmt
    fmts.update({op: list(f) for op, f in ORIG_TABLE_PATCH.items() if op not in fmts})
    _ORIG_FMTS[key] = fmts
    return fmts


def parse(data, fmts):
    """按格式表线性解析。

    返回 (instrs, tail)：instrs = [(op, operand_bytes)]（含末尾 0xff），
    tail = 0xff 之后的 8 字节固定尾部（重建时必须原样附回）。
    """
    pos, instrs = 0, []
    n = len(data)
    while pos < n:
        op = data[pos]
        if op == 0xff:
            assert n - pos == 9, '0xff must be 9 bytes, got %d' % (n - pos)
            instrs.append((op, data[pos + 1:pos + 9]))
            return instrs, data[pos + 9:]
        if op == 0x01:
            mode = data[pos + 1]
            sz = ws2dis.COND_LEN.get(mode, 16)
            instrs.append((op, data[pos + 1:pos + sz]))
            pos += sz
            continue
        if op == 0x0F:
            # 选项表：条目**内联**在 0x0f 的操作数里（见 ws2dis._choice_parse）。必须整块作为
            # 一条指令切分，否则条目首字节会被当成 0x5e/0x5f 等独立指令、重编 strid 后立刻失步。
            end = ws2dis.choice_block_end(data, pos)
            instrs.append((op, data[pos + 1:end]))
            pos = end
            continue
        fmt = fmts.get(op)
        assert fmt is not None, 'orig opcode %#x undefined @%#x' % (op, pos)
        p = pos + 1
        i = 0
        m = len(fmt)
        while i < m:
            c = fmt[i]
            if c >= 0x80:
                break
            if c == 7:
                cnt = data[p]
                p += 1
                rep = fmt[i + 1]
                i += 2
                for _ in range(cnt):
                    if rep in ws2dis.STR_TYPES:
                        p += ws2dis._strlen(data, p)
                    else:
                        p += ws2dis.TYPE_SIZE.get(rep, 0)
                continue
            if c in ws2dis.STR_TYPES:
                p += ws2dis._strlen(data, p)
            else:
                p += ws2dis.TYPE_SIZE.get(c, 0)
            i += 1
        instrs.append((op, data[pos + 1:p]))
        pos = p
    raise AssertionError('parse ran off end without 0xff')


# ── 跨引擎「标志字节」归一（长度不变；产出端与各闸共用同一实现）────────────────
# 两侧工具链对这两条同族指令的取值**零交叉**，带着原版取值进 Steam 引擎会落在目标引擎
# 自身的编码词表外（0x46 欠绑定子层槽、0x47 参数来源不可依赖）。语义实证见
# doc/engine-mechanics.md「0x47 Effect1」，闸为 script/checks/op46_flag_check.py。

def norm_op46_flag(ops):
    """`0x46` 子层槽绑定标志：原版工具链 `0x80` → Steam 工具链 `0xf0`（幂等）。

    `0x46 <通道>\\0 <i16> <u8 标志> <f32×4>`；原版全库取值 {`0x00`, `0x80`}、
    Steam 全库 {`0x00`, `0xf0`}。带 `0x80` 进 Steam 引擎会欠绑定子层槽——未重绑的槽
    保留上一次显示的子图 ⇒ 上一处的立绘残留在屏（实机定案见 doc/lessons-learned.md）。
    """
    i = ops.find(b'\x00')
    if 0 <= i and len(ops) > i + 3 and ops[i + 3] == 0x80:
        return ops[:i + 3] + b'\xf0' + ops[i + 4:]
    return ops


def norm_op47_flag(ops, last_drag_type):
    """`0x47` Effect1 的参数来源标志：原版 `0x80` → Steam `0x10` / `0xc0`（幂等）。

    语义（原版引擎 `sub_440E60` 之外的真身 `sub_44E060` 实读，IDA 13338）：
    `0x47 <通道>\\0 <特效>\\0 <u16 sel> <u8 A> <u8 B> <f32 p0..p4> <u16 X> <f32 秒>`；
    `B` 的 **bit7 =「后随 5 个 f32 是浮点变量表索引」**（bit7=0 ⇒ 字面值）。
    v1.0 工具链只写 `0x00`/`0x80`；新版工具链把这一位拆成「字面 `0x10` / 变量 `0xc0`」，
    并**跟随紧邻的上一条 `0x45`(DragBackground) 的 type**：type 6（复位/缩放）⇒ `0x10`，
    其余（0/2… 移动）⇒ `0xc0`。

    依据：参考实现 `GalRevserse/advhd_ws2_tools/Ws2/Opcodes/Effect1.php`（update 模式
    `config[3] === 128 → lastDragType === 6 ? 16 : 192`）；Steam 侧同位置逐条对齐
    1,404 条样本 99.3% 命中（`sel == 0` 规则与其在全库零分歧）。
    """
    i = ops.find(b'\x00')
    j = ops.find(b'\x00', i + 1) if i >= 0 else -1
    if j < 0 or len(ops) <= j + 4 or ops[j + 4] != 0x80:
        return ops
    return ops[:j + 4] + (b'\x10' if last_drag_type == 6 else b'\xc0') + ops[j + 5:]


def norm_flags(instrs):
    """整表标志字节归一（`0x46` + `0x47`，长度不变 ⇒ 偏移可直接沿用）。

    `0x47` 的取值依赖**流内前文**（上一条 `0x45` 的 type），所以必须按脚本整体走一遍，
    不能逐条独立调用。返回新的 `[(op, ops)]`；对已是 Steam 取值的流是恒等变换。
    """
    out = []
    drag = None
    for op, ops in instrs:
        if op == 0x46:
            ops = norm_op46_flag(ops)
        elif op == 0x45:
            k = ops.find(b'\x00')
            if k >= 0 and len(ops) >= k + 3:
                drag = int.from_bytes(ops[k + 1:k + 3], 'little', signed=True)
        elif op == 0x47:
            ops = norm_op47_flag(ops, drag)
        out.append((op, ops))
    return out


def convert(instrs, orig_offs=None):
    """应用格式差转换，并重定基块内跳转（跨块目标由调用方二次回写）。

    返回 [(op, ops)]。转换逐指令确定新尺寸，故先建「原偏移→新偏移」映射，
    再发出并把 `0x01.a`/`0x01.b`/`0x02`/`0x06` 的非零目标改写为块内新偏移。
    ⚠️ 目标若指向**本块之外**，不在 new_offs 里，会触发 assert——此类块必须由调用方
    拆分或改走 writer 的跨块回写。

    `orig_offs`：调用方若在指令表里**插入过**指令（成就注入等），须提供每条指令的
    原始解码流偏移（插入指令给唯一负哨兵）；否则按累计位置推断。
    """
    def new_size(op, ops):
        rule = CONV.get(op)
        if rule is None:
            return 1 + len(ops)
        return 1 + len(ops) + (1 if rule[0] in ('mid1', 'end1') else 4)

    new_offs = {}
    orig_pos = new_pos = 0
    for k, (op, ops) in enumerate(instrs):
        key = orig_offs[k] if orig_offs is not None else orig_pos
        new_offs[key] = new_pos
        orig_pos += 1 + len(ops)
        new_pos += new_size(op, ops)

    out = []
    for op, ops in instrs:
        rule = CONV.get(op)
        if rule is not None:
            kind, tail = rule
            if kind == 'mid1':
                assert len(ops) >= tail
                ops = ops[:-tail] + b'\x00' + ops[-tail:]
            elif kind == 'end1':
                ops = ops + b'\x00'
            else:
                ops = ops + b'\x00\x00\x00\x00'
        for k in REBASE_OPS.get(op, ()):
            if len(ops) < k + 4:
                continue
            v = struct.unpack_from('<I', ops, k)[0]
            if v == 0:
                continue
            assert v in new_offs, \
                'op %#x field %#x target %#x not at an instruction start' % (op, k, v)
            ops = ops[:k] + struct.pack('<I', new_offs[v]) + ops[k + 4:]
        out.append((op, ops))
    return out


def emit(instrs, tail):
    return b''.join(bytes([op]) + ops for op, ops in instrs) + tail


def convert_script(raw, orig_dir):
    """整脚本转换（L1 用）：原版编码字节 → Steam 编码字节，含跨引擎标志归一与回读校验。"""
    from tool import ws2
    d = ws2.decode(raw)
    instrs, tail = parse(d, load_orig_formats(orig_dir))
    instrs = norm_flags(instrs)
    conv = convert(instrs)
    out_decoded = emit(conv, tail)
    back, back_tail = parse(out_decoded, ws2dis.FORMATS)
    assert len(back) == len(conv), 'instruction count changed: %d -> %d' % (len(instrs), len(back))
    assert [op for op, _ in back] == [op for op, _ in conv], 'opcode sequence changed'
    assert [ops for _, ops in back] == [ops for _, ops in conv], 'operand roundtrip mismatch'
    assert back_tail == tail, 'tail changed'
    starts = set()
    p = 0
    for op, ops in conv:
        starts.add(p)
        p += 1 + len(ops)
    for op, ops in conv:
        for k in REBASE_OPS.get(op, ()):
            if len(ops) < k + 4:
                continue
            v = struct.unpack_from('<I', ops, k)[0]
            if v == 0:
                continue
            assert v in starts, \
                'rebased target %#x (op %#x field %#x) not at instruction start' % (v, op, k)
    return ws2.encode(out_decoded)


# ── 脚本级定向修补（`resource/script_bugfixes.json`）：批内插清屏 + 全局重定基 ──────
_BUGFIX_DEFAULT = None


def load_script_bugfixes(path=None):
    """读取 `resource/script_bugfixes.json`，返回 `fixes` 列表（表不存在时返回空列表）。"""
    import json
    import os
    if path is None:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        path = os.path.join(root, 'resource', 'script_bugfixes.json')
    if not os.path.exists(path):
        return []
    with open(path, encoding='utf-8') as fh:
        return list((json.load(fh) or {}).get('fixes') or [])


def _cstr_parts(ops):
    out = []
    for p in ops.split(b'\x00'):
        if not p:
            continue
        try:
            out.append(p.decode('cp932'))
        except UnicodeDecodeError:
            continue
    return out


def _batch_bounds(instrs, target_idx):
    """包含 `target_idx` 的 `0x64`…`0x65` 视觉批次区间 `(lo, hi)`（半开，含 64 与 65）；不在闭合批内返回 None。"""
    lo = target_idx - 1
    while lo >= 0:
        op = instrs[lo][1]
        if op == 0x64:
            break
        if op in (0x65, 0x14):
            return None
        lo -= 1
    if lo < 0 or instrs[lo][1] != 0x64:
        return None
    hi = target_idx + 1
    while hi < len(instrs):
        op = instrs[hi][1]
        if op == 0x65:
            return lo, hi + 1
        if op in (0x64, 0x14):
            return None
        hi += 1
    return None


def _row_zone_bounds(instrs, target_idx):
    """包含 `target_idx` 的行前缀区 `(zlo, zhi)`（上一条 `0x14` 之后到本行 `0x14` 之前）。"""
    zlo = target_idx
    while zlo > 0 and instrs[zlo - 1][1] != 0x14:
        zlo -= 1
    zhi = target_idx
    while zhi < len(instrs) and instrs[zhi][1] != 0x14:
        zhi += 1
    return zlo, zhi


def find_batch_clear_anchor(instrs, anchor):
    """在反汇编指令列表 `[(off, op, sz, ops), ...]` 中按语义锚点定位唯一指令下标。

    `anchor` 字段：`op`（整数，如 0x33）、`channel`、`image`（大小写不敏感）、
    可选 `zone_contains`（同槽前缀区内须出现该资源串）。
    必须恰好命中 1 处，否则抛 AssertionError。
    """
    want_op = int(anchor['op'])
    want_ch = anchor['channel']
    want_img = anchor['image'].upper()
    zone_need = (anchor.get('zone_contains') or '').upper()
    hits = []
    for i, (_off, op, _sz, ops) in enumerate(instrs):
        if op != want_op:
            continue
        parts = _cstr_parts(ops)
        if len(parts) < 2 or parts[0] != want_ch or parts[1].upper() != want_img:
            continue
        if zone_need:
            zlo, zhi = _row_zone_bounds(instrs, i)
            if not any(zone_need in p.upper()
                       for k in range(zlo, zhi)
                       for p in _cstr_parts(instrs[k][3])):
                continue
        hits.append(i)
    assert len(hits) == 1, '锚点 %r 须唯一命中，实测命中 %d 处: %s' % (
        anchor, len(hits), [hex(instrs[h][0]) for h in hits[:5]])
    return hits[0]


def _batch_has_clear(instrs, b_lo, target_idx, chan):
    """批内 `b_lo..target_idx` 是否已存在覆盖 `chan` 的 `0x37` 清屏（精确名/族清/`*`）。"""
    for k in range(b_lo + 1, target_idx):
        if instrs[k][1] != 0x37:
            continue
        parts = _cstr_parts(instrs[k][3])
        if not parts:
            continue
        c = parts[0]
        if c == '*' or c == chan or (c in ('bg', 'st') and chan.startswith(c)):
            return True
    return False


def _rebase_all_instrs(new_instrs, old_offs, orig_map_len):
    """按 `old_offs -> new_offs` 重定基 `0x01`/`0x02`/`0x06` 与 `0x0f` 内联 `06` 跳转。

    `old_offs` 与 `new_instrs` 等长；新插入指令给唯一负哨兵（如 -1）。
    返回 `(new_bytes, offset_map)`。
    """
    new_offs, p = {}, 0
    for (op, ops), o in zip(new_instrs, old_offs):
        if o >= 0:
            new_offs[o] = p
        p += 1 + len(ops)

    rebased = []
    for op, ops in new_instrs:
        for f in REBASE_OPS.get(op, ()):
            if len(ops) < f + 4:
                continue
            v = struct.unpack_from('<I', ops, f)[0]
            if v == 0:
                continue
            assert v in new_offs, '重定基失败：op %#x field %#x target %#x 不在原指令起点' % (op, f, v)
            ops = ops[:f] + struct.pack('<I', new_offs[v]) + ops[f + 4:]
        if op == 0x0F and ops:
            buf = bytearray(ops)
            q = 1
            for _ in range(ops[0]):
                q += 2
                while q < len(buf) and buf[q] != 0:
                    q += 1
                q += 1 + 2 + 1
                if q >= len(buf):
                    break
                if buf[q] == 0x06:
                    v = struct.unpack_from('<I', buf, q + 1)[0]
                    if v:
                        assert v in new_offs, '0x0f 条目跳转 %#x 不在原指令起点' % v
                        struct.pack_into('<I', buf, q + 1, new_offs[v])
                    q += 5
                elif buf[q] == 0x07:
                    q += 1
                    while q < len(buf) and buf[q] != 0:
                        q += 1
                    q += 1
            ops = bytes(buf)
        rebased.append((op, ops))
    out = b''.join(bytes([op]) + ops for op, ops in rebased)
    return out, new_offs


def insert_batch_clear(raw, fix, formats=None):
    """在闭合 `0x64`…`0x65` 视觉批次内、锚点指令之前幂等插入 `0x37 <clear_channel>\\0`。

    全脚本绝对偏移（`0x01`/`0x02`/`0x06`/`0x0f` 内联 `06`）统一重定基，
    明文 8 字节尾表与 `0x14`/`0x0f` 计数保持不变并回读自校验。
    返回 `(new_raw, changed, offset_map)`。
    """
    from tool import ws2
    fmts = ws2dis.FORMATS if formats is None else formats
    dec = ws2.decode(raw)
    ins, ok = ws2dis.disassemble(dec, formats=fmts)
    assert ok, 'insert_batch_clear 输入线性解析不自洽: %s' % fix.get('id')
    n14_before, n0f_before = ws2.tail_counts(dec)

    idx = find_batch_clear_anchor(ins, fix['anchor'])
    bounds = _batch_bounds(ins, idx)
    assert bounds is not None, '锚点 @0x%x 不在闭合的 0x64..0x65 视觉批次内: %s' % (ins[idx][0], fix.get('id'))
    b_lo, _b_hi = bounds
    chan = fix['clear_channel']

    # 幂等：批内锚点之前已存在覆盖该通道的 0x37 清屏 ⇒ 原样返回
    if _batch_has_clear(ins, b_lo, idx, chan):
        id_map = {o: o for o, _op, _sz, _ops in ins}
        return raw, False, id_map

    clear_ops = chan.encode('cp932') + b'\x00'
    new_instrs, old_offs = [], []
    for k, (off, op, _sz, ops) in enumerate(ins):
        if k == idx:
            new_instrs.append((0x37, clear_ops))
            old_offs.append(-1)
        new_instrs.append((op, ops))
        old_offs.append(off)

    out_dec, off_map = _rebase_all_instrs(new_instrs, old_offs, len(ins))
    n14_after, n0f_after = ws2.tail_counts(out_dec)
    assert (n14_after, n0f_after) == (n14_before, n0f_before), \
        'insert_batch_clear 不得改变 0x14/0x0f 计数: %s -> %s' % ((n14_before, n0f_before), (n14_after, n0f_after))
    body = out_dec[:-ws2.TAIL_LEN]
    assert body[-1] == 0xFF, 'insert_batch_clear 产物未以 0xff 收尾'
    new_raw = ws2.encode(body) + struct.pack('<II', n14_after, n0f_after)

    # 回读自校验
    verify_batch_clear(new_raw, fix, formats=fmts)
    return new_raw, True, off_map


def verify_batch_clear(raw, fix, formats=None):
    """验证脚本已满足 `fix` 声明的批内清屏，且闭合文法、全跳转目标与明文尾表均自洽。"""
    from tool import ws2
    fmts = ws2dis.FORMATS if formats is None else formats
    dec = ws2.decode(raw)
    ins, ok = ws2dis.disassemble(dec, formats=fmts)
    assert ok, '%s: 线性解析不自洽' % fix.get('id')
    idx = find_batch_clear_anchor(ins, fix['anchor'])
    bounds = _batch_bounds(ins, idx)
    assert bounds is not None, '%s: 锚点 @0x%x 不在闭合 0x64..0x65 批内' % (fix.get('id'), ins[idx][0])
    b_lo, _b_hi = bounds
    chan = fix['clear_channel']
    assert _batch_has_clear(ins, b_lo, idx, chan), \
        '%s: 锚点 @0x%x 所在批内缺少 0x37 %s' % (fix.get('id'), ins[idx][0], chan)

    starts = {x[0] for x in ins}
    for off, op, _sz, ops in ins:
        for f in REBASE_OPS.get(op, ()):
            if len(ops) >= f + 4:
                v = struct.unpack_from('<I', ops, f)[0]
                if v:
                    assert v in starts, '%s: op %#x@0x%x 目标 %#x 不在指令起点' % (fix.get('id'), op, off, v)
        if op == 0x0F:
            for e in ws2.choice_entries(dec, off):
                if e[4] == 'abs' and e[5]:
                    assert e[5] in starts, '%s: 0x0f@0x%x 条目目标 %#x 不在指令起点' % (fix.get('id'), off, e[5])
    _ok_t, _bad_t = ws2.check_tails({fix.get('script', '?'): raw})
    assert not _bad_t, '%s: 明文尾表异常 %s' % (fix.get('id'), _bad_t)
    return True
