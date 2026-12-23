# -*- coding: utf-8 -*-
"""演出同步（演出状态对账）共享库 —— 产出端脚本与闸共用同一套判据。

方针（见 doc/restoration-route.md §7 V-10）：
**与原版相比，每类演出（语音 / CG / 立绘 / 背景）要么两侧同时存在且相等，要么都不存在。**

两版命名差异
------------
* **立绘**：Steam 用 `ST_<罗马字>_<姿势>.PNA`、原版用 `<字母><日文名>_<姿势>.PNA`，
  两套命名**一一对应但内容不保证相同** ⇒ 比之前先用 `norm_sprite` 归一。
  ⚠️ **归一 ≠ 等价**：实测 97 个 `ST_*.PNA` 里 **59 个的尾部差分（表情）层被 Steam 改过**
  （底图逐层像素全同、尾部差分不同），而且**两版脚本列的图层 id 列表也不同**
  （例：产物 `0x39` 列 `{46,29}` ↔ 原版 `{50,39}`）。⇒ 归一只能说「同一姿势」，
  **不能当作「同一张画」或「同一层编排」的证据**；立绘的差分层复原走**按槽 `replace`**
  （带回原版图名 ＋ 原版 id 列表），只换成员字节不够。见 doc/resource-naming.md §3。
* **背景**：文件两版同名（实测 `BG*` 两版归档皆有），但**通道号可能不同**
  （原版 `bg01` ↔ Steam `bg02`，Steam 用 `bg01` 放 CG 替身）⇒ 判「多不多」按
  **在屏图名集合**，不按通道号。
* **CG**（`ev` 通道）：同名；CG 序列另有 `script/checks/cg_seq_check.py` 专管，
  本库把 `ev` 的差异一律降为 `review`，不自动处置。

own / eff
---------
* `own`＝该槽**自带**的演出（该槽 `0x14` 之前、上一条 `0x14` 之后的指令）。
* `eff`＝该槽读到时**在屏**的演出（含前一格延续；语音/画面都是延续语义，
  见 doc/file-formats.md「格内指令的归属次序」）。
"""
import json
import os
import re

from . import censormap
import struct

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SPRITE_MAP = {
    'ST_KOTORI': 'A小鳥', 'ST_AGEHA': 'Bあげは', 'ST_AMANE': 'C天音',
    'ST_ASA': 'D亜紗', 'ST_YORU': 'E夜瑠', 'ST_HIBARI': 'Fひばり',
    'ST_HOTARU': 'Gほたる', 'ST_AKARI': 'H朱莉', 'ST_KANAKO': 'I佳奈子',
    'ST_TATUYA': 'J達也', 'ST_MASATUGU': 'K柾次', 'ST_KUJIRA': 'L鯨',
    'ST_AOI': 'M碧', 'ST_ISUKA': 'Nイスカ', 'ST_SANAE': 'O早苗',
    'ST_RYOKO': 'P亮子', 'ST_YUKA': 'Q由佳', 'ST_HAT': 'Rハット',
    'ST_TAKAO': 'S隆夫',
}

_STR_RX = re.compile(rb'[\x20-\x7e\x80-\xff]{1,}\x00')
DISPLAY = (0x33, 0x34)
CLEAR = 0x37
VOICE = 0x28
BGM = 0x1E
ROW = 0x14

# **族级清屏**：操作数不带通道号的 `clear bg`／`clear st` 一次清掉该族全部通道
# （实测原版 `st` 160 处／`ev` 184 处／`bg` 20 处／`movie` 12 处）。旧模型只按精确通道名
# 弹栈，`state.pop('bg')` 对 `bg01`／`bg02` 无效 ⇒ 把已清掉的图继续算作在屏，
# 实测会把残留窗口高估 3.5 倍、并造出整组幽灵残留（占当次读数 18%）。
FAMILY = ('bg', 'st')

# **通配清屏**：`37 *` 一次清掉**全部**通道（脚本开头/场景切换的复位用法；实测本作
# Steam 侧 340 处 / 原版 146 处）。
# 旧模型把它当成「没见过的通道名」⇒ `pop_clear` 弹不动任何东西，于是「`37 *` 之后
# 画面其实已经清空」这件事在状态模型里**不存在**。实机症状：还原块的显示被排在
# `37 *` 之前执行 ⇒ 刚画上去就被清掉 = **黑背景**（见 doc/lessons-learned.md 「补块提前缀区开头」条）。
WILDCARD = '*'

CLEAR_ALL = (WILDCARD,) + FAMILY


def _pair(x):
    """兼容 `(off, op, size, ops)` 与 `(op, ops)` 两种指令表示。"""
    return (x[1], x[3]) if len(x) == 4 else (x[0], x[1])


def pop_clear(state, chan):
    """清屏（族级/通配展开）：`*` 清全部通道，`bg`／`st` 清同一族全部通道，其余按名清。"""
    if chan == WILDCARD:
        state.clear()
    elif chan in FAMILY:
        for k in [k for k in state if k.startswith(chan)]:
            state.pop(k)
    else:
        state.pop(chan, None)


def clear_hits(chan, state):
    """这次清屏会不会动到 `state` 里的在屏通道（通配/族级按展开口径判）。"""
    if chan == WILDCARD:
        return bool(state)
    if chan in FAMILY:
        return any(k.startswith(chan) for k in state)
    return chan in state


def row_setters(instrs):
    """逐 `14` 行的 **(在屏状态, 赋值块)**。

    * 状态：族级清屏已展开（与 `perf_rows` 同口径）；
    * 赋值块 `setters[r][chan] = (i0, i1)`：把该通道赋成 `states[r][chan]` 的那一次
      **显示块**在 `instrs` 里的下标区间（显示指令＋图层伴生＋前置 `64`）——
      写盘器做「状态对齐」时照抄这一段的字节。

    返回 `(states, setters)`，下标与 `14` 出现序一一对应。
    """
    ins = [_pair(x) for x in instrs]
    states, setters = [], []
    state, setter, i, n = {}, {}, 0, len(ins)
    while i < n:
        op, ops = ins[i]
        if op == ROW:
            states.append(dict(state))
            setters.append(dict(setter))
            i += 1
            continue
        if op in DISPLAY:
            s = _strs(ops)
            if len(s) >= 2 and _is_img_chan(s[0]):
                lo = i
                if lo - 1 >= 0 and ins[lo - 1][0] == 0x64:
                    lo -= 1
                k = i + 1
                while k < n and (ins[k][0] in BLOCK_OPS or _is_layer_order(*ins[k])):
                    k += 1
                state[s[0]] = norm_sprite(s[1])
                setter[s[0]] = (lo, k)
                i = k
                continue
        elif op == CLEAR:
            s = _strs(ops)
            if s:
                c = s[0]
                keys = (list(setter) if c == WILDCARD
                        else ([k for k in setter if k.startswith(c)] if c in FAMILY else [c]))
                for k in keys:
                    setter.pop(k, None)
                pop_clear(state, c)
        i += 1
    return states, setters


def pairing_set(instrs):
    """`st*`／`bg*` 通道上出现过的 **(通道, 归一图名)** 配对集合。

    用途：判某个 Steam 显示是不是「外来配对」（原版从未这样用过该通道）——
    V-10／V-11 的守卫判据：**不得按「图名是不是 CG」整类豁免**（原版自己就有 243 个
    「CG 名图挂 `st*/bg*` 通道」的配对），只能按配对判。
    """
    out = set()
    for x in instrs:
        op, ops = _pair(x)
        if op not in DISPLAY:
            continue
        s = _strs(ops)
        if len(s) >= 2 and (s[0].startswith('st') or s[0].startswith('bg')):
            out.add((s[0], norm_sprite(s[1])))
    return out


def _strs(ops):
    """NUL 定界串列表；**纯符号的通道名（`*` = 全部通道）必须保留**。

    过滤只丢「解出来是垃圾」的项（既无字母数字、也非宽字符），但 `37 *` 的通配清屏
    正是纯符号名——早期版本把它一并丢掉，于是「`37 *` 已清空画面」在状态模型里消失，
    演出同步闸对「显示被排到 `37 *` 之后清掉」这类缺陷结构性沉默（见 doc/lessons-learned.md 「补块提前缀区开头」条）。
    """
    out = []
    for m in _STR_RX.finditer(ops):
        try:
            t = m.group(0)[:-1].decode('cp932')
        except UnicodeDecodeError:
            continue
        if t == WILDCARD or any(c.isalnum() or ord(c) > 0x2000 for c in t):
            out.append(t)
    return out


def norm_sprite(name):
    """立绘名归一：Steam `ST_<ROLE>_<pose>` → 原版 `<角色码>_<pose>`。

    另外把 **9XX 命名隔离**的原版画名折算回原编号（`BEF_03_901B` → `BEF_03_001B`）——
    两张画是同一张画面的两极（Steam 全年龄版 / 原版），演出比对时按同一帧身份处理。
    """
    if not name:
        return name
    name = censormap.normalize(name)
    m = re.match(r'^(ST_[A-Z]+)_(.*)$', name, re.I)
    if m:
        base = SPRITE_MAP.get(m.group(1).upper())
        if base:
            return base + '_' + m.group(2)
    return name


def layer_ids(rows, chan=None):
    """该槽前缀区里 `0x39`（建层）指令列出的**子图层 id 列表**（按出现顺序）。

    操作数格式（`tool/ws2fmt.txt` 的 0x39 = `06 08 00 00 07 01 ff`）：
    `<通道名>\0` ＋ 1 字节 ＋ 1 字节 ＋ **1 字节条数** ＋ 条数 × u16（子图层 id）。
    实测 p560 `{46,29}` / 原版 o560 `{50,39}`——脚本就是**按这些 id** 让引擎从 PNA 里取子图。
    """
    out = []
    for op, ops in rows:
        if op != 0x39:
            continue
        s = _strs(ops)
        if not s or (chan is not None and s[0] != chan):
            continue
        rest = ops.split(b'\x00', 1)[1]
        if len(rest) < 3:
            continue
        for k in range(rest[2]):
            if 3 + 2 * k + 2 > len(rest):
                break
            out.append(struct.unpack_from('<H', rest, 3 + 2 * k)[0])
    return out


def subimage_verdict(cur_tab, org_tab, ids_cur, ids_org):
    """逐位比「脚本引用的子图」→ `'same'` / `'repoint'` / `'import'`。

    `cur_tab` ＝**当前加载的那个 PNA** 的子图表（`tool/subimg.subimage_table` 的产物；
    产物侧规则＝Steam 归档里有该名就用 Steam 的，否则用原版的），`org_tab` ＝原版那张。
    判「同」的两种情形：**成员内嵌图片字节相同**，或**像素相同**（仅重编码噪声）。

    三档（对应用户定下的逐位流程）：
    - `same`：每位都已相同 ⇒ **不动**；
    - `repoint`：有差异，但**原版那张在当前的 PNA 里另有相同子图** ⇒ 只需改脚本里那一项 id；
    - `import`：有差异且当前 PNA 里找不到 ⇒ **原版独有** ⇒ 须引入原版 PNA
      （同名成员 ⇒ 整名覆盖为原版字节；异名 ⇒ 换用原版成员）。
    """
    if not ids_cur or not ids_org:
        return 'unknown'
    cur_pix = {h for _b, h in cur_tab.values()}
    need_repoint = False
    for k in range(min(len(ids_cur), len(ids_org))):
        a = cur_tab.get(ids_cur[k])
        b = org_tab.get(ids_org[k])
        if b is None:
            # 该 id 在**原版子图表**里不存在 ⇒ 说明本成员上「0x39 的 u16 不等于子图 layer_id」
            # （实测仅 39 处，集中在 `Rハット_01W`、`KUSA01S` 等小立绘；其余 10,465 处成立）
            # ⇒ 本判据对这类成员**不适用**，交人工，不自动处置也不报错。
            return 'unknown'
        if a is None:
            return 'import'
        if a[0] == b[0] or a[1] == b[1]:
            continue
        if b[1] in cur_pix:            # 原版那张在本 PNA 内另有相同子图
            need_repoint = True
        else:
            return 'import'
    return 'repoint' if need_repoint else 'same'


def perf_rows(instrs):
    """逐 `14` 槽 → {'own': {...}, 'eff': {...}}。

    `own` 只含本槽自带演出；`eff` 为含延续的末值（`ev`／`st*`／`bg*`／`bgm` 延续，
    `voice` 逐行）。显示值为**归一后**的图名。
    """
    state, rows, own, voice = {}, [], {}, []
    for _off, op, _sz, ops in instrs:
        s = _strs(ops)
        if op in DISPLAY and len(s) >= 2:
            chan, name = s[0], norm_sprite(s[1])
            own.setdefault('display', {})[chan] = name
            state[chan] = name
        elif op == CLEAR and s:
            own.setdefault('clear', set()).add(s[0])
            # 同前缀内「设后即清」⇒ 净效果为无；族级清屏（`bg`／`st`）展开到各通道
            for c in ((list(own.get('display') or {}) if s[0] == WILDCARD
                       else [k for k in (own.get('display') or {}) if k.startswith(s[0])])
                      if s[0] in CLEAR_ALL else [s[0]]):
                (own.get('display') or {}).pop(c, None)
            pop_clear(state, s[0])
        elif op == BGM and s:
            own.setdefault('bgm', []).append(s[0])
            state['bgm'] = s[0]
        elif op == VOICE and len(s) >= 2:
            if s[0].lower().startswith('char'):
                v = [x for x in s if x.upper().endswith('.OGG')]
                if v:
                    voice = v
                    own['voice'] = v
            else:
                own.setdefault('se', []).append(s[1])
        elif op == ROW:
            eff = dict(state)
            eff['voice'] = voice
            rows.append({'own': own, 'eff': eff})
            own, voice = {}, []
    return rows


def _is_img_chan(chan):
    r"""图像类通道：`ev`／`st\d+`／`bg\d+`（排除 `bgm`）。"""
    return chan == 'ev' or bool(re.match(r'^(st|bg)\d', chan))


# 路线/场景代码（= Rio.arc 脚本名前缀）；与 script/checks/cg_seq_check.py 的 `ROUTES` 同源。
ROUTES = {'AFT', 'BEF', 'HOT', 'HUS', 'KAN', 'NOV', 'AGS', 'KOT', 'AMA', 'HUT'}
_CG_RX = re.compile(
    r'^(?:(?:CSEV|AFT|BEF|HOT|HUS|KAN|NOV|AGS|KOT|AMA|HUT)_\d{2,4}_\d{2,4}[A-Z]?'
    r'|FDSDEV\d{2,4}_\d{2,4}[A-Z]?)\.PNG$', re.I)


def is_cg_name(name):
    """图名是不是 **CG** —— 权威口径与 `script/checks/cg_seq_check.py::is_cg` 完全一致
    权威口径：CG ＝ 名字形如 `{路线名}_{编号}`（`AGE_06_001S`、`KOT_12_003B`）；
    其余（`BG*`／`SKY*`／`EST_*`／`CUTIN_*`／`COM_*`／`ST*`／`IMD*`／`MOS*`）是**其他素材**。

    ⚠️ **为什么判据要按「图名」而不是「通道名」**：Steam 会把**第二张 CG 塞进 `bg` 通道**
    （B→S 交叉淡入的那一层），于是通道名会说谎——按通道判会把 CG 层当「背景」删掉/换掉，
    既破坏 CG 序列，又让 `cg_seq_check` 报出本不该有的缺口。
    **CG 一律归 `cg_seq_check` + `cg_site_rewrites.json` 管，
    本机制不碰**（无论它落在哪个通道）。
    """
    if not name:
        return False
    return bool(_CG_RX.match(name.upper()))


def sb_chan(chan, name):
    """是不是本机制该管的**立绘/背景**通道：`st*`/`bg*` 且图名**不是 CG**。

    ⚠️ **仅用于产出端/闸的判读面**（判「这显示是不是多余演出」）；写盘器 `replace` 的
    **删除**用 `is_sb_channel()`（只看通道）——整槽替换时 CG 名图也要删，删掉的部分由补块
    带回原版行自己的块。旧版把本函数也用在删除上，造成 CG 名图「既不删也不读数」的盲区。
    """
    return is_sb_channel(chan) and not is_cg_name(name)


# ── 站点「无需还原」判定（`replace` 的前置检验，产出端与闸共用）───────────────
# 判据三合一（用户 2026-10-21 定案）：
#   ① 文本侧无需还原（`restore_scope` 该槽不落在任何非 `no_action` 区间里）；
#   ② 该槽的**演出序列**已与来源原版行逐条相同（顺序也相同）；
#   ③ 演出引用的素材在交付面且是**原生**的（在 `backup/` 里存在、且 CG/立绘没被
#      Steam 改画而我们又没覆盖回原版）。
# 三条全中 ⇒ 该站点属于「本来就对」，改写是纯噪声：跳过替换、字节保持 Steam 原样。
# 只记构建报告，不落表（`perf_sync_map` / `restore_plan` / `restore_scope` 已经三表同源，
# 再派生一张必然漂移）。
NAME_RX = re.compile(rb'[A-Za-z0-9_\-\.]{3,}\.(?:PNG|PNA|OGG|BMP|JPG|WAV|FX)\Z', re.I)
IMG_EXT = ('.png', '.pna', '.mos')


def delivery_names(backup_dir):
    """交付面（`backup/`，表扫读）里的成员名集合（小写）。"""
    from tool import arcbuild
    out = set()
    for fn in sorted(os.listdir(backup_dir)):
        if fn.lower().endswith('.arc'):
            out |= {n.lower() for n in arcbuild.names(os.path.join(backup_dir, fn))}
    return out


def censored_kept_names():
    """`censor_map.json` 里判 `keep` 的成员名（小写）：Steam 改画版被保留 ⇒ 非原生。"""
    p = os.path.join(ROOT, 'resource', 'censor_map.json')
    if not os.path.exists(p):
        return set()
    with open(p, encoding='utf-8') as fh:
        data = json.load(fh)
    return {m['name'].lower() for m in data.get('members') or []
            if m.get('action') != 'overwrite'}


def scope_text_clean(scope_rec, slot):
    """该 Steam 槽是否**不需要还原文本**（不落在任何非 `no_action` 的 `restore_scope` 区间里）。"""
    for reg in (scope_rec or {}).get('regions') or []:
        if reg.get('action') in (None, 'no_action'):
            continue
        a, b = (reg.get('steam_range') or [0, -1])[:2]
        if a <= slot <= b:
            return False
    return True


def site_noop(steam_sig, orig_sig, deliver, kept):
    """(是否无需还原, 原因)。`*_sig` 见 `writer.perf_zone_sig` / `perf_expected_sig`。"""
    if steam_sig != orig_sig:
        return False, 'presentation-differs'
    for op, ops in orig_sig:
        if op not in (0x33, 0x34, 0x28, 0x1E, 0x66):
            continue
        for seg in ops.split(bytes((0,))):
            if not NAME_RX.match(seg):
                continue
            name = seg.decode('ascii', 'replace').lower()
            if name not in deliver:
                return False, 'asset-missing:%s' % name
            if name.endswith(IMG_EXT) and name in kept:
                return False, 'asset-censored-kept:%s' % name
    return True, 'ok'


def is_sb_channel(chan):
    """通道是不是 `st*`／`bg*`（不论图名形状）——写盘器 `replace` 与闸的期望模型共用。"""
    return bool(chan) and (chan.startswith('st') or chan.startswith('bg'))


# 显示块的图层伴生操作码：`39` 建层、`04 LAYER_ORDER` 调用、`09` 图层权重、
# `46` 图层定位、`3e`/`65`/`66` 块尾标记/转场/掩膜；显示指令本身为 `33`/`34`，前置 `64`。
# `0b`（布尔状态写入）与 `04 CG_ACHIEVEMENT` 夹在块内时**属块的一段**（块要连续扫过去，
# 不得截断导致后续 `04 LAYER_ORDER`/`46`/`65` 孤儿残留），但**不随块搬运或删除**
# ——状态写入与成就钩子留在原位（批外）。
BLOCK_OPS = {0x09, 0x0B, 0x39, 0x3E, 0x46, 0x65, 0x66}
BLOCK_MOVE_SKIP = {0x0B}
VISUAL_OPS = {0x33, 0x34, 0x35, 0x37}


def _is_layer_order(op, ops):
    return op == 0x04 and ops.split(b'\x00')[0] == b'LAYER_ORDER'


def _is_cg_achievement(op, ops):
    return op == 0x04 and ops.split(b'\x00')[0] == b'CG_ACHIEVEMENT'


def is_batch_preserve(op, ops):
    """视觉批次清理时必须原位保留的指令（`0b` 状态/解锁对、`04 CG_ACHIEVEMENT` 成就钩子）。"""
    return op in BLOCK_MOVE_SKIP or _is_cg_achievement(op, ops)


def visual_batches(instrs):
    """把一段指令序列（`[(op, ops), ...]` 或 4 元组）切分为 `0x64`…`0x65` 视觉批次。

    返回 `[{'start': int, 'end': int, 'closed': bool}]`（半开区间 `[start, end)`，
    包含开批 `0x64` 与闭批 `0x65`；若 `0x64` 后未见 `0x65` 即遇下一 `0x64`/`0x14`/结尾，
    `closed=False`）。供 `writer._perf_block_kill` 按完整视觉批次清理，防止删掉
    `0x64`+`33/34` 后遗留悬空 `0x65`/`0x66`/`0x46`/`04 LAYER_ORDER`。
    """
    ins = [_pair(x) for x in instrs]
    out = []
    i, n = 0, len(ins)
    while i < n:
        op, _ops = ins[i]
        if op == 0x64:
            j = i + 1
            closed = False
            while j < n:
                op2 = ins[j][0]
                if op2 == 0x65:
                    j += 1
                    closed = True
                    break
                if op2 in (0x64, ROW):
                    break
                j += 1
            out.append({'start': i, 'end': j, 'closed': closed})
            i = j
        else:
            i += 1
    return out


def check_visual_grammar(instrs):
    """检查整条脚本指令流的 `0x64`…`0x65` 视觉批次文法。

    返回 `[{'kind': 'dangling_65'|'dangling_66', 'row': int, 'idx': int, 'off': int}]`：
    仅报结构性悬空（批外 `0x65`、批外 `0x66`）。两版官方脚本本身含少量嵌套 `0x64` 与
    批外 `33`/`34`，故回归闸按「产物不得比基线/原版新增悬空 `0x65`/`0x66`」判定。
    """
    issues = []
    in_batch = False
    row = 0
    for idx, x in enumerate(instrs):
        off = x[0] if len(x) == 4 else idx
        op, _ops = _pair(x)
        if op == ROW:
            row += 1
            continue
        if op == 0x64:
            in_batch = True
        elif op == 0x65:
            if not in_batch:
                issues.append({'kind': 'dangling_65', 'row': row, 'idx': idx, 'off': off})
            in_batch = False
        elif op == 0x66:
            if not in_batch:
                issues.append({'kind': 'dangling_66', 'row': row, 'idx': idx, 'off': off})
    return issues


def _str_at(ops):
    """操作数首个 NUL 定界字符串（cp932）。"""
    s = _strs(ops)
    return s[0] if s else None


def image_blocks(instrs):
    """某行**前缀区**（`[(op, ops), ...]`）内的图像演出块，按原顺序。

    返回 `[{'kind':'display'|'clear', 'chan':str, 'name':str|None, 'idx':[下标]}]`：
    `display` 块＝显示指令（`33`/`34`，图像通道）＋其后连续的图层伴生
    （`39`/`04 LAYER_ORDER`/`09`/`46`/`3e`/`65`/`66`，跨越 `0b`/`04 CG_ACHIEVEMENT`），
    前置 `64` 一并带上；`clear` 块＝`37 <图像通道>`。
    """
    out, j, n = [], 0, len(instrs)
    while j < n:
        op, ops = instrs[j][0], instrs[j][1]
        s = _strs(ops)
        if op in DISPLAY and len(s) >= 2 and _is_img_chan(s[0]):
            lo = j
            if lo - 1 >= 0 and instrs[lo - 1][0] == 0x64:
                lo -= 1
            k = j + 1
            while k < n and (instrs[k][0] in BLOCK_OPS
                             or _is_layer_order(*instrs[k][:2])
                             or _is_cg_achievement(*instrs[k][:2])):
                k += 1
            out.append({'kind': 'display', 'chan': s[0], 'name': s[1],
                        'idx': list(range(lo, k))})
            j = k
        elif op == CLEAR and s and _is_img_chan(s[0]):
            # 只收**精确通道名**的清屏（`37 st01\0`）。族级（`37 st\0` / `37 bg\0`）与
            # 通配（`37 *\0`）按「一族 / 全盘」处理（见 `pop_clear` / `clear_hits`），
            # 不按单通道入块：`replace` 现在是**整段替换**（doc/restoration-route.md §5.1），
            # 这里的块划分只服务 `drop` 与状态对齐。
            out.append({'kind': 'clear', 'chan': s[0], 'name': None,
                        'idx': [j]})
            j += 1
        else:
            j += 1
    return out


def row_instrs(instrs):
    """逐 `14` 槽的前缀区指令列表（`[(op, ops), ...]`，不含 `14` 自身）。

    归属口径与 `perf_rows` 一致：**上一条 `14` 之后 → 本槽 `14` 之前**的指令属本槽。
    """
    rows, cur = [], []
    for ins in instrs:
        if ins[1] == ROW:
            rows.append(cur)
            cur = []
        else:
            cur.append((ins[1], ins[3]))
    return rows


def images(state):
    """在屏/自带的图名集合（归一后），不含 `bgm`／`voice`。"""
    return {v for k, v in state.items() if _is_img_chan(k)}


def ev_name(state):
    return state.get('ev')


def classify(prod_own, prod_eff, orig_eff):
    """本槽自带演出 vs 原版对齐行的**在屏**演出 → (extra, review, ev_extra)。

    * `extra`：本槽自带的 `st*`／`bg*` 显示是**多余演出**（原版在屏没有这张图），删。
      判据（容忍两版**通道号错位**，如原版 `bg01` ↔ Steam `bg02`）：
        图名 ∉ 原版在屏图名集合 ∧（原版该通道没有图 ∨ 原版该通道那张图在产物**别处**
        仍在屏）——后一条把「通道号错位、原图仍在屏」与「原版该通道是**另一张图**且
        产物没有」区分开：前者本图多余（删），后者属**取值不同**（不删，登记 review）。
    * `review`：其余差异（原版该通道是另一张图且产物没有 = different；原版在屏有、
      产物没有 = missing），逐条登记供人工裁定，不自动处置。
    * `ev_extra`：`ev` 通道的多余显示单列（CG 序列另有 `cg_seq_check.py` 专管）。
    """
    o_img = images(orig_eff)
    p_img = images(prod_eff)
    extra, review, ev_extra = [], [], []
    for chan, name in sorted((prod_own.get('display') or {}).items()):
        if name in o_img:
            continue                                  # 原版在屏也有这张图 ⇒ 不多余
        if sb_chan(chan, name):                       # `st*`/`bg*` 且**图名不是 CG**
            if chan not in orig_eff or orig_eff[chan] in p_img:
                extra.append(chan)
            else:
                review.append({'kind': 'different', 'chan': chan,
                               'prod': name, 'orig': orig_eff.get(chan)})
        elif chan == 'ev':
            ev_extra.append(chan)
        # 其余（`st*`/`bg*` 通道但**图名是 CG**）不进本机制：CG 归 cg_seq_check 管
    for chan in sorted(set(orig_eff) - set(prod_eff)):
        if _is_img_chan(chan) and orig_eff[chan] not in p_img:
            review.append({'kind': 'missing', 'chan': chan,
                           'prod': None, 'orig': orig_eff[chan]})
    return sorted(extra), review, sorted(ev_extra)


_QUIRKS = None


def _quirks():
    global _QUIRKS
    if _QUIRKS is None:
        p = os.path.join(ROOT, 'resource', 'carrier_quirks.json')
        out = {}
        if os.path.exists(p):
            for x in json.load(open(p, encoding='utf-8')).get('quirks', []):
                if x.get('kind') not in ('false_anchor', 'missing_seam'):
                    continue
                s = (x.get('mechanical') or {}).get('steam') or []
                if len(s) != 2:
                    continue
                out.setdefault(x['script'], set()).update(range(s[0], s[1] + 1))
        _QUIRKS = out
    return _QUIRKS


_ALIGN_FIX = None


def align_fixes():
    """`resource/align_fixes.json` —— 人工定案的逐槽对齐 → `{(脚本, steam 槽): 原版行|None}`。

    残余对齐评审的落地形态：机械可判的（承载图 anchor/match、语音自证、1:1 内插）不入本表；
    只有「承载图给不出映射 ∧ 语音自证失败 ∧ 缺口非 1:1」的槽才由人工定案写在这里。
    `None` ＝ 该槽无对应原版行（Steam 自写）⇒ 从对齐来源剔除。
    """
    global _ALIGN_FIX
    if _ALIGN_FIX is None:
        p = os.path.join(ROOT, 'resource', 'align_fixes.json')
        out = {}
        if os.path.exists(p):
            for sc, m in (json.load(open(p, encoding='utf-8')).get('fixes') or {}).items():
                for k, r in m.items():
                    out[(sc, int(k))] = (None if r is None else int(r))
        _ALIGN_FIX = out
    return _ALIGN_FIX


def align_map(script, carrier):
    """Steam 槽 → 原版行：承载图 `anchor`/`match` **等长**块线性内插。

    **剔除已知假锚/漏缝**：`resource/carrier_quirks.json` 里 `kind ∈ {false_anchor,
    missing_seam}` 的机械配对不得用作演出同步的对齐来源——机械配错会把**别的行**的演出
    搬过来。
    **人工定案优先**：`resource/align_fixes.json` 的条目覆盖推断值（`null` ＝ 剔除）。
    """
    s2o = {}
    for b in carrier[script]['blocks']:
        if b['kind'] not in ('anchor', 'match'):
            continue
        o, s = b.get('orig'), b.get('steam')
        if not o or not s or (o[1] - o[0]) != (s[1] - s[0]):
            continue
        for k in range(s[1] - s[0] + 1):
            s2o[s[0] + k] = o[0] + k
    for k in _quirks().get(script, ()):
        s2o.pop(k, None)
    for (sc, k), r in align_fixes().items():
        if sc != script:
            continue
        if r is None:
            s2o.pop(k, None)
        else:
            s2o[k] = r
    return s2o


def voice_align(s_own, o_own, s2o, override=False):
    """按**本槽自带语音号**校正/补齐 Steam 槽 → 原版行的对齐。

    语音号是**自证**的对位信号：整脚本内同号行唯一即可定案，且判定本身即「两侧语音号
    相等」这条可信度判据。两种用法：

    * `override=False`（缺省）：只给承载图**给不出映射**的槽（`ambiguous` 块中部）补对齐；
    * `override=True`：承载图给了映射、但该槽语音与映射到的原版行**不一致**且语音号在
      整脚本内唯一时，**以语音为准改写**该映射（承载图的机械锚可能是假锚，见
      `resource/carrier_quirks.json`）。

    找不到唯一同号行 ⇒ 保留原映射（`override` 时）或不补（否则）。
    返回补齐/校正后的 `{steam 槽: 原版行}`（新 dict，不改入参）。
    """
    by_voice = {}
    for i, r in enumerate(o_own):
        for v in (r.get('voice') or []):
            by_voice.setdefault(v, []).append(i)
    out = dict(s2o)
    for k, r in enumerate(s_own):
        vs = r.get('voice') or []
        if len(vs) != 1:
            continue
        cand = by_voice.get(vs[0]) or []
        if len(cand) != 1:
            continue
        cur = out.get(k)
        if cur is None:
            out[k] = cand[0]
        elif override and cur != cand[0] and vs[0] not in (o_own[cur].get('voice') or []):
            out[k] = cand[0]
    return out


def interp_align(s2o):
    """在两个**已对齐**槽之间补 1:1 缺口：两侧空档长度相等时逐槽内插。

    承载图的 `ambiguous` 块中部给不出映射，但若某个缺口两侧的「未对齐槽数」与
    「原版行数」相等，则该段是 1:1（只是机械锚没钉上）⇒ 逐槽内插。长度不等 ⇒ 不插
    （真缺口，交人工）。
    """
    ks = sorted(s2o)
    out = dict(s2o)
    for a, b in zip(ks, ks[1:]):
        gap_k = b - a - 1
        gap_r = s2o[b] - s2o[a] - 1
        if gap_k > 0 and gap_k == gap_r:
            for i in range(1, gap_k + 1):
                out[a + i] = s2o[a] + i
    return out


def product_sequence(drops, inserts, n_steam):
    """复现写盘器的产物槽序：`[('steam', k) | ('orig', r), ...]`。

    与 `tool/writer.rebuild_host`／`script/verify_sync.expected_sequence` 同口径
    （锚点已由计划器 normalize 到保留槽）。
    """
    by_anchor = {}
    for a, r0, r1 in inserts:
        by_anchor.setdefault(a, []).append((r0, r1))
    seq = []
    for r0, r1 in sorted(by_anchor.get(-1, [])):
        seq.extend(('orig', r) for r in range(r0, r1 + 1))
    drp = set(drops)
    for k in range(n_steam):
        if k not in drp:
            seq.append(('steam', k))
        for r0, r1 in sorted(by_anchor.get(k, [])):
            seq.extend(('orig', r) for r in range(r0, r1 + 1))
    return seq


def restored_scope(s_own, o_own, drops, inserts, n_steam):
    """逐 Steam 保留槽 k：k 设置的显示**是否在「还原演出在屏」的行上仍然在屏**。

    用于把演出同步**限制在还原范围内**：只有「还原内容在屏时也看得见」的 Steam 演出
    才做同步；否则两侧差属 Steam 与原版的版本差（如 AGE_010 前段的 `BG20B_01B/S`、
    立绘姿势差），不属还原范围（改动面收敛，见 doc/restoration-route.md §2）。
    """
    origin_src, setter = {}, {}
    out = {}
    for kind, idx in product_sequence(drops, inserts, n_steam):
        own = (s_own[idx] if kind == 'steam' else o_own[idx]).get('display') or {}
        for chan in own:
            origin_src[chan] = kind
            setter[chan] = idx if kind == 'steam' else None
        if any(v == 'orig' for v in origin_src.values()):
            for chan, src in origin_src.items():
                if src == 'steam' and setter[chan] is not None:
                    out[setter[chan]] = True
    return out


# ── 跨脚本接缝（seam）────────────────────────────────────────────────────────
# 机制前提（移植姊妹作「跨脚本接缝」判据，见 doc/restoration-route.md §4.1、
# doc/lessons-learned.md「跨脚本跳转不重置在屏状态」条）：
# `0x07 <脚本名>` 只是「换一个脚本接着跑」——它**不重置在屏图层**。所以
# 「某脚本第一行看到什么」取决于**谁跳进来**（前序脚本末尾的画面会被带进目标脚本），
# 而单脚本视角（`row_setters`／`perf_rows` 从空屏起算）在结构上看不见这件事。
#
# 姊妹作的缺陷形态：Steam 在被删段收场处新增一幕全黑图（`st03 = BG00_01S.PNG`），
# 整脚本回填后该黑幕无人接管、一路盖住新还原的场景 ⇒ **黑屏**。
#
# 本项目实测（2026-11-22，原版目录就位后）：scope 8 脚本的入口差集**全为空**，
# 未出现该缺陷——本作唯一整脚本回填 `AGS_001` 的每条入边前序末尾通道（`bg01`）
# 都在目标头部前 3 条指令内被自己的显示覆盖。故本模块当前只服务**闸**，
# 产出端不插入任何清屏（插入无必要的清屏会改变首帧淡入）。
#
# 判据（三层，逐层收窄；上层只是诊断，下层才是缺陷判据）：
#   ① 并集差  = ∪{前序末尾通道}（产物） − ∪{前序末尾通道}（原版）    → 诊断
#   ② 残留    = 前序末尾通道中、目标**前缀区**（首条 `0x14` 之前）未接管的  → 诊断
#   ③ 携入    = 残留中、其值**原样活到目标首行**的                        → 缺陷
# 判据 ③ 是缺陷口径：只有「前序的图真的一路留到目标首行」才会让玩家看到错画面。
# ② 里「被同一通道的别的显示覆盖」的项不构成缺陷（画面已换，看不到前序的图）。
#
# 适用范围**按结构枚举**，不按「哪里测出残留」反推（防下一批内容静默复发）：
#   scope = {整脚本回填的脚本} ∪ {首个改动槽位为 0 的宿主}
# 两者合起来恰好是「还原内容的**前缀**落在脚本最前面」的位置——那里的第一行画面
# 完全由前序决定，宿主自身没有任何前缀指令可以兜住接缝。
JUMP = 0x07


def script_jumps(instrs):
    """该脚本的跨脚本跳转目标名（大写原样；不做 `.ws2`／`_E` 归一，由调用方决定口径）。"""
    out = []
    for x in instrs:
        op, ops = _pair(x)
        if op != JUMP:
            continue
        s = _strs(ops)
        if s:
            out.append(s[0].upper())
    return out


def script_profile(instrs, canon=None):
    """单脚本画像 → {'end': 末尾在屏, 'jumps': 跳转目标, 'took': 前缀区接管集}。

    * `end`：整个脚本跑完时的在屏图像通道（`ev`／`st*`／`bg*`，值已归一）；
    * `jumps`：`0x07` 目标名（大写）；
    * `took`：**前缀区**（首条 `0x14` 之前）被接管（显示或清屏命中）的通道标记。
      清屏按族级/通配展开成 `'#bg'`／`'#st'`／`'#ALL'`，供 `seam_hit()` 判。

    `canon`：跳转目标名的归一函数（**必须给**）。两版命名空间不同（Steam `X_E` /
    原版 `X`），不归一会把同一条边算成两条无关的边——`seam_entry` 会直接把目标判成
    「无入边」，于是残留判据全空、闸假绿。归一**只用于对边**，不用于取文件。
    """
    state, jumps, took = {}, [], set()
    first_row = False
    for x in instrs:
        op, ops = _pair(x)
        s = _strs(ops)
        if op == JUMP:
            if s:
                t = s[0].upper()
                jumps.append(canon(t) if canon else t)
            continue
        if op in DISPLAY:
            if len(s) >= 2 and _is_img_chan(s[0]):
                state[s[0]] = norm_sprite(s[1])
                if not first_row:
                    took.add(s[0])
        elif op == CLEAR:
            if not s:
                continue
            c = s[0]
            if not first_row:
                if c == WILDCARD:
                    took.add('#ALL')
                elif c in FAMILY:
                    took.add('#' + c)
                else:
                    took.add(c)
            pop_clear(state, c)
        elif op == ROW:
            first_row = True
    return {'end': {k: v for k, v in state.items() if _is_img_chan(k)},
            'jumps': jumps, 'took': took}


def seam_hit(took, chan):
    """该通道是否已被目标前缀区接管（精确名／族级／通配三者任一命中）。"""
    return (chan in took or '#ALL' in took
            or ('#' + chan[:2] in took and chan[:2] in FAMILY))


def seam_entry(profiles, targets):
    """逐目标脚本 → {通道: {各入边路径的末尾取值}}（只沿 `0x07` 边）。"""
    out = {t: {} for t in targets}
    for pre, p in profiles.items():
        for t in p['jumps']:
            if t not in out or t == pre:
                continue
            for c, v in p['end'].items():
                out[t].setdefault(c, set()).add(v)
    return out


def seam_resid(profiles, targets):
    """逐目标脚本 → {通道: {值}}，只留**目标前缀区未接管**的（判据 ②）。"""
    out = {}
    for t, chans in seam_entry(profiles, targets).items():
        took = profiles[t]['took'] if t in profiles else set()
        left = {c: vs for c, vs in chans.items() if not seam_hit(took, c)}
        if left:
            out[t] = left
    return out


def seam_carried(prod_instrs, profiles, targets):
    """逐目标脚本 → {(通道, 值)}：前序残留中**原样活到目标首行**的那些（判据 ③）。

    对**每一条**入边 `pre -> tgt` 单独算：以 `pre` 的末尾在屏状态为**初始状态**跑
    `tgt` 的前缀区，再看哪些通道「既未被本区改写、也未被清掉、且值仍等于 pre 的末尾值」。
    这些通道就是前序留下、且会一路被玩家看到的图。

    ⚠️ **必须按边分别算，不能按目标聚合**：同一目标可有多个前序（剧情前序、回想列表
    页 `REPLAY_EXE` 等），各前序末尾状态不同，聚合会把「某条边带进来的图」与「另一条
    边带进来的图」混成一个不存在的状态（姊妹作把这条写进 §4.1 的判定前提②）。
    """
    out = {}
    for t in targets:
        if t not in prod_instrs:
            continue
        got = {}
        for pre, p in profiles.items():
            if t not in p['jumps'] or pre == t or not p['end']:
                continue
            first = _first_row_state(prod_instrs[t], p['end'])
            took = profiles[t]['took'] if t in profiles else set()
            for c, v in p['end'].items():
                if seam_hit(took, c):
                    continue                      # 目标前缀区已接管该通道
                if first.get(c) == v:             # 前序的图原样留到首行
                    got[c] = v
        if got:
            out[t] = got
    return out


def _first_row_state(instrs, entry):
    """以 `entry` 为**初始状态**跑前缀区，返回首条 `0x14` 时刻的在屏图像通道（值归一）。

    `entry` 是前序脚本末尾的在屏状态（**不是空屏**）——接缝的整个问题就在这里：
    前序的画会被带进本脚本。以空屏起算等于回到了「单脚本视角」，看不见接缝。
    """
    state = dict(entry or {})
    for x in instrs:
        op, ops = _pair(x)
        s = _strs(ops)
        if op in DISPLAY:
            if len(s) >= 2 and _is_img_chan(s[0]):
                state[s[0]] = norm_sprite(s[1])
        elif op == CLEAR:
            if s:
                pop_clear(state, s[0])
        elif op == ROW:
            return {k: v for k, v in state.items() if _is_img_chan(k)}
    return {k: v for k, v in state.items() if _is_img_chan(k)}


def seam_scope(plan_scripts):
    """结构枚举适用范围 → 排序后的脚本名集合。

    `plan_scripts` = `restore_plan.json` 的 `scripts` 段。
    * `kind == 'whole'`：整脚本回填（整个脚本的前缀都是还原内容）；
    * `kind == 'host'` 且**首个改动槽位为 0**：还原内容的前缀落在宿主最前面
      （`inserts` 锚 -1 归一为 0、`drops`／`perf_sync` 落在槽 0）。
    """
    out = set()
    for sc, p in plan_scripts.items():
        if p.get('kind') == 'whole':
            out.add(sc.upper())
            continue
        if p.get('kind') != 'host':
            continue
        cand = []
        for a, _r0, _r1 in (p.get('inserts') or []):
            cand.append(a if a >= 0 else 0)
        cand.extend(p.get('drops') or [])
        cand.extend(int(k) for k in (p.get('perf_sync') or {}))
        if cand and min(cand) == 0:
            out.add(sc.upper())
    return sorted(out)
