---
name: varun-reset-antigravity
description: >-
  Check Google Antigravity quota reset announcements, teasers, and live
  `agy /usage` Gemini vs 3P (Claude/GPT) buckets; gate reset attribution and
  forecast use-or-lose resets. Use for Antigravity/AGY 重置, Varun Mohan
  (@_mohansolo), 额度突然满了, or Gemini vs 3P pool scope. Not for Codex resets
  (tibo-reset-codex) or dollar calibration (ai-quota-calibrator).
---

# Varun Reset Antigravity — Google Antigravity 额度重置速查与信号监测

## 停用或恢复监控先走宿主操作

当用户要求暂停、关闭、启用或恢复 Antigravity 重置监控、提醒或定时巡检时，先识别实际承载调度的宿主（如本地监控服务、DeepAlpha 关注计划或 cron/launchd 任务），按该宿主的运维文档操作并做独立读回。不要只在本 Skill 的本地账本里留一条备注假装已经启停；本地账本不会控制任何后台进程。

## 这是什么

Google Antigravity（Google DeepMind）没有固定的每周加餐日历，但团队负责人 **Varun Mohan（`@_mohansolo`）**、官方账号 **`@antigravity`** 以及产品工程负责人 **`@kevinhou22`** 会在里程碑、模型发布/退役、缓存优化修复、节假日和周末前向全员或付费用户发放临时额度重置。2026 年 11 月中旬至 12 月初的密集窗口内，全量重置频率达到每 2–5 天一次。

### 与 ChatGPT/Codex（`tibo-reset-codex`）的四个关键区别

1. **没有备用重置券（No Banked Reset）**：Antigravity 的所有官方重置均为**即时生效**，不会存进“下次用完自动抵扣”的券里。一旦出现官方预告（如 2026-11-20 预告“缓存优化上线后会重置”，14.7 小时后落地），预告前未用完的对应池额度就是**过期作废（use-or-lose）**。
2. **双池严格隔离（Gemini vs 3P）**：Antigravity 将额度拆为两个独立配额池——**Gemini Models**（`gemini-weekly`、`gemini-5h`）与 **Claude and GPT models**（`3p-weekly`、`3p-5h`）。绝大多数常规重置**仅重置 Gemini 池**；仅极少数大型里程碑（如 2026-11-17 一周年 *"across all models"*）同时重置 3P 池。**绝不能把 `gemini_only` 公告外推为 3P 或全模型重置。**
3. **没有官方 Antigravity Status Page**：不像 OpenAI 有 `status.openai.com`；故障与异常消耗核查只能结合第一方 X 原文、本机 `agy /usage` 快照和独立社区交叉信号，不能谎称查过官方状态页。
4. **滚动窗口、停用桶与未开窗 sentinel**：`agy -p /usage --output-format json` 中，未触发过的窗口返回 `reset_time == "1970-01-01T00:00:00Z"` 或省略 `reset_time`（`UNOPENED`）；当周限耗尽时，对应 5h 桶可能返回 `disabled: true` 且 `remaining_fraction: 1`（`DISABLED`，表示周限停用而非 100% 可用 5h 额度）；`agy 1.6.x` 在刚滚窗且尚未消费时也可能返回 `remaining_fraction: 1.0` 且 `reset_time` 随墙钟滑动（`observed_at + window`），直至首次请求锁死锚点；剩余 `< 1%`（`< 0.01`）即为 `SOFT_LOCKOUT`（系统 1% 预留门槛）；`reset_time - 7d/5h` 只是**首次重置后请求的开窗时间**（`implied_window_start_utc`），不是官方后台点击重置的精确时刻。

### 信号分级与核验清单

| 类别 | 典型信号 | 判定口径 | 推荐动作 |
|---|---|---|---|
| **官方全量/单池重置已落地** | `@_mohansolo` / `@antigravity` / `@kevinhou22` 原文确认 *"Resetting Gemini quota..."* 或 *"across all models"* | 必读原文区分 `gemini_only` vs `all_models`、`all_users` vs `paid_plans` | 立刻告知用户受影响池；对未开窗/高剩余池提示及时利用，勿误报 3P 池 |
| **官方预告（高价值烧额度窗口）** | 原文出现 *"Will issue a reset after..."* / *"rolling out ... then resetting"* | 经 `fxtwitter` / 认证 X 读回原文确认非反话或旧帖 | **最高优先级行动信号**：提醒在落地前烧完目标池剩余额度（use-or-lose） |
| **静默重置（无官方公告）** | 本机成对 `agy /usage` 快照出现未到期提前跃升，且有 ≥2 条独立社区报告 | 必须经 `scripts/reset_attribution.py` 过闸；单机跃升只能报 `local_premature_jump_unattributed` | 先给“本地提前跃升、尚未证实全局”，持续补查社区或等待补发公告 |
| **自然滚窗 / 正常消耗** | `observed_at >= previous_reset_time - 10min` 后回满，或剩余量单调下降 | 不是平台额外重置 | 明确说明是正常 5h / 7d 滚动到期，不计入异常重置 |
| **第三方追踪器滞后或单方失灵** | `antigravityreset.org` 停留在旧日期（曾实测滞后 10+ 天），或单个抓源超时 | 标 `failed_unknown` / `discovery_only`，绝不把缺失写成“无重置” | 用 `resetnow.ai` + 直接 `fxtwitter` / `twitter-cli` 交叉核验 |

完整历史重置时间线、诱因分类与预测修正触发器见 [references/reset-history-and-patterns.md](references/reset-history-and-patterns.md)。

## 先判宿主：应用托管的只读研究任务

在读写任何本地状态之前，先判断当前运行宿主：

- **如果本轮由外部监控平台托管运行**（例如 DeepAlpha `agentResearch` 或类似的只读研究子任务，prompt 中明确列出本轮允许使用的私有来源或禁止写本地状态）：
  - **只访问**公开第一方/追踪器信号以及当轮 prompt 明确授权的只读命令。查当前额度用 `python3 scripts/query_antigravity_usage.py --markdown --no-ledger`。本轮禁止访问本地账本或运行 `forecast_log.py`。
  - 历史对比只用宿主明确授权并提供的上一条观测。缺少该观测时，只报当前额度与公开信号，标明历史对比不可用。
  - 所有判断直接输出到托管研究报告中，由宿主负责持久化与通知路由。
- **如果是交互式用户会话或本地独立巡检**：
  - `--diff` 和 `--record` 仅用于非托管交互或本地巡检。用 `query_antigravity_usage.py --account-id primary --diff --record` 对比和记录本机快照，用 `forecast_log.py` 维护追加式发现、公告与预测账本。
  - 状态文件始终位于 Skill 目录之外的 `${XDG_STATE_HOME:-~/.local/state}/varun-reset-antigravity/`，绝不写入 Skill 自身目录，且绝不记录任何 cookie、token 或凭据。

## 入口分流

按用户实际问题选择最短路径，不机械跑完全部步骤：

1. **“是谁在重置 Antigravity / 最近刚重置了吗 / 昨天剩 10% 今天怎么满了？”**
   - 并行执行 `python3 scripts/fetch_signals.py --limit 8 --verify-top 3` 查公开索引与原文，并用 `python3 scripts/query_antigravity_usage.py --markdown --no-ledger` 查当前额度。历史对比按宿主规则取证。
   - 把观察结果封装进证据包交给 `scripts/reset_attribution.py`，只输出过闸（`allow`）的结论。
2. **“现在有没有预告 / 下一次什么时候重置 / 我要不要赶紧把额度用完？”**
   - 跑 `scripts/fetch_signals.py --limit 8 --verify-top 3`（若本机有已认证 `twitter-cli`，加 `--twitter-cli` 覆盖 `@_mohansolo` 主时间线），检查是否存在尚未落地的预告帖（`reset_teaser_hint: true`）。
   - 同时跑 `python3 scripts/query_antigravity_usage.py --markdown --no-ledger` 看当前 Gemini 池与 3P 池的剩余额度和滚窗到期时间。
   - 若用户要求预测窗口，结合 [references/reset-history-and-patterns.md](references/reset-history-and-patterns.md) 给出带诱因与修正触发器的区间；非托管模式下用 `scripts/forecast_log.py record` 落盘待复盘。
3. **“日常监测轮（cron / 托管巡检）”**
   - 按宿主规则查信号、额度和归因。非托管本地巡检再执行下方「监测轮与预测复盘」。交代本轮覆盖的来源及盲区，例如 X 回复流。
4. **越界转交**
   - 问 ChatGPT / Codex / Tibo 重置或 banked reset → 转 `tibo-reset-codex`。
   - 问 Antigravity 100% 配额折合多少 API 美元或哪个会话烧光了额度 → 转 `ai-quota-calibrator`。
   - 问 Claude / Codex / Antigravity / Kimi 多家额度整体盘点与切流路由 → 转 `llm-quota-overview`。

## 输出合同：先给结论，再交代边界

每次对外答复必须满足以下结构（先结论后细节，不堆流水账）：

1. **一句话结论**：明确回答以下四件事——(a) 最近一次已证实的官方重置时间（同时标 **北京时间 CST** 与 **UTC**）与公告链接；(b) 受影响的**模型池**（`Gemini-only` 还是 `All Models`）与**用户范围**；(c) 本机 `agy /usage` 当前 Gemini 5h/weekly 与 3P 5h/weekly 剩余比例及是否出现提前跃升；(d) 现在是否存在待落地预告，以及是否需要趁重置前加速用完剩余额度。
2. **过闸声明纪律**：所有“全局重置 / 全模型 / 3P 受影响 / 本地提前跃升”的表述必须与 `scripts/reset_attribution.py` 的 `claim_gates` 一致；被 `block` 的声明必须降级或明说证据不足。
3. **证据与盲区透明**：列出本轮实际命中的来源与 `failed_unknown` / `uncovered` 盲区（例如：`antigravityreset.org` 滞后、无官方 Antigravity 状态页、若未用认证账号扫描 replies 则标明 `replies: uncovered`）。
4. **时区换算**：对外面向中文用户时，所有关键时刻同时给出北京时间（UTC+8）与 UTC 原时间，避免跨午夜错看日期（例如 `2026-12-05T22:05:13Z` 是北京时间 `2026-12-06 06:05:13 CST`）。

## 查证工作流

### 1. 公开索引发现 + 第一方 X 原文核验

执行 bundled 零依赖脚本（仅 stdlib）：

```bash
python3 scripts/fetch_signals.py --limit 8 --verify-top 3
```

常用参数：
- `--include-secondary`：同时拉取 `https://antigravityreset.org/quota-reset-history` 补查早期历史链接（注意该站实测曾滞后 10+ 天，仅作历史索引，**绝不把该站未收录当成没重置**）。
- `--status-id <id> --handle _mohansolo`：直接通过 `api.fxtwitter.com` 核验任意已知 X 帖子的完整原文、引用帖与精确 UTC/CST 时间。
- `--twitter-cli --handle _mohansolo`：当本机配置了已认证 `twitter-cli` 时，直接拉取主时间线最近帖子（可再分别检查 `antigravity` 和 `kevinhou22`）；未登录时脚本会显式返回 `status: "failed_unknown"`，不静默吞错。

关键纪律：
- `resetnow.ai` 与 `antigravityreset.org` 都是同族聚合发现源（`discovery_only: true`），**绝不能只凭摘要标题下结论**；必须读 `verified_posts[]` 里的第一方原文。
- `hints`（`reset_teaser_hint`、`model_scope_hint` 等）只是辅助线索，不能替代阅读原文与运行 `reset_attribution.py`。
- X 回复流（replies）默认未覆盖；若怀疑官方在评论区放预告且当前工具支持受限搜索，应显式说明是否已检索回复流。

### 2. 本机实时额度取证（零推理、零 Token 消耗）

执行：

```bash
# 只读查看（默认及托管研究任务）
python3 scripts/query_antigravity_usage.py --markdown --no-ledger

# 非托管交互或本地巡检中对比并追加快照
python3 scripts/query_antigravity_usage.py --account-id primary --diff --record
```

成对取证由脚本的身份门机械把关：`--diff`/`--record` 自动采集不透明账号指纹——主信号为 `agy_login_status_fp`（调用 `agy login --status` 提取并规范化登录主体后的 SHA-256 截断 8 位哈希，跨 OAuth 令牌刷新稳定，绝不落盘或输出原始邮箱），回退信号为 `keychain_cred_fp`（优先读钥匙串 `gemini`/`antigravity-unified`，兼容回退旧版 `gemini`/`antigravity`，仅落哈希）及 `credential-user-scope` 辅助指纹。双侧均有 `ok` 的 `agy_login_status_fp` 时以它为权威判定 `verified`/`mismatch`（不被钥匙串 OAuth 令牌轮换覆盖），否则回退比较双侧 `keychain_cred_fp`。指纹不一致＝换号，成对立即作 `account_mismatch` 破对，跃升形状不得进归因闸；任一侧缺可用账号指纹（含旧台账行）降级 `unverified`。本地标签（如 `primary`）只是展示用常量，不构成绑定证据。避免使用邮箱等可识别个人的信息。账号标签缺失时仍可查看当前额度。

**首轮巡检（无 `--record` 基线或台账为空）时，`implied_window_start_utc` 即使与官宣时刻吻合，也不得写成该账号「已到账」**：窗口由重置后首次请求开启，旧重置后长期不用、首次请求会开在任意时刻，与某次官宣接近只是弱证据。正确动作是本轮 `--record` 建基线并按输出合同报「官方层结论（过闸）+ 现值 + 本机到账未核实」，把到账判定留给下一轮 `--diff` 的成对快照——`claim_local_reset_observed` 只在成对快照实测提前跃升时 `allow`。

脚本调用本机 `agy -p /usage --output-format json`，标准化输出四个常见桶（`gemini-weekly`、`gemini-5h`、`3p-weekly`、`3p-5h`）：
- `disabled: true` → 标记 `status: "DISABLED"`（`disabled: true`），Markdown 渲染为 `周限停用 / disabled` 而非 `100.00% | 未开窗 (UNOPENED)`；涉及 `DISABLED` 的切换（如周限打穿导致 `ACTIVE -> DISABLED` 或恢复时的 `DISABLED -> ACTIVE/UNOPENED`）不触发 `premature_jump_candidate`。
- `reset_time == "1970-01-01T00:00:00Z"` 或缺失且满额 → 标记 `status: "UNOPENED"`，不伪造开窗时间。
- 未消费 100% 滑动窗（`remaining_fraction == 1.0` 且 `implied_window_start` 在 `observed_at ± 2min` 内）→ 标记 `sliding_untouched: true`；两次未消费读数间或首次消费锁窗时的 `reset_time` 随墙钟前移不误判为 `premature_jump_candidate`。
- `0 < remaining_fraction < 0.01` → 标记 `status: "SOFT_LOCKOUT"`（1% 预留门槛）。
- `implied_window_start_utc = reset_time - window` → 仅标注为“重置后首次请求开窗时刻”，不得宣称为官方执行重置的精确服务器时刻。
- 若启用 `--diff`，区分 `premature_jump_candidate`（提前跃升或未到期滚窗大幅前移）与 `natural_rollover_candidate`（已过原到期时刻的自然滚窗）。只有身份指纹一致（`account_binding=verified`）且观测时间递增的快照才能报提前跃升；指纹不一致或缺失时，跃升形状一律降级为 `account_mismatch`/`unverified_account_binding`，不得作为重置证据。详细机制见 [references/quota-mechanics-and-attribution.md](references/quota-mechanics-and-attribution.md)。

### 3. 归因过闸（机械拦截越级结论）

把本机成对快照（若有）与已验证的第一方公告/预告/独立社区报告整理为 JSON 证据包，喂给：

```bash
python3 scripts/reset_attribution.py --input /path/to/bundle.json
```

脚本按默认拒绝（default-deny）返回 `verdict` 与 7 项 `claim_gates`：
- `claim_global_reset` 由同一则已核验公告给出模型范围与全员或全付费范围，或由 ≥2 条独立社区报告共同佐证同一次本地提前跃升。
- `claim_all_models_reset`：仅当第一方原文明确写出 `all_models` 时才 `allow`。
- `claim_3p_affected`：仅当 `all_models` 公告或本机 `3p` 桶实测提前跃升时才 `allow`。
- `claim_gemini_reset`：已核验覆盖 Gemini 的官方公告或本机 `gemini` 桶提前跃升时 `allow`。
- `claim_teaser_pending` 在至少一则已核验预告尚无匹配同一事件、覆盖其模型与用户范围的后续已核验完成公告时为 `allow`。
- `claim_local_reset_observed`：仅当成对快照实测提前跃升时 `allow`。
- `claim_exact_reset_timestamp`：**恒为 `block`**（强制只报公告发布时刻与滚窗开窗边界区间）。

### 4. 监测轮与预测复盘（仅非托管本地模式）

在非托管交互/本地巡检中，按 [references/forecast-feedback.md](references/forecast-feedback.md) 使用 `scripts/forecast_log.py`：
1. 开轮先读 `python3 scripts/forecast_log.py summary` 与 `handoff` 检查上次状态及到期/临期预测。
2. 新发现的已证实公告或预告用 `announce` 记录；本轮结论与覆盖盲区用 `finding`（`invocation: "monitor"`）写交接。
3. 到期预测必须先用 `review` 复盘（`hit` / `miss_early` / `miss_late` / `unknown`），再决定是否新建下一窗口的 `record`（须写清 `model_scope`、`catalyst_expected`、`revision_trigger`）。

## 参考文档

- [references/reset-history-and-patterns.md](references/reset-history-and-patterns.md) — 已核验官方重置时间线、节奏统计、诱因分类与预测修正触发器
- [references/quota-mechanics-and-attribution.md](references/quota-mechanics-and-attribution.md) — `agy /usage` 字段语义、双池边界、use-or-lose 烧额度策略与 `reset_attribution.py` 证据包 Schema
- [references/forecast-feedback.md](references/forecast-feedback.md) — `forecast_log.py` 全部命令、Schema、凭据拦截规则与交接纪律
