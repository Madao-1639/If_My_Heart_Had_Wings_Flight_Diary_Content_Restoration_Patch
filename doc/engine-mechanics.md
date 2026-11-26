# 引擎机制

本文档记录游戏引擎在运行时表现出的行为规律，区别于 [file-formats.md](file-formats.md) 记录的静态文件格式。可执行文件 `AdvHD.exe`/`AdvHD.dll` 存在于原版发行版目录中（见 [restoration-targets.md](restoration-targets.md)），必要时可用于运行时验证或静态逆向。

> ⚠️ **两个引擎二进制不等价**：**原版** `AdvHD.exe`（2013）未加壳、可完整静态分析，但**不含成就系统**；**Steam 版** `AdvHD.exe`（VAdvHD 1.72c `Release - Steam`）含成就系统，发行版被 DRM 加壳，**已脱壳**（`AdvHD.exe.unpacked.exe`）后可完整静态分析。
>
> **本文件只写引擎自身的行为规律**。文件格式与字节布局见 [file-formats.md](file-formats.md)；成就完整机制见 [achievement-mechanics.md](achievement-mechanics.md)；本补丁的还原范围与处置方针见 [restoration-targets.md](restoration-targets.md)／[restoration-route.md](restoration-route.md)。

## 状态图例

同 file-formats.md：✅ 已确认 / ⚠️ 部分确认 / ❓ 未知

## 资源槽位命名 ✅

- **槽位键白名单**即下节 `LAYER_ORDER.ws2` 的 19 键（`ev`；`bg01-02`；`st01-12`；`movie`；`text01-03`），脚本里实际出现的有 `st01`、`bg01` 等。
- 未知项：**是否存在按槽位的资源名长度限制**尚未验证。

**方法**：新增资源若在某槽位不被识别，优先用 A/B 测试（换成等长名字）定性问题，而不是纯静态逆向猜测。

## LAYER_ORDER 与 `layer_id` ✅ 已逐字节复核

同引擎（AdvHD）的 CROSS†CHANNEL 项目结论对本项目**同样成立**（本项目已逐字节复核确认）。字节布局与 19 键清单见 [file-formats.md](file-formats.md)，本节只记引擎行为：

- **`LAYER_ORDER.ws2` 是「引擎已知槽位键」的白名单，不是布局表**（不含位置/坐标）。
- **槽位键由引擎内部硬编码**（Lua 绑定注册表）；`LAYER_ORDER` 只登记引擎**已经认识**的键 ⇒ **不能用它新增槽位**（C+C 侧 A/B 实测：加引擎不认识的新键永远注册不上）。
- **`layer_id` 是纯位置量**（公式与层序见 [pna-resources.md](pna-resources.md)），取值**依赖对应 PNA 的图层数**；请求 `layer_id ≥ layer_count` 会使**引擎崩溃**（C+C/ASF 侧实测 0x39；本项目待验证）。

⇒ **引擎后果**：脚本给的 `layer_id` 只对**当时那份 PNA 的图层数**成立。图层数不同的 PNA 不能被同一段脚本驱动 —— 这是「同名 `.pna` 记录表不等价时不得整名覆盖」的引擎侧依据（处置见 [resource-naming.md](resource-naming.md) §3）。

## 图层清屏 `0x37` 的三种目标形态 ✅（在屏状态模型的前提）

`0x37 <目标>\0`（ClearLayer）的目标串有**三种**形态，清屏范围完全不同：

| 形态 | 取值 | 语义 | 本作语料（Steam / 原版） |
|---|---|---|---|
| 精确通道 | `ev`、`st01..st12`、`bg01..bg02`、`movie` | 只清该通道 | 3,915 / 4,120 |
| 族级 | `bg`、`st` | 一次清该族**全部**通道 | 1（`st`） / 0 |
| 通配 | `*` | 一次清**全部**通道（场景开头的复位用法） | **340 / 146** |

**为什么必须写进文档**：凡「按位置追踪在屏图」的模型（写盘器的演出同步、`tool/perfsync.py`、内容一致性闸）都要把族级与通配**展开**再落状态，否则「`37 *` 之后画面已空」在模型里根本不存在 ⇒ 模型会把已清的图继续算作在屏，对「刚补回的显示被随后的 `37 *` 抹掉」这类**黑背景**缺陷结构性沉默。实测：`37 *` 平均每个脚本 3 处、最密的 `HUS_001_E` 有 11 处。

另一条推论：`37 *` 是**复位**语义（先清后画），它与显示指令的**先后顺序有意义**。还原/改写演出时必须保住宿主原有的「复位 → 显示」次序（写入契约见 [restoration-route.md](restoration-route.md) §5.1）。

## 已读消息位图（`MessageFlag.dat`）与脚本尾表的耦合 ✅（实机指纹）

引擎在**加载剧本脚本时**读成员**末尾 8 字节明文尾表** `[u32 消息数][u32 选项条目数]`，据此给「已读消息位图」分配 `(消息数 + 选项条目数 + 7) / 8` 字节；写位 `bitmap[idx>>3] |= 1 << (idx&7)` **不做边界检查**。

存档目录的 `MessageFlag.dat` 是逐脚本记录的串接：

```
记录 = 脚本名 UTF-16LE + NUL + u32 A(=8+位图字节) + u32 B(已标记次数) + u32 Y + 位图[A-8 字节]
```

- 记录**按首次写入时的尾表定长**，引擎不会随脚本变大而重算 ⇒ 装了补丁后旧记录可能偏小（引擎按新尾表分配、按旧记录存位）。⚠️ **存档与已读表属引擎存档系统，不在本项目工作范围**：本项目只保证**脚本尾表正确**（见 [file-formats.md](file-formats.md)「尾部 8 字节」），不去读写/转换 `MessageFlag.dat`；下文只作为诊断依据。
- 尾表偏小（小于真实 `0x14` 条数）⇒ 高位下标写到相邻堆块 ⇒ 延迟到某次 `free` 才崩（事件 `0xc0000374` / `0x0000d06d@lua5.3.dll`），在此之前常表现为**随机的 Lua nil 错误或闪退**。
- **反向情形：容量富余 ⇒ 插入的新句继承「已读」**。位图按**槽位下标**置位、不按文本 id ⇒ 在脚本中段插入一格后，其后所有句顺延一位，而旧位图（容量 1160 > 新脚本 1157 槽）不重建 ⇒ 新格拿到的下标在原位图里早已是 1 ⇒ **新句不显示为未读、「跳过已读」也不会停**。这不是缺陷而是机制后果：`B`（已标记次数）与位图都是历史状态。诊断/验证时**不能以「未读高亮」判断新内容是否生效**，必须按格号直接读屏。
  需要让新句表现为未读时：只清那一位（`bitmap[下标>>3] &= ~(1 << (下标&7))`）并同步 `B -= 1`；**不要重建整条记录**（重建会让整脚本全部变未读，玩家已读进度丢失）。
- 上游通识：GalRev `docs/engines/advhd/file-formats.md`「末尾 8 字节」、`save-system.md`「MessageFlag.dat」。

## 资源缺失时的运行时行为 ❓ 待验证

尚未故意构造缺失资源的测试用例来观察引擎实际反应（卡死/报错/静默容忍）。排查「游戏卡死无响应」或「画面显示异常但无报错」类问题前应先摸清这条基线。

已知的一条对照（来自实机缺陷分诊）：`0x33` 缺资源表现为**卡死**，不是黑屏 —— 黑屏要往「显示被清屏抹掉」方向查（见上节与 [restoration-route.md](restoration-route.md) §5.1）。

## `.MOS` 马赛克变体 ⚠️ 身份已确认，触发条件待查

`.MOS` 是与部分立绘同名的**马赛克遮罩变体**（本身也是合法 PNG，分辨率/文件大小明显更小）。已对原版 `Rio.arc` 全部脚本完整扫描（非抽样）：**没有任何脚本引用过 `.MOS` 扩展名** —— 脚本引用同名图片 stem 时一律写作 `<stem>.PNG` ⇒ **`.PNG` / `.MOS` 的切换由引擎在加载资源时自行决定，不受脚本控制**。具体触发条件（游戏内审查开关？系统区域检测？）尚未查明。

Steam 版 `Chip3`/`Chip6` 中 `.MOS` 成员已被**整批移除**（数量 0）。本项目的处置是**不补入**（见 [restoration-targets.md](restoration-targets.md) §L4、[resource-naming.md](resource-naming.md) §3）。

## 成就触发点契约 ✅（工程依据）

### 定位与边界

| 项 | 归属 | 本补丁能否干预 |
|---|---|---|
| 成就定义、API 名、显示名、图标、解锁状态 | **游戏开发者 + Steam 共同管理** | ❌ 不能，也不应 |
| **成就触发点**（脚本里的成就指令） | 脚本层 | ✅ **能，且这是唯一关注对象** |

⇒ **本补丁对成就的目标只有一个：保留 Steam 版已有的成就触发机制。** 不需要理解成就机制本身，不需要新增触发指令，也不需要"补齐"任何东西。

> 完整机制（引擎 handler、成就表如何由 Steam 构建、`idx` → 成就名的全量映射）**另见 [achievement-mechanics.md](achievement-mechanics.md)**——那只是背景资料，仅在需要核对"某条指令到底触发了什么"时才查。指令的字节形态见 [file-formats.md](file-formats.md)「CG 显示、解锁组与成就钩子」。

### 保留纪律（硬约束）

1. **不留也不补**：成就指令的字节形态与 id 必须与 Steam 版**逐一对应**，不得改写、不得重排、不得重新计算；**也不新增任何成就钩子**（还原插入的原版内容里若出现 Steam 版没有的 CG 显示点，不补钩子——原版脚本本来 0 条，「补成就调用」是空操作：原版 id 在 Steam 成就表里查不到）。
2. **唯一例外是同名 CG 反查**：还原块里原版编号的解锁对必须改写成 Steam 那一对（两条 `0b` 的 id 都换），因为两版编号在引擎侧共享同一个旗标空间（见 [file-formats.md](file-formats.md)「CG 显示、解锁组与成就钩子」）。
3. **不切断四连**：插入点不得切开 `0x33 → 0x0b A → 0x0b B → 0x04`。显示头不参与成就判定，但**不摘**——画面还原走归档字节层。
4. **不需要理解机制**：只要保留指令的字节形态与 id 与 Steam 版一致，成就行为即完整复现（引擎侧只做"按 id 查运行时表 → `SetAchievement` + `StoreStats`"）。

### 校验方法

- 基线（本作实测，`backup/Rio.arc` 111 个 `.ws2`）：`0xF0` **33 处 / 15 脚本**；`0x04 "CG_ACHIEVEMENT"` **723 处 / 39 脚本**。产物按「Steam 基线 + 变体搬运体 − 原版分支剔除」核算（公式见 [acceptance-criteria.md](acceptance-criteria.md)）。
- 复扫：`tool/ws2dis.py --arc <Rio.arc>` 比对改造前后 `0xF0` 站点数与 `idx` 取值集合不变。
- 解锁组（`0b A/B`）另按 [file-formats.md](file-formats.md)「CG 显示、解锁组与成就钩子」的三条纪律处置，闸 `script/checks/cg_unlock_check.py`。

### 引擎身份与 DRM（背景，已解除）✅

- **引擎身份 = VAdvHD 1.72c，`Release - Steam` 构建**（PDB 路径 `D:\Backup\VAdvHD-OldVersion\VAdvHD-1.72c\Release - Steam\AdvHD_S.pdb`）；用 `ISteamUserStats` **v011**（`STEAMUSERSTATS_INTERFACE_VERSION011`）。
- 引擎内实现的是 **Valve Steamworks SDK 官方样例类 `CStatsAndAchievements`**（RTTI：`CCallback<CStatsAndAchievements, UserStatsReceived_t>` / `…UserAchievementStored_t>`）。Lua 事件名 `LUA_PROCESS_ACHIEVEMENT`（`Script.arc` 全部 Lua **无**成就相关代码）。
- 原版 `AdvHD.exe`（2013-01-30，1,208,320 B，无 `.bind`、`.text` 熵 6.5）**未被保护、可完整静态分析**，但其 `Steam`／`ACHIEVEMENT`／`steam_api` 字符串计数**均为 0** ⇒ 成就系统是本 Steam 构建独有的新增，原版引擎不含，**不能作为替代样本**。
- Steam 版发行二进制 `AdvHD.exe`（1,769,840 B）被 **Steam DRM（SteamStub 系）** 加壳：`.text` 熵 ≈7.999、`.bind` 熵 ≈7.96、入口点落于 `.bind`（RVA 0x190310），IDA 自动分析仅覆盖 430 个函数。
- **现已脱壳**（`AdvHD.exe.unpacked.exe`，1,626,112 B，imagebase `0x400000`，IDA 自动分析 3,637 函数、Hex-Rays 可用）⇒ 成就的引擎侧实现已**完整静态闭合**，见 [achievement-mechanics.md](achievement-mechanics.md)。脱壳 exe 的 IDB 位于游戏目录（`AdvHD.exe.unpacked.exe.i64`）。

## 磁盘裸 `RIO/` 目录：引擎读取语义 ✅ 已确认

原版发行目录下有一个磁盘裸目录 `RIO/`（11 个 `.ws2`）。本节只记**引擎结论**；该目录的构成、来源与"对位基线该用哪个版本"属素材事实，见 [restoration-targets.md](restoration-targets.md) §素材来源。

**结论 ✅ 引擎会读取裸 `RIO/` 并覆盖归档内的同名成员。** 依据三条：

1. **官方预约特典「スウィートラブパッチ」只以裸 `RIO/` 形式发行**（`start.ws2` + 4 个 `SL_*.ws2`）；`Rio.arc` 内既无 `SL_*` 也未置 flag 1000。若引擎不读裸目录，该官方特典将完全无效 ⇒ **必然读取**。
2. 裸 `RIO/start.ws2` 与归档内同名的实质差异正是 `SetFlag 1000`（裸 **1** / 归档 **0**），而 flag 1000 是标题菜单 `PatchFlag = GetFlag(1000)` 的来源。
3. **目录前缀资源根先例**：Steam 版官方中文以 `zh-CN/Rio.arc` 的目录前缀形式覆盖归档（`backup/zh-CN/`）。

**已推翻的旧结论**：早期对 `AdvHD.exe`/`AdvHD.dll` 做 ASCII + UTF-16LE 宽字符串扫描，未发现"扫描 `RIO/` 目录""加载裸文件覆盖归档"一类字符串，曾据此倾向"引擎不读裸目录"。该扫描只覆盖**字符串常量**，不覆盖运行时拼接的路径 ⇒ **结论不成立**。判据：字符串常量扫描不足以定论引擎行为。

**残留风险（未实机 A/B）**：覆盖**粒度**（整档覆盖 vs 单体 `.ws2` 覆盖，同名成员时裸文件是否优先）。本项目的交付不依赖它——`SL_*` 在归档内不存在（纯新增），其余走归档重建。

## 归档路由函数（`ArcFileName.lua`）✅

两个 Lua 全局函数，由引擎／脚本在取资源时调用，**返回值 = 该资源所在归档名**：`getGraphicsArcFileName`（立绘／CG／UI 图）与 `getSoundArcFileName`（语音／BGM／SE）。原版在 `LegacyGame.lua` `main.41`／`main.42`；Steam 搬到 Steam 独有的 `ArcFileName.lua`（`LegacyGame.inc` 末行 `include "ArcFileName"`）。

**两个参数用途不同，必须区分**：

| 参数 | 含义 | 用途 |
|---|---|---|
| **第 1 个**（`R0`） | 引擎构造的**资源标识**，含类别子串（`char`／`bgv`／`bgm`…） | sound 的全部 `find` 判定 |
| **第 2 个**（`R1`） | **文件名**（如 `AGE_1309.ogg`） | sound 的 3 条特例 `sub(R1,1,8)`；graphics 的全部判定 |

```
getSoundArcFileName(R0, R1)                    # R0 = 类别标识；R1 = 文件名
  sub(R1,1,8).lower() ∈ {age_1309, kot_0387, kot_3837}  → Voice+.arc   # 特例，先行
  if GetFlag(126) == 1:                                  # 后日谈分支（本项目未启用）
      find(R0,"char") → PVoice.arc ; find(R0,"bgv") → PVoice.arc ; find(R0,"bgm") → PBgm.arc
  find(R0,"char")        → Voice.arc                     # 常规分支
  find(R0,"bgv")         → Voice.arc
  find(R0,"bgm")         → Bgm.arc
  find(R0,"systemvoice") → SysVoice.arc
  默认                    → Se.arc

getGraphicsArcFileName(slot, R1)               # 判定全用 R1（文件名）
  sub(R1,1,9).lower() ∈ {sys_arrow, sys_configp7, sys_dialog, sys_log} → Chip+.arc
  sub(R1,1,4).lower() == "sys_"    → SysGraphic.arc
  if GetFlag(126) == 1:                                  # 后日谈分支（本项目未启用）
      sub(R1,1,3).lower() ∈ {age, ama, hut, kot} → PChip.arc
  sub(R1,1,5) == "efmsk" → Graphic.arc                   # 常规分支
  …
```

**引擎侧结论**：

- **文件名本身不含 `char`/`bgv`/`bgm`**（`Voice.arc` 的成员名是 `AGE_1000.ogg` 这类）⇒ sound 的判定**不以文件名为输入**，命中的是引擎传入的类别标识。
- `+` 后缀归档（`Voice+` / `Chip+`）只是**普通的第二份归档**，引擎不认识 `+` 的语义 —— 路由完全由 Lua 决定；本项目**不需要还原它们**（Steam 基线已内含其修正内容，理由见 [restoration-targets.md](restoration-targets.md) §素材来源）。
- `flag 126` 是后日谈资源的归档路由开关，两版结构相同；本项目**不做后日谈**（见 [restoration-targets.md](restoration-targets.md) §不做）。

## 变量存储与 `0x01` 的比较路径 ✅ 已定案

| 指令 | 存储 | 语义 |
|---|---|---|
| `0b <id:u16> <val:u8>` | **布尔位图** | `val` 只有 0/1 有意义；写非 0/1 不报错，但**比较会失去区分度** |
| `09 <mode:u8> <id:u16> <val:f32>` | **浮点数组** | `mode 0` 赋值 / `1` 累加；与布尔位图是**两套空间** |
| `01 <mode:u8> <id:u16> <val:f32> <a> <b>` | 读 | `mode & 0x80`（bit7）→ 读浮点数组，否则读布尔位图；`mode & 0x3F` = `>= <= == != > <` |

- **分支极性**：条件**成立 ⇒ 顺序执行**，不成立 ⇒ 跳到 `a`/`b`（`a != 0` 时优先）。本作用它做回想出口三连（`01 mode=2 flag127==1 → 跳过 EVRET`）与变体路由（`01 mode=2 var==0 → Steam 体`）。
- ⚠️ **布尔折叠**：把「两版演绎」编码成 `0b var 1|2` 再判 `var != 2`，两个选项都会走同一支（写 2 与写 1 等效为 true）。**规范：布尔旗标只用 0/1，条件用 `== 0`**（缺省未写入＝0＝原版）。字节形态与变量纪律见 [file-formats.md](file-formats.md)「变体路由」。
- 本作语料统计（产物 119 个 `.ws2`）：`01` 带 bit7 的用法 **0** 处、`09` 仅 9 个 id ⇒ **浮点比较路径无实机先例**，不得当作"等价替代"直接替换布尔方案。

## 选项（`0x0f`）在引擎侧的链路 ✅ 已确认

指令的字节布局与编写规范见 [file-formats.md](file-formats.md)「`0x0f` 选项表」与「选项编写规范」。本节只记**引擎侧链路**（反汇编对象 = `AdvHD.exe.unpacked.exe`）。

### 命令执行器与选项态机

- 执行器 `0x475940`：`cmd = opcode + 0x0D`，在 `0x63..0x6E` 段内按字节映射表 + 19 项跳转表分派；`0x4766F3` = **「等待/不推进」**（各 case 检查到"在飞行中"状态全局非零就跳它，脚本指针不前进，下一帧重试）。
- 选项命令 case `0x475E21`（cmd `0x20`）：两个"在飞行中"槽都空才继续 → `call 0x47FA40` 建 UI（→ Lua 全局 `initSelect(count)`）→ `call 0x47ED30` 切选项态。
- `initSelect(count)` 的实参由 `(end - start) / 12` 算出 ⇒ **选项条目在载入期已被解析成 12 字节/条的内部数组**。`count` 不对 ⇒ 选项数不对。
- 引擎在进入选项态时调 `hideMessageWindow`（隐藏消息窗图层），但**不改变"提示句留框"表现**。

### 引擎每帧调用的 Lua 全局（串表 `0x58D17C..0x58D480`）

```
getDefaultFont getNameWindowKey getMessageWindowKey initFontInformation
finalizeLegacyGame initSystemScreen getPKeyInfo getSystemSet
openMessageWindow closeMessageWindow hideMessageWindow getLongPressTime
nameWindowVisible stopClickWaitAnimation startClickWaitAnimation resetMessageWindow
onMouseMove onLButtonDown onRButtonUp onLButtonUp onMouseWheel onKeyDown
onMButtonDown onMButtonUp onX1ButtonDown onX1ButtonUp onX2ButtonDown onX2ButtonUp
isMessageWindowEffect isSelectEffect isGesture onGesture onIMEnd faceRead
willChangeVariable didChangeVariable setButtonState getMessageWindowEffect
refreshCursorPos openConfirm isSystemEffect openMessageLog getMessageLogKey
initSelect disableSelectItem
```

⇒ **选项态机由引擎逐帧驱动**（`isSelectEffect` = `LegacyGame.lua/96`，引擎在 `0x47F294` 按名调用）；**鼠标/键盘事件是引擎直接调 Lua 全局**，再由 `LegacyGame.lua/62` 按 `MenuInf.SetName` 分派到 `g_MenuMsgWin:MenuLButtonUp`。

### 输入门

`GetMenuMouseEnable`（`LegacyGame.lua/15/5`）返回真的条件全部满足才行：

```
MenuInf.enabled == true 且 MenuInf.effect == false 且 MenuInf.select_effect == false
且 MenuInf.tips_effect == false 且 MenuInf.tips_wineffect == false
且 buttonEffect.effect_auto == false 且 buttonEffect.effect_skip == false
且 MenuButton ~= nil
```

## `0x16` 的副作用：Steam 侧会关闭输入门（选项不可交互的根因）✅ 已定案

### 机制

选项期实测状态为 `MenuInf.enabled == false` 且 `MenuInf.effect == true`。该值组合在整份 Lua 里只有一个写者：`closeMessageWindow`（`LegacyGame.lua/15/50`）—— 它把 `enabled` 置 false、`effect` 置 true，并在 `Txt01` 上启动 `WndDisp` 关窗特效；`effect` 由 `MenuEffect`（`/15/0`）在该特效结束时清回 false，而选项场景里这一收尾不会发生，`enabled` 更只有 `openMessageWindow`（`/15/49`）才会重新置 true ⇒ 输入门恒不通过 ⇒ 无悬停、点不动、`selCursor` 不变（第 2 项恒高亮）、消息窗被关掉。

`select_effect` 不是原因：它由 `SelectEffect`（`/15/27`）在 `isEffect('system','SelDisp')` 结束时清回 false，强制归零不改变现象。

### 代际差异

- 原版（更早一代 Lua，`g_selectInfo`）**没有** `enabled/effect` 这套状态机 ⇒ 同一条 `0x16` 不改输入状态，无害。
- Steam 版（本作 5.3、本篇 5.1 同构）把窗口状态做成显式菜单状态机：**关窗即关输入门**。
- 本篇的选项帧里没有 `0x16`，本作原版有 ⇒ **按原版还原等于把这条指令搬进 Steam 引擎**，本 bug 由此产生。

选项帧（提示句 → 选项头）的 op 序列（`[语料]`）：

| 语料 | 序列 | 含 `0x16` |
|---|---|---|
| 本作 Steam | `14 16 64 33 04 09×4 46 46 34 39 04 46 46 3e 65 0e` | 有 |
| 本篇 `HUT_005`（选项可交互） | `14 64 33 04 09×4 46 37 37 3e 65 0e …` | 无 |
| 本篇 `CO1_020`（同上） | `14 04 0e …` | 无 |
| 本作原版 `BEF_004` | `… 16 00 64 00 …` | 有（老引擎无害） |

### 规则

* **选项帧（提示句 → 选项头）内不得出现 `0x16`**；帧外的 `0x16` 保持原样。
* 写盘期由 `tool/ws2.drop_choice_frame_op16()` 剔除（幂等、全量绝对偏移重定基），闸 9g 守。
* 剔除后提示句留在框内与选项同屏（`%K` 留框语义成立）。
* **不得**用"补资源/改 Lua"绕过输入门。

## 动画组：`0x45` 读回 → `09` 改变量 → `0x47` 写回并起动画 ✅（IDA 实读）

`0x45 DragBackground` **不是「拖动」而是「查询/写回」**（原版 handler `sub_44D190`）：

```
0x45 <通道>\0 <i16 type> <f32 p0> <f32 p1> <f32 p2> <f32 p3>
```

- 四个 `f32` 是**浮点变量表下标**（逐个过 `sub_4554C0(this, 69, v)` 校验），不是坐标值；
- `type` 选择把图层对象（`sub_47CE60()`）的**哪一组字段**拷进这些变量；全 10 个 case：

| type | 读回的图层字段 | type | 读回的图层字段 |
|---|---|---|---|
| 0 | `[2,3,4]` | 5 | `[11,12,13]` |
| 1 | `[5,6,7]` | 6 | `[14,15,16,17]` |
| 2 | `[8,9,10]` | 7 | `[18,19,20,21]` |
| 3 | `[62,63,64]` | 8 | （无字段访问，特例） |
| 4 | `[65,66,67]` | 9 | `[163]` |

⇒ **动画组是「读-改-写」链**：`0x45`（按 type 把图层当前字段读进变量 1..4）→ `09`（把目标值写进变量 5/6）→ `47`（把变量写回动画槽并跑满时长）。**坐标从不以字面值出现在脚本里**，全部经变量表中转（`0x47` 的 `B` bit7 就是这个「参数走变量」开关）。

**这条链的代价**：终点只由三张映射决定——`0x45` 的 `type → 字段组`、`0x47` 的 `sel → 动画槽组`、变量表本身。任一张在两侧引擎不同，指令字节完全一致也会得不同终点，而且**不报错、不崩**（只静默把立绘停错位置）。

## `0x47 Effect1` 语义与跨引擎标志换算 ✅（IDA 实读 ＋ 参考实现 ＋ 全库对账）

**操作数布局**（本作格式表 `07` 项：`06 08 06 08 01 00 00 05 05 05 05 05 01 05`）：

```
0x47 <通道>\0 <特效名>\0 <u16 sel> <u8 A> <u8 B> <f32 p0..p4> <u16 X> <f32 秒>
```

**原版引擎 handler `sub_44E060` 实读**（字段语义不再是推测）：

| 字段 | 语义 | 非法值处置 |
|---|---|---|
| `sel`（u16） | 要（重）启的**动画槽组**：0→槽 0；1→槽 1,2；2→槽 3,4；3→槽 5,6,7；4→槽 8,9；5→槽 10–13；6→槽 14,15；7→槽 16–18；8→槽 19,20；9→槽 21 | `> 9` ⇒ 记错误并跳过整条 |
| `A`（u8） | 动画**类型**，原样交给动画节点构造函数 `sub_41F620` | `> 3` ⇒ 记错误并跳过整条 |
| `B`（u8） | **bit7 ＝「后随 5 个 f32 是浮点变量表索引」**（先查表取值再交给动画；`bit7=0` ⇒ 字面值）。其余位原版引擎不读 | — |
| `p0..p4` | 按 `sel` 分槽喂入的 4 个动画参数（`sel=0` 用 `p3`；`sel=1/2/4/6/8` 用 `p0,p1`；`sel=3/7` 用 `p0..p2`；`sel=5` 用 `p0..p3`；`sel=9` 用 `p0`）+ 1 个保留位 | — |
| `X`（u16） | `sel=9` 时的特判分支用 | — |
| 秒（f32） | 动画时长（引擎内 ×1000 转毫秒） | — |

⇒ 与 `0x48 Effect2`（`A` 是特效**模式枚举**）不同，`0x47` 的 `sel` 是**槽组选择器**、`A` 是动画类型；`0x09` 写的是同一张浮点变量表（`dword_5B95CC`），`B` 的 bit7 就是「参数走变量还是走字面」的开关。同族指令：`0x47 Effect1` / `0x48 Effect2` / `0x58 Effect3`。

**跨引擎词表差（两类，都属「引擎自身词表」）✅**：

| 指令 | 原版（v1.0）工具链 | Steam（新版）工具链 | 换算 |
|---|---|---|---|
| `0x46` 子层槽绑定标志 | `0x00` / `0x80` | `0x00` / `0xf0` | `0x80 → 0xf0` |
| `0x47` 参数来源标志 `B` | `0x00` / `0x80` | `0x00` / `0x10` / `0xc0` | `0x80 → 0x10`（**上一条 `0x45` 的 type = 6**）／`0x80 → 0xc0`（其余） |

- **依据一（语义手册化）**：社区工具 `GalRevserse/advhd_ws2_tools/Ws2/Opcodes/Effect1.php` 的 1.0→新版 update 规则即 `config[3] === 128 → lastDragType === 6 ? 16 : 192`（`DragBackground.php` 负责把每条 `0x45` 的 type 记进 `lastDragType`）；同目录 `MoveBackground.php` 的 `config[2] === 128 → 240` 与我们早前在 `0x46` 上的独立定案完全一致 ⇒ 两处互为印证。
- **依据二（全库对账）**：把原版与 Steam 同位置的 `0x47` 逐条对齐（1,404 条 `0x80`），按上式换算后与 Steam 实测值 **99.3% 一致**（余下 10 条疑为 Steam 侧内容改写）；等价判据「`sel == 0` → `0x10`，否则 `0xc0`」与「上一条 `0x45` type = 6」在全库**零分歧**。
- **语义读法**：v1.0 工具链只写 `0x80`（参数一律走变量，脚本因此**先 `09` 把需要的值写进变量**再发 `0x47`）；新版工具链把「字面/变量」区分开并**跟随上一条拖动指令的模式**——type 6（复位/缩放，字面）⇒ `0x10`，移动类（`0x09` 写坐标变量）⇒ `0xc0`。
- **移植口径**：凡是搬入的原版指令（整脚本 `AGS_001` 与全部 `replace`／插入块），必须按脚本顺序走一遍 `tool/ws2conv.norm_flags()`（`0x46` + `0x47` 一并，长度不变）；产出端（`build_patch.prep_orig` / `writer.rebuild_host`）与闸（`perf_sync_check`、`op46_flag_check`）**共用同一实现**。闸 `script/checks/op46_flag_check.py` 断言产物两类标志都落在 Steam 词表内。**不得**一律写成 `0xc0`（那会把字面模式也标成变量模式）。
- **为什么必须归一**：标志失配会让「后随 5 个 f32 是字面值还是变量表索引」判反 ⇒ 同一参数落到不同槽组，终点坐标随之不同。实机表现是**动画照跑、终点不对**（立绘停在屏内、压住后续 CG；原版引擎上同参数应把立绘送出屏）；「通道→图名」状态模型对此结构性失明，闸全绿。

## 待办

- [ ] 枚举完整的资源槽位白名单 / 是否存在按槽位的资源名长度限制
- [ ] 实机测试资源缺失时的引擎行为
- [ ] 查明 `.MOS` 变体触发条件（游戏内设置项？还是硬编码判断？）
- [ ] 实测本项目 `layer_id ≥ layer_count` 的崩溃行为与错误码（C+C 侧为 0x39）
- [ ] 实机 A/B 验证裸 `RIO/` 的**覆盖粒度**（整档 vs 单体 `.ws2`，同名成员优先级）
