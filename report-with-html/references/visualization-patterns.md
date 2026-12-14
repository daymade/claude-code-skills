# 可视化模式 · 报告页实现绑定

> **判断层已迁出。** "该画什么形状 / 该用什么图型 / 用什么统计量 / 几个颜色 / 同实体跨图是否同色 / 表格留几列 / 反模式清单"——全部由 **`data-visualization-discipline:data-visualization-discipline`** 拥有，是唯一权威源。**动手排版之前先加载它**，本文件不复述那些规则（复述必然漂移）。
>
> 本文件只剩**报告页专有的实现绑定**：哪个形式对应本 skill 的哪个组件文件、HTML 版面怎么填、多页报告的页序怎么排。

## 判断层在哪儿查

| 要决定的事 | 去哪儿 |
|---|---|
| 内容类型 → 该画成什么形状（映射表、几何组件、价值栈、多视图分解轴、缺口可视化、节点标签用真原话） | `data-visualization-discipline` 的 visual-form-selection 参考文件 |
| 定量图表：均值还是中位数、能不能聚合、堆叠还是折线、能不能双轴、几个类别色、跨图颜色身份 | 同 skill 的 chart-selection-and-statistics 参考文件 |
| 图表 house 风格（直接标值取代坐标轴、无刻度无网格、阈值线画进图） | 同 skill 的 SKILL.md |
| 表格该留几列、哪些数值该编成图形 | 同 skill 的 SKILL.md「表格纪律」 |
| 一个对象只画一次 / 观众视角消重 / 遮字自测 / 反模式清单 / 交付前自检闸 | 同 skill 的 SKILL.md |
| 凭什么这么画（Cleveland & McGill / Bertin / Tufte / Few 出处） | 同 skill 的 graphical-perception-science 参考文件 |

**完整组件词汇 + 逐张 register 见 `approved-examples.md`**（亲验语料抽出的全套：泳道/管道/时间轴/镜像/文档树/填格条/进度条/堆叠条/分段条/标签/verdict banner/计算器/折叠/真帧带/富数据卡）。那是**本 skill 的语料库**，不迁出——它是客户真材料的 register 校准源。

---

## 形式 → 本 skill 的组件实现

涉及具体对象、实物方案或关系解释时，先执行 [图片与示意图](visual-evidence.md) 的选图、
获取与就地编排流程，再选择下表的实现。真实图片识别对象，示意图解释连接，不能互相代替。

判断层选定形式之后，实现只认 `assets/components/` 货架；`assets/report-template.html` 只实现 masthead、number strip 和组件 A–E。

| 形式（判断层选出的） | 本 skill 的实现 |
|---|---|
| 价值流 / 用户旅程 / 流水线 | 组件 A：pill + badge + zones + loops |
| 同一系统的多个视图（分层 band） | 组件 B |
| 数据结构 / 域关系（域盒 + 跨域桥） | 组件 B 的 data band |
| 人物 / 角色 / 责任（头像 chip） | 组件 C |
| 价值栈（对比类） | 组件 D |
| 出路 / 路线 / 演进（飞轮 / timeline） | 组件 E |
| 关键数字（number strip） | 模板内置，mono tabular-nums |
| 架构结构关系复杂 | `scripts/render_report.sh diagram.d2`；aspect 过宽 → 顶层 `direction: down`、容器内 `right` |
| 富数据卡 / 交互计算器 / 折叠 / 真帧带 / 镜像对比 / 匹配连线 / 对向条 tornado / 决策天平 | `assets/components/` 货架 + `interaction-components.md` 的键位契约 |
| **悬而未决的决定**（给决策人的页面） | **待拍板卡**：置顶区 `#s0`、一卡一决定、证据内嵌卡内、拍掉一项移走一项、外部引用可用 `URL#锚点`；**完整结构只认 `design-principles.md` §10** |

**本 skill 认可图的共同 DNA**（判断层给形式，这条给"整页长什么样"）：**全景看板** = 一张 overview 表（维度 = 行 + 每行 `→` 锚跳）+ 每个 detail section 一个**不同问题**、不同几何；**决策视图**让匹配、权衡、未知、路径和缺口各回答自己的问题。不要换形状重复编码同一个量；同一设备的外观、连接和尺寸分别回答不同问题，按 [图片与示意图](visual-evidence.md) 编排。

## 技术方案比较：先让读者看见能继续核什么

适用于选型、采购和实施路线比较；机制解释页、数据浏览器沿用它们自己的骨架。
作者先在首屏给条件建议：什么需求优先时继续核哪个方案、关键代价是什么、什么证据还缺。
比较下一步核验路线时，不把结论写成已经可购买、可部署或性能胜出。

每个方案按相同读法呈现：用途与取舍 → 精确配置或组合 → 对象原图及必要的连接/布局图 →
价格范围与缺项 → 会阻止采用的条件。型号未锁、没有原图或报价时就地写明，不用替代型号
或想象配置补齐。抽象的接口、机箱、显卡清单服务具体方案，不让读者自己跨表拼成整套。
图片获取和图文邻接按 visual-evidence；尺寸、链路与任务行为各答自己的问题，不画多份装饰拓扑。

成本影响决定时，作者把单价、数量、币种、采集时刻和供货条件放在同一方案内，缺价保留未知。
小计从同口径明细现算，明确包含哪些部分；零件小计、完整商品标价和到手成交价分别表达，
缓存时效与账号/运税条件不能被“刚抓取”隐藏。不能闭合价格时仍可交付核验路线，不制造完成价。

具体方案之后，再解释跨方案的承重机制、共同尺度的约束比较，以及下一步验证顺序。
更小、更多通道或更大内存只能支持各自的规格判断，不能自动变成更快、整套占地更小或可装。
未知在它会改变选择的位置展示；来源全文放到现有原地引用组件，不让维护过程占据方案正文。

这一读法是有条件的组织方法，不规定图片配额、方案数量、颜色或固定版式。
现有独立读者审阅负责检验：读者能否说出要继续核哪个方案、为什么，以及哪些条件还不允许采用。

**报告页专有的反模式**（通用反模式清单在判断层，此处只列本 skill 独有的）：
- **AI slop**（签名清单 SSOT 见 `design-principles.md` §AI slop 签名，此处不复述）→ 回 `approved-examples.md` 挑最近 register 的样例重校准。
- **屏上出现内部黑话 / 裸算法分 / 未解释缩写** → 去黑话，见 `design-principles.md` §9 受众落地。
- **自造几何没配「编码 = 含义」解码句** → 解码句给读法、mark 标值给数、读出句给事实性 takeaway，三者配套才让图**自包含**（见 `design-principles.md` §2/§11）。

**几何组件的 HTML 实现约定**：全部只用 flex + border + inline `width%`/`height%` + 一个 `::before`/连接符，**无需图表库**——保证单文件产物自包含。

**统计图表的实现**：用当前项目已声明的图表栈或已安装的成熟可视化能力；两者都没有时先调研并选维护中的库，**禁止手搓图表引擎**。mark 规格按判断层的 house 风格校准——**库的默认坐标系和皮不是交付标准**。

---

## Rule-Trace and Inline-Source Review Workbench

Use this pattern when auditing a Skill, agent workflow, or rule system—showing
how documented rules actually behave in real runs instead of summarizing static
specifications.

**Failure mode to avoid.** Rendering a workflow or rule audit as an abstract
architecture box diagram with bare, unclickable filenames ("a file here, a file
there"). Readers cannot verify which rules actually fired, why a defect slipped
through, or what the cited source files actually say.

Structure the workbench into three linked reader layers:

1. **Concrete Case Causal Replay (Default View).** Switch across 1–N real
   executions and trace each step through four explicit columns:
   `Rule / Input Read → Judgment & Trade-off → Concrete Output Artifact → Effective vs. Missed (+ Root Cause & Evidence)`.
   Pair the trace with a clean orthogonal wired flow diagram built from an HTML
   grid plus DOM-measured orthogonal wires rather than cramped, text-heavy SVG
   boxes.
2. **Rule Activation Ledger (Paper vs. Enforced).** Classify every audited rule
   into an explicit enforcement state—`Mechanically Enforced (code gate)`,
   `Prompt- or Doc-Only (partial)`, `Missed or Bypassed (with root cause)`, or
   `Previously Missing`—with filterable status pills and per-case hit/miss
   evidence. Never depict prose-only rules as mechanically active.
3. **Inline Source Explorer & Global Slide-Over Drawer.** Embed real source
   excerpts, rule clauses, core gate snippets (retaining original line numbers),
   and verification receipts inside a searchable split-pane file explorer
   showing `one-line responsibility / upstream inputs / downstream outputs`.
   Following the in-place citation contract (`design-principles.md` §13;
   `interaction-components.md`), wire every cited rule ID or filename anywhere
   on the page to open a global slide-over drawer scrolled to and highlighting
   the exact matched clause (`Escape` and a visible close button close the
   drawer and restore focus to the trigger).

**Data normalization and safety contracts:**

- **Normalize citations by foreign key.** Store canonical rule definitions, source windows, and verification receipts once in top-level dictionaries and reference them by stable `rule_id` inside per-step trace records rather than copying rule prose into every trace node; this prevents multi-fold payload bloat and eliminates drift between inline trace cards and the slide-over drawer.
- **Escape every interpolated value and downgrade mismatched provenance.** HTML-escape external receipt/telemetry fields (exit codes, timings, IDs, excerpts) as well as prose before `innerHTML` rendering so malformed receipts cannot inject DOM markup. When an attached verification receipt's digest or version does not match the rendered artifact, downgrade its status badge to an explicit cross-version warning rather than painting it green.

**Verification additions (headless browser + static checks):**

- Assert zero dead cross-references between trace cards / ledger rows and
  embedded source files or clause anchors.
- Exercise drawer open, scroll-to-clause highlight, `Escape` close (with focus
  restoration), cross-file full-text search, and—when the workbench supports
  human triage or feedback export—real click-through state transitions (select,
  withdraw tombstone, re-select) plus actual Export button Blob payload
  verification in a headless browser before delivery.
- When a blind-review stage precedes white-box inspection, assert zero leakage
  of rule IDs, probe receipts, or version labels into the visible Stage 1 DOM.
- Confirm zero personal identifiers or local filesystem paths leak into the
  rendered DOM or embedded source excerpts.

---

## 表格的 HTML 实现规格

> 表格**该留几列、哪些数值该编成图形、和图重复怎么办**——判断层的事，见 `data-visualization-discipline` 的表格纪律。这里只管 HTML 落地怎么写。

让表"数据前置、骨架后退"的类型学微规格：

- **表头降调**：小一号灰字（11–11.5px、ink-3、`letter-spacing .05em`）+ 底 1.5px 重线——表头是骨架不是内容，退后。
- **行首锚列**：加粗 + `white-space:nowrap` + `width:1%`（serif 可选）——每行的"主语"窄化钉死在行首，其余列给数据。
- **数值列右对齐**（`text-align:right`）+ tabular-nums——位数对齐才能竖扫比大小。
- **hero 数"值大单位小"**：大号 mono 数字 + 缩小的灰单位（24–34px 值 vs 12–15px 单位，`1,563 <small>条</small>`）——number strip 与统计卡通用。
- **React 工程里用项目真表格组件**（Antd / TanStack），别手搓坏表；纯 HTML 报告页则手写紧凑表 + tabular-nums 对齐。

---

## 版面填充纪律：铺满画布、消灭空洞

（2026-07 半年报密度反复踩）

原话："**信息密度很差，大量排版错误和空白。**" 报告页留大片空白 = 密度失败。执行以下动作：

- **N 个视觉用网格均分铺满**：一页放 4 个视觉 → `2×2` 网格等高等宽填满，不是两列摞成"上半页挤、下半页空"。`flex + justify-content:space-between` 会把内容顶到上下两端、**中间留一个空洞**（比底部空白更丑）——用 grid 均分，别拿 space-between 硬撑高度。
- **脚注 / 口径走正常文档流，不用 `position:absolute`**：绝对定位的脚注**不占位**，flex 内容流到底部就和它**重叠糊成一团**（战例：一句绿色注解压在灰色脚注上、两层字叠一起）。让脚注是最后一个流内元素、`margin-top` 拉开，内容自然堆在它上方。
- **每一页都渲染出来 Read，不只第一页**：多页产物只看第一页 = 漏掉后面页的碰撞 / 空洞 / 溢出；必须逐页用**目标浏览器**截图并检查。

---

## 页序 = 叙事节奏

（2026-07 半年报 4→3 页重排沉淀）

判断层的"分解轴清单"定完**有几页**，还要定**谁在前谁在后**：

- **核心诉求不埋最后**——读者（尤其高管）要的那个洞察放开场，别铺垫一堆再压轴。战例：客户方要"营销共振"，共振却排第 4 页；提到第 1 页开场即讲透、趁热回应。
- **问题 / 机会型洞察压轴收尾**——"资源错配、账号多的省在沉睡"这类，放开场是泼冷水，放结尾变"下半年激活空间"的前瞻钩子。战例：区域倒挂从第 1 页挪到末页压轴。
- **因果是一回事、别拆两页**——"成绩(果)"和"产生成绩的机制(因)"拆两页，成绩页只剩数字显空、机制页又孤立。战例：半年报把"成绩单"和"营销共振"拆两页 → 成绩单空得慌、共振悬着 → 合并成一页"营销共振(成绩果 + 机制因)"，一页讲透还消灭了空页。**一页撑不满常是信号**：它和另一页本是一体，合并 > 硬填（根治在结构不在填充）。
