# 文档索引

本目录是《在这苍穹展翅 - 飞行日志 -》（If My Heart Had Wings -Flight Diary-）内容恢复补丁的文档体系。文档名与姊妹作项目《在这苍穹展翅》的 `doc/` 一一对应，便于按同一心智模型跨项目查阅。

**基线**：Steam = 仓库内 `backup/`（`tool/paths.STEAM`，只读）；原版 = 原版发行版目录（`tool/paths.orig_dir()`，**不在本仓库内**）。

状态图例：✅ 已确认 ／ ⚠️ 部分确认 ／ ❓ 未知

---

## 阅读路径

| 目的 | 先读 |
|---|---|
| **了解要还原什么、范围如何分层、逐剧本定案** | [restoration-targets.md](restoration-targets.md) |
| 了解怎么还原、流水线与验收 | [restoration-route.md](restoration-route.md) |
| 引擎层面通识（可跨作复用） | [engine-mechanics.md](engine-mechanics.md)、[file-formats.md](file-formats.md) |
| 同名素材冲突与命名 | [resource-naming.md](resource-naming.md)、[pna-resources.md](pna-resources.md) |
| 中文文本提取与语料 | [script-text-extraction.md](script-text-extraction.md) |
| 验收 | [acceptance-criteria.md](acceptance-criteria.md) |
| 踩坑记录 | [lessons-learned.md](lessons-learned.md) |
| 逐行通读评审 | [sem-review-protocol.md](sem-review-protocol.md) |
| 成就机制（背景资料） | [achievement-mechanics.md](achievement-mechanics.md) |

---

## 文档清单

| 文档 | 写什么（不写什么） |
|---|---|
| [restoration-targets.md](restoration-targets.md) | 目标、范围分层 L0–L6、**判定标准（差分形态与采用口径）**、逐剧本还原范围、Steam 删减清单、变体共存定案、素材来源与对位基线、待决策。*不写*流水线与实现细节 |
| [restoration-route.md](restoration-route.md) | 总体形状、硬纪律、流水线 S0–S6、安装器形态、跨脚本接缝、两版引擎差异与跨版本搬运、验收闸、演出写入契约、L6 入口实现依据、技术结论。*不写*范围判定 |
| [engine-mechanics.md](engine-mechanics.md) | **引擎运行时行为**：槽位白名单、`layer_id`、`0x37` 清屏三形态、已读位图与尾表耦合、缺图行为、`.MOS`、成就触发契约、裸 `RIO/` 读取语义、`ArcFileName.lua` 路由、变量与 `0x01`、`0x0f` 引擎链路、`0x16` 副作用、动画组 `0x45`/`0x47`、跨引擎标志换算。*不写*本作改动面、素材版本差异 |
| [file-formats.md](file-formats.md) | **静态格式与字节布局**：Arc、WS2（尾表、`0x0f`、选项规范、变体路由、操作码模式、两版格式表与转换）、NameTable、CG 四连与解锁组、Lua 5.3 字节码、`.MOS`、字符编码 |
| [resource-naming.md](resource-naming.md) | 同名冲突的**分类判据与处置**（两问判据、五步比对、可见性）、9XX 命名隔离、整名覆盖连带规则、号段分配、红线。**唯一权威** |
| [pna-resources.md](pna-resources.md) | PNA 容器格式、子层号 = 记录下标、改画层可见性、同名 PNA 记录表差异与记录号映射／层内修复、立绘与 CG 命名规则 |
| [script-text-extraction.md](script-text-extraction.md) | 提取口径与行模型、民汉表性质、缺陷纠正流水线（对齐／两层改写／机械规则族／门禁）、官方与民间的用词裁决、遮字与注音口径 |
| [acceptance-criteria.md](acceptance-criteria.md) | 本作机检基线与逐项验收清单（归档、调用链、成就、路线、文本、资源、改动面、实机） |
| [sem-review-protocol.md](sem-review-protocol.md) | 全量逐行通读的评审判据、`cn` 字段硬约束、交付与机检 |
| [achievement-mechanics.md](achievement-mechanics.md) | **背景资料**：`0xF0` handler、成就表由 Steam 构建、`idx` → 成就映射。工程依据见 engine-mechanics「成就触发点契约」 |
| [lessons-learned.md](lessons-learned.md) | 只记**结论尚未被专题文档承载**的方法论红线与遗留项；已沉淀进专题文档的结论**不在此重复** |

> **不在 doc/ 的内容**：
> - **后日谈（After Story）**：本项目不做（`SL_*` 脚本、`P*` 归档资源域、sweet 按钮均不在范围，理由见 [restoration-targets.md](restoration-targets.md) §不做）。姊妹作做过 L4，机制文档在其仓库 `doc/afterstory-mechanics.md`；本作如需重开，须按 GalRev 与姊妹作**重新标定**，不得照抄偏移与 Lua 原型号。
> - 过程证据（差分报告、逐轮实测读数、一次性脚本）：`tmp/`，不提交。
> - 引擎层上游通识：`D:\My_Code\tmp\GamePatch\GalRevserse\GalRev`（`galrev` 库 + `docs/` 分卷 + `data/` 引擎级表）。本项目 `tool/` 中与引擎格式相关的部分优先复用它，只在需要本作标定值时在项目内提供参数。

---

## 文档写法约定

只写**最新结论、工作范围、目标、标准/方针/原则、分层与工程约定**；**不写过程叙述**（逐轮进展、发现经过、实测方法与分歧裁决过程）。过程证据一律放 `tmp/`（草稿区，不提交）。唯一例外是 [lessons-learned.md](lessons-learned.md)——它是「问题记录」的指定位置，且**只收录结论尚未落进专题文档的条目**。

**方针改动必须三处同步**：产出端脚本、入库表（`resource/*.json`）、消费端脚本一起改；只改一两处的缺口是静默的，唯一能拦住的是**端到端断言**。

**闸门要能验内容**：凡「产物要被玩家读到」的字段，闸门必须落在**内容面**（逐条非空、不含纯数字占位、无假名残留），条数/长度这类结构量对「内容被整体替换成占位符」结构性沉默。
