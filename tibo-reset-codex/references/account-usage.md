# 逐账号额度查询与网页登录恢复

## 先固定账号范围

把用户确认的账号清单作为查询范围。区分用户拥有的订阅账号、浏览器当前保存的
ChatGPT 登录态、本机已经登录的 Google 账号。它们的数量可以不同。Google 选择页里的
其他邮箱不自动属于本次授权范围，也不能直接计为 Pro 账号。

未覆盖的账号继续寻找合法入口，不以浏览器保存条目反改查询范围。
只有实际遇到密码、验证码、账号拒绝访问或工具不可用等具体阻塞，
才报告对应账号未核实。遵守当前宿主的登录、验证码和凭据确认规则。

用户说没有使用某个账号管理器时，停止从那个工具推断当前账号状态。其历史记录至多提供
待核对的邮箱线索；“会话过期”证明查询通道失效，不证明额度耗尽。

**入口裁定（不因「这次形态不太一样」重开）**：2026-09-08 用户已裁定这批账号**不用
CC Switch 管理**——即使 `~/.cc-switch/cc-switch.db` 存在且记有 codex providers，也只把
它当上面的邮箱线索来源，不作查询通道。本机凭据文件只覆盖它实际绑定的 CLI 账号；默认位置
和显式选择按[实时查询入口](#实时-api只读一个明确账号)核对。多账号查询按下一节选通道，
不为查询重开已明确不用某管理器的决定。

## 选择当前查询通道

1. 当前宿主已配置非空的 Minions 账号注册表时，先读其现行帮助与配置，按实际配置运行
   `usage-refresh`，逐个核对用户选定账号。该能力是可选的本地集成，不随本 Skill 分发；
   不猜注册表路径、远程主机、端点或凭据，也不为查询安装一套新管理器。
2. 对每个账号读取 `usage.fresh`、`disposition`、额度观察时间、窗口值和来源。顶层 Worker
   `stale` 不等于账号额度未知；反之，旧 `last_observation` 也不能补成当前值。按额度自身的
   新鲜度和身份决定哪些字段可报告，不用一次请求成功给整张表背书。
3. 将 Minions 注册表的 `account_ref` 原值另存为 `registry_ref`，与本 SOP 的哈希
   `account_ref` 保留身份映射。前者用于找到已配置账号，后者用于归因与本地台账；未核实
   映射时分别保留，不把相似标签当同一账号。
4. Minions 未配置、调用失败或未返回所需字段时，继续用已有且已授权的只读账号源补查。
   例如缺 banked 字段，只补该字段，不把缺失当零。当前 CLI 可用下节 API；其他账号可走
   官网已有 Google 登录态及隔离 profile。其他宿主直接选这些合法路径，保留各自身份与时间。

执行者完成实际查询后按逐账号结果汇报；字段仍缺失时写明准确缺口和已尝试通道。注册表
维护、远程访问与认证由原 owner 管理，本节不授权改生产配置或凭据。

## 多账号失败时先排除出口

**触发**：多个账号同时 unknown / 查询超时 / provider_error，或任何一条查询通道返回「全部失败」。

**第一步先确定实际 consumer 与其出口**：从当前部署的 `accounts.usage_command` 判断查询在本机还是
远端执行；若为 SSH argv，以下探针必须在同一远端节点运行，并沿用该 provider 已配置的 `proxy_env`。
只在进程内应用这些配置，不打印认证内容，也不拿本机或其他节点的代理替代。随后对真实 Usage 端点
`/backend-api/wham/usage` 做最小可证伪探测；只有 consumer 就在本机且使用当前 shell 出口时，才可把
`https://chatgpt.com` 首页当作本机 HTTP 边界探针：

```bash
# 在 actual consumer 节点、沿用其实际 provider 的进程级代理配置后执行：
curl -sS -m 8 -o /dev/null -w 'http=%{http_code} elapsed=%{time_total}s\n' \
  https://chatgpt.com/backend-api/wham/usage
# 紧接上一条执行，保留 curl 的传输退出码：
printf 'curl_exit=%s\n' "$?"
```

- **`000` / 未取得 HTTP 响应**：结合退出码与 stderr 区分 DNS、连接、TLS、超时等失败，
  转 `tunnel-doctor` 排查实际 consumer 的最小链路；不能仅凭这一读数断言出口中断或账号异常。
- **已取得 HTTP 响应（含 200、401、403、429、5xx）**：只证明到达了某个 HTTP 边界，
  不证明正确的 Usage 端点、登录身份、额度或完整出口健康。非 2xx 不自动归为网络或认证单一根因；
  检查响应来源与必要的错误正文，区分站点、代理、WAF/挑战或服务端拒绝，再选对应排查路径。
  首页 401/403 不能当作 Usage 请求已成功或 token 已失效的证据。
- **继续原查询**：用已核实账号的正确请求或官网 Usage 页验证实际读数；只有该请求返回预期字段，
  才能报告对应账号额度。链路问题保留来源与未核字段，不用反复切号、重登或复制认证来试网络。
  临时出口成功只证明该次路径；正式验收仍须通过正常 consumer 入口。

该探针用于选择下一步，不是完整健康检查。`000` 的边界见
[curl 响应码说明](https://curl.se/libcurl/c/CURLINFO_RESPONSE_CODE.html)：未收到服务端响应码时为零。
首次探针后只做能区分当前候选的检查；原因已定位就回原账号查询，不无限扩查。

## 实时 API：只读一个明确账号

### 区分身份来源与观察时刻

排查切号或连接器授权时，分别记录会话创建账号、事件执行账号、当前 CLI 账号、当前网页
账号及连接器的外部账号，并给每项附来源与观察时刻。会话创建元数据只证明创建身份；
当前 `auth.json` 只证明当前 CLI 身份；网页登录页只证明当时该网页会话；旧账号管理器记录
只提供历史线索。任何一项都不能替另一项补空值。

要把历史动作归给某个 ChatGPT 账号，必须有该事件时点的执行身份或可对应的认证证据。
只知道机器借用过某账号、某账号谁在用、或今天的连接列表，不能完成这项归因。保留原始
邮箱、账号 ID、事件 ID 与时间，不把不同身份折叠成一个“当前账号”。用户最新明确的使用
范围作为当前事实；历史原句未找到时单独标明，不因漏检推翻当前说明。

监测轮的锚点判据随当前登录账号转移：用户或宿主切号后，旧账号的锚点不再作落地判据，
落地确认主判据回退到官方完成帖 + 当前登录账号的新基线（切号后先读一次建立基线再比较）。
2026-12-03 实测：切号后 31 分钟内两账号先后翻新，旧锚点判据若不转移会把「已落地」误读成「未落地」。

GitHub 写入主体检查由 `github-ops` 执行；本 SOP 不以 `gh` 身份替连接器身份背书。

在技能源码目录执行；依赖与参数以脚本帮助为准：

```bash
uv run python scripts/query_usage.py --help
uv run python scripts/query_usage.py
uv run python scripts/query_usage.py --auth-file /path/to/authorized/auth.json --expected-email account@example.com
# 一次查询同时保存去邮箱原读数并追加 finding；目录用绝对路径，输出父目录已存在、output-dir 尚不存在
uv run python scripts/query_usage.py --auth-file /path/to/authorized/auth.json \
  --output-dir /path/to/private/new-usage-read --finding-state-dir /path/to/private/tibo-state
```

带 `--output-dir` 时，脚本以 0700 新建目录、以 0600 独占创建 `usage.json`，保存白名单内的
规范化读数、原查询时刻和 `account_ref`；隐私边界沿[findings 隐私契约](forecast-feedback.md#findings原始读数层)。终端只返回路径、
账号句柄和可选 finding 回执。已存在的输出路径在请求前拒绝，不覆盖旧文件。finding 失败时退出 1，
已保存的 `usage_file` 仍可读回，不能把落盘成功当作记账成功；先核查 journal 再用既有 `finding`
入口补记该文件，不重复查数冒充同一次查询。`partial` 读数仍会保存并退出 2，未知字段不补值。
不带新参数时保留原 stdout 接口。此路径只发原有 GET，不 refresh、登录、切号或兑换。
追加成功后按回执 `finding.journal` 定位[同一数据目录的回看流程](forecast-feedback.md#每次调用先回看)；
快照回执异常时进入[显式恢复流程](forecast-feedback.md#快照诊断与显式恢复)。

显式参数示例需替换为用户明确授权的文件和邮箱；有符合帮助要求的 Python 时可省略 `uv run`。
Windows 未实测。请求、认证文件默认位置、参数和退出行为的可执行 SSOT 是
[query_usage.py](../scripts/query_usage.py)。不从对话历史寻找凭据，也不从别的账号借 token。
脚本使用的端点是客户端内部接口，不是稳定的公共 API 契约；接口失效时转官网 Usage 页，不猜新端点。

| 字段 | 读法 |
|---|---|
| `rate_limit.primary_window` / `secondary_window` | 两个槽位不是固定的周/5h 标签；脚本按窗口时长解释 |
| `used_percent` | 已用比例，不是剩余比例；使用脚本的 `remaining_percent` 输出 |
| `reset_at` | 原始时间交由脚本转换，展示时再转用户时区；缺失保留未知 |
| `rate_limit_reset_credits.available_count` | 保存的备用重置数量 |
| `rate_limit_reset_credits.applicable_available_count` | 此刻可适用的数量；不替代保存总数 |
| `credits.balance` / `has_credits` | 购买的额外 credits；不能据此判断备用重置 |

带 `--output-dir` 时的白名单落盘文件 `usage.json` 字段形状（2026-12-03 实测；与上表 stdout
原始字段不同名，照抄上表键名解析落盘文件会扑空）：

```json
{"status":"ok","checked_at_utc":"...","source":"https://chatgpt.com/backend-api/wham/usage","account_ref":"<8位哈希>",
 "windows":[{"window_seconds":604800,"used_percent":34,"remaining_percent":66,"reset_at_utc":"2026-12-09T04:36:14+00:00"}],
 "banked_resets_available":1,"banked_resets_applicable_now":0,
 "notes":[],"plan_type":null,"purchased_credits_balance":"0"}
```

共 10 个顶层键（含上例的 `source` 与 `notes`，容易漏抄）。窗口在 `windows[]`，banked 计数在
顶层 `banked_resets_available` / `banked_resets_applicable_now`；
上表的 `rate_limit.*` 键在落盘文件里不存在。

**分母变化：百分比变多不等于 reset。**

剩余比例按 `(限额 − 已用绝对量) / 限额` 理解；具体结果从本轮原始读数现算。
在同一账号、同一窗口、已用绝对量不变的前提下，限额增加本身就会使剩余比例上升。
这种变化仅与增容相容，不能证明该账号已实际采用新限额，更不能证明 reset；仍需核对实际
限额、身份、观测时刻和窗口连续性。只有百分比、身份不明或观察时刻不明时，原因保持 unknown，
继续按下文机械归因判据核验，不将产品增容公告当作该账号的采用回执。

实测同一响应可以同时出现 `available_count: 2`、`applicable_available_count: 0`、
`credits.balance: "0"`。不要把“现在不能适用”或“购买余额为零”
改写成“没有备用重置”。API 计数未提供类型和逐笔到期明细时，不把它擅自命名为 Full reset；
到官网逐条读 `Full reset` 与到期时间。

**`applicable_available_count` 以目标账号的当前读数为准。**
2026-10-11 同一账号与周期的现场观测是余量 98% 时可用 0，耗尽后可用 2（等于库存），global 回满后恢复为 0。
2026-12-03 第二次观测同一形状：92% used 时 applicable=0，100% used（0% 剩余）时 applicable=1——
阈值在剩余极低处。可兑状态是瞬时态，跨切号/落地会翻转，兑换决策要当场核。
这是当时的账号状态。执行兑换前另核对同一账号的官网操作入口和资格，API 字段和官网按钮任一未核清时保留其各自状态。

**`credits.balance` 在窗口见底前后持续下降，与「耗尽后 credits 接管用量」一致**（2026-10-11 实测：
同一周期读数 47424→46676→46615，扣减跨越 98%→100% 耗尽边界与落地时刻，
精确归段未核实；未观察到回满后的第二次扣减）。用户问「额度用完还能不能干活」，先查这个
字段——它就是兜底，撞墙报错里的 "purchase more credits" 指的也是它。

**banked 计数是净值，且只在同一账号内可比。** 库存会被兑现减掉、被新发放加上，所以「读数没变」
不证明「没有新发放」——先问该账号上次读数之后是否兑现过（2026-09-30 反例：某账号读数仍是 1，
实为旧的一张已用掉、新的一张已到）。本机 CLI 登录账号可能在两次查询之间被切换，`query_usage`
读的是当时登录的那个。比较前后读数时，用 `account_ref` 核验每个端点当时的账号；身份连续性与 A→B→A 边界按下文「窗口变化与重置归因」判断。`query_usage`
输出里直接带；网页读数或用户转述的读数没有，就在本地用已知邮箱算——先去掉首尾空白与标点
（网页文本抓出的邮箱常带句末的 `.`，会算出另一个值），再小写取哈希：
`python3 -c "import hashlib,sys;print(hashlib.sha256(sys.argv[1].strip().strip('.,;:').casefold().encode()).hexdigest()[:8])" <email>`。
邮箱只出现在这条命令行里。它是无盐的 32 位短哈希，已知邮箱能反推，
只当本地假名，不当匿名化。`account_ref` 是归因与台账的账号句柄；外部注册表句柄另保留映射，
账号标签只作 `notes` 里的可读别名，
不能替代它，也不能当基线。没有 `account_ref` 的旧读数不能当基线；没有基线时只报告当前值，
banked 到账写「未核实」。判断该账号上次读数之后是否兑现过：问用户，或读官网备用重置的逐条
到期列表。

按脚本返回的 `status`、`notes`、各窗口及空字段判断可报告范围；请求成功不等于所有字段齐全。
脚本的状态判定覆盖用量窗口与备用重置读数；可选的套餐或购买余额仍可能缺失，不能把 `ok`
解释为这些字段已核实。字段未知时保留空值并按需要转官网，不补零、不把其他窗口当周额度。

脚本返回 `usage_unavailable` 时，重新发起一次同账号只读查询再判断可用性
（2026-09-24 实测：首次失败、秒级重试成功）。`reset_at` 可与 `scan_rollouts`
的最新锚点对拍，但一致只说明窗口时刻相符；快照不含账号身份，不能据此把序列尾部归给
当前 CLI 账号。该账号的现值以已核对认证身份的 API 或产品页读数为准。

维护脚本或响应解释时，在源码中的技能目录运行离线测试（分发包不含测试目录）：

```bash
uv run python -m unittest discover -s tests -v
```

这条命令不访问真实账号。需要验证认证、端点或请求行为的改动时，另做已授权账号的只读冒烟，
并比较查询前后的认证文件哈希；不要用兑换重置或切换 CLI 登录测试查询功能。

## 窗口变化与重置归因（机械判据）

当前 API 只提供**当前已核验账号的现值**；rollout 只提供**无身份的用量/锚点形状**。二者没有可把
匿名历史绑定到当前账号的连接键。`reset_at - window_seconds` 只能叫 `implied_window_start_at`；
没有独立事件证据时，不能把它写成 `reset_landed_at`。

**最小合法 bundle（2026-12-03 按源码实测定型；字段枚举与报错行为以脚本源码为准）**。
硬性要求：`transitions` 非空、verified 观测须带 `account_ref` 与带时区的 `checked_at_utc`、
`events[].kind` 在枚举内、时间戳为合法零填充 ISO、`window_seconds` 若给须为正整数；
`used_percent` / `reset_at_utc` / `banked_available` 可空：

```json
{
  "transitions": [{
    "before": {"identity": "verified", "account_ref": "<8位哈希>", "checked_at_utc": "2026-12-03T07:30:27Z",
               "used_percent": 100.0, "reset_at_utc": "2026-12-09T04:36:14Z", "banked_available": 1,
               "source": "usage-read-...", "source_ref": "finding-短id"},
    "after":  {"identity": "verified", "account_ref": "同一8位哈希", "checked_at_utc": "2026-12-03T07:58:30Z",
               "used_percent": 0.0, "reset_at_utc": "2026-12-10T07:58:11Z", "banked_available": 1,
               "source": "usage-read-...", "source_ref": "finding-短id"},
    "source_ref": "transition-短id"
  }],
  "events": [{
    "kind": "official_global_reset",
    "interval_start_utc": "2026-12-03T07:47:17Z", "interval_end_utc": "2026-12-03T07:47:17Z",
    "scope": "global",
    "source": "https://x.com/thsottiaux/status/<id>", "source_ref": "event-短id"
  }]
}
```

- `events[].kind` 只接受 `account_reset_observed` / `banked_redeem` / `official_global_reset` / `tier_upgrade`
  （另加结构性的 `account_switch`）。`timing_evidence` 要么整个省略（显式 `null` 等同省略），
  要么给正数 `max_span_seconds` + `source_ref`——只有非对象且非 null 的值（如字符串）会被拒。
  时间戳必须零填充 ISO（`2026-12-03T07:30:27Z` 合法，`2026-12-3T...` 非法）。`scope` 逐字映射官方措辞，
  见 SKILL.md 输出合同节。实测直接构造要试错数轮；构造失败先读本脚本的 bundle 解析段源码再改。

- 同一 `account_ref` 的前后读数出现用量下降且 `reset_at` 改变，只能证明**两个观测点之间窗口发生变化**。
  端点身份相同不能排除中间 A→B→A；`last_refresh` 接近、远离或缺失都不改变这个判据。
- **跨轮身份对比**：本轮 `query_usage` 的 `account_ref` 与上轮交接里的身份不同时，只报告
  「观测到账号切换；时刻与原因未核实」，`auth.json` 的 `last_refresh` 只作切换时刻上界的
  指示性记录（token 续期与切号在该字段上不可分）；不为把两轮读数接成同账号历史而切回旧号重查
  （2026-10-30 实测：上轮 660f4c7f 周剩 61% → 本轮 8ed5604f 周剩 99%，99% 是新窗口正常形状，
  不能写成重置到账）。
- 只有五类证据可放行相应的 reset 结论：用户或产品的直接 reset 事件；明确自然周期形状；banked
  直接兑现事件；档位升级触发（见下条）；与措辞范围匹配的官方 global 证据。仅仅「回到 100%」
  不是直接 reset 事件。
- **档位升级触发回满（2026-10-31 实测确认的产品行为）**：Pro 档位升级（如 200→500）会立即
  回满周额度并把窗口起点重算到升级完成时刻，形状=干净 +7d、用量 97%→0%。它同时是归因
  候选与直接事件：证据形态为同 `account_ref` 窗口变化 + `kind=tier_upgrade` 事件（用户自述
  升级操作，transcript 语句「升级触发回满/已升级到$500」可解析）；event kind 见下表。归因时
  它与按钮式重置、切号、自然周期并列候选——单账号 + 干净 +7d 形状本身仍不可分，不要因
  有了这个候选就把其他候选提前排除。
- 缺旧基线、缺身份、证据冲突或只有匿名 rollout 时，归因保持 `unknown`；当前余量、Next reset 和
  banked 库存仍按实际读数正常报告，不补零、不猜测原因。

下任何「已重置 / 换号 / 全员重置」结论前，把本轮证据写成 JSON 并运行：

```bash
python3 scripts/reset_attribution.py --input /tmp/tibo-attribution.json
```

输入不放邮箱、token 或凭据，只用 `account_ref`：

| 字段 | 合同 |
|---|---|
| `transitions[].before/after` | 各为一个观测；`identity=verified` 必须有 `account_ref` 与带时区的 `checked_at_utc`；匿名观测用 `identity=anonymous`。另有 `window_seconds`、`used_percent`、`reset_at_utc` 和可选 banked/plan 字段；没有前读数时 `before=null` |
| `transitions[].anonymous_candidates` | 可选；只记录匿名形状，不能补身份 |
| `events[]` | 可选直接事件：`account_switch`、`account_reset_observed`、`banked_redeem`、`tier_upgrade`、`official_global_reset`；附 `account_ref`（global 为 null）、`source`、`source_ref` 和 `checked_at_utc`。有明确发生区间时另给 `interval_start_utc` / `interval_end_utc`；官方范围用 `scope=all_paid` 或 `unknown` |
| `selected_account_refs` | 问「我们 N 个是否都到账」时显式提供用户选定集合，必须为非空且唯一的账号句柄列表；不能从本轮查询返回的条数反推分母 |
| `timing_evidence` | 需要「近同时」结论时提供 `max_span_seconds`（有依据的正整数分辨率）与非空 `source_ref`；没有默认分辨率。不能为让判据通过随意加宽时间范围 |
| `auth_hints.last_refresh_utc` | 可选提示；只追加 `LAST_REFRESH_NON_DETERMINATIVE`，不参与分类 |

输出的 `observations.current_state` 是可报告现值；`classification` 与 `candidate_causes` 是证据分类；
`claim_gate` 逐类放行或阻断 `current_state`、`account_window_change`、`same_account_reset`、
`multi_account_reset`（多账号排除自然周期与切号后的提前窗口变化或直接实测）、
`cross_account_observation`（声明分辨率内的跨账户近同时窗口变化）、`account_switch`、`global_reset` 与
`all_accounts`（仅官方 `all_paid`）、`selected_accounts_reset`（用户选定集合逐号证实）。
`selected_accounts` 输出该集合的 `account_refs`、`complete` 与 `per_account_reset`；逐号读回，
不把 `all_accounts` 放行当作本地选定集合已核完。
`observations.cross_account_window_changes` 可报告较弱的跨号窗口变化；没有足够时间证据时，
「近同时」保持 `unknown`。时间判据通过仅表示在声明的分辨率内兼容，不证明共同平台因果。
`block` 的断言不得交付。脚本缺键、空值、重复周窗口、
不可比窗口或坏时间戳会显式失败或保持 `unknown`，不把 malformed input 变成正面归因。

问「是否每个账号都到账」时，每个选定账号分别写当前值、变化、事件归因与缺口。`100%→100%`
只证明两次满额；`98%→97%` 且截止时间变了，只证明净余下降与截止时间变化。不同来源的动态
`reset_at` 差异也不能单独证明到账。要确认该号发生重置，仍需本节规定的事件证据；不能从其他
账号的阳性结果或官方范围声明替它补出个人到账时间。

## 浪费与新增容量

用户问浪费、收益或未利用机会时，按下表逐账号确定能核算的指标：

| 项目 | 可报告范围 |
|---|---|
| 已知旧余额 | 某个身份已绑定的账号在某时刻剩余多少；它是历史读数 |
| 事件覆盖 | 哪些账号已证实发生何种重置、发生区间与证据；未知账号单列 |
| 落地前实际未用量 | 已归因事件发生前、足够临近且身份已绑定的余额；旧读数不能直接替代 |
| 新增容量／未利用机会 | 重置相对不重置新增的可用量，以及在当时任务、时间与授权下本可使用的机会；这是需要前提的比较 |

有落地前读数时，说明其离事件区间多远、期间消耗与容量配置是否已覆盖；没有时先给有用的
已知值和缺口，实际未用量保持 `unknown`。不能用「较早旧余额 + 重置后读数」精确结算被覆盖
的余额，也不能无条件称旧余额为损失上限。只有身份与容量未变、期间无补发或其他重置、
余量只可能下降等前提均有证据时，才可给条件上限，并把前提写在数字旁。

百分比是相应账号、套餐子规格、窗口与当时配置下的比例；不同容量的 Pro 子规格不能把
百分比相加、平均后称为 token 或金钱损失。即使子规格相同，没有可核计量换算也只报告各自
比例。新增容量不等于已创造收益，没用完也不自动等于可避免的损失；要判断可避免性，补查
当时是否有值得做的任务、可用执行时间及消费授权。没有这些证据就保留机会估算的条件。

验收是读者能分清「当时看到多少」「哪些号确实重置」「落地前还剩多少」与「原本能多用
多少」。归因脚本只检查事件证据，不计算这笔损失；这些核算前提由执行者核对，当前没有
自动核算器保证它们成立。证据不足时停止精确结算，不以继续刷新当前余额代替缺失的历史。

**banked 兑现时机**：兑现回满当前登录账号的周窗口并重新起算。根据真实用量需求和卡片期限安排：

- **满格不兑**：当前周窗口剩余 100% 时，保留卡片给后续有用量需求的窗口。
- **按即时资格兑现**：额度耗尽需要继续工作时，先核实该账号此刻可兑、官网资格、该卡到期状态和用户授权。可兑状态未知或 API 与官网冲突时，先核清再操作。新卡预告作为待核线索，排期使用已到账库存。新卡到账只增加备用库存，周额度变化另查原窗口。

### 续费前使用备用重置

1. 对同一已核验账号读回周余量和自然重置时间、备用库存与此刻可适用数量、逐张到期时间，以及账单页的下次续费时间、续费套餐和已安排变更的有效时间。购买额度如有需要单列。所有时刻带时区。按账单和卡片各自的期限排期。影响安排的时间缺失时只给条件估算，待账单生效时间核实后再确认降档排期。
2. 分别写清要在期限内完成的兑换与用量目标。逐张核对当时可用条件。若要求每轮兑换前先用完周额度、各轮限额相同且期间无自然重置，用当前周余量加上最后一次兑换前各次恢复的整轮额度，现算最后一次兑换前所需用量。目标若包括用完最后一次恢复的额度，再计入这一轮。排期用真实任务、近期实测用量速度和可用执行渠道校验，条件变化后重算。
3. 兑换和账单变更按用户已授权的目标与顺序执行。用量目标与续费截止冲突时，依据用户已选优先级，优先级未定时及时报告取舍。每次兑换保留带时间的同账号产品确认，并读回新周窗口的 `reset_at_utc`。若目标包括用完最后一张恢复的额度，在用量目标截止与对应窗口结束两者较早前，读回同账号、同 `reset_at_utc` 的周窗口余量为 0%。每次兑换也按各自期限核对确认时间，缺少能证明按时完成的读回时保留未核实。每次套餐变更读回目标套餐、已安排或已生效状态及其有效时间。

## 消耗归因（机械判据）

把额度消耗归到某个进程/会话之前，至少附下列一项探针的实测读数；**「进程存活」
不是消耗证据**——挂着不动的进程不产生计量。

1. **lifetime CPU 显著增长**：同一 pid 间隔 ≥60 秒取两次 `ps -o pid=,time= -p <pid>`，
   第二次 TIME 明显大于第一次。TIME 不动 = 它在睡眠，不在烧。
2. **持有到 API 的连接**：`lsof -i -p <pid>` 输出里存在到 chatgpt.com:443 的
   ESTABLISHED 行（`lsof` 的 NAME 列只显示 host:port；用 `-nP` 时按 IP 判，对照
   chatgpt.com 的当前解析）。只在本地空转的进程没有这条连接。
3. **其 rollout 文件在窗口期内有写入**：用同仓 `scripts/scan_rollouts.py` 确认该会话的
   rollout 在归因窗口内继续追加 `rate_limits` 快照；rollout mtime 停在窗口之前 = 窗口内
   无活动。

无正向探针证据时，消耗归属保持 `unknown`。

**进程→会话归属用 `lsof -p <pid>` 打开的 rollout 文件定，不用 argv 匹配**——从选择器
resume 出来的进程 argv 不带会话 ID，argv 比对会把多个会话错并成一个。

**计量事实**：额度只被模型推理调用计量；认证端点（token 刷新）不计入用量窗口。老进程每
30~70 秒刷 `Failed to refresh token` 不消耗额度，也不构成「它还在烧」的证据；其处置
（重启老进程，不是全局重登）见 SKILL.md 多账号归因检查节的「连带影响」段。

## 相邻两次重置的归因

同一账号的自然周重置发生在 T1，只解释 T1 的回满；T2 的额度与下次重置时间又变化时，
仍要单独判 T2。比如自然周期刚过，用量只有 4%，随后降到 0%、周锚点前移：
`scan_rollouts.py` 可能列出「低用量锚点前移」候选；没有候选也不能排除重置。快照不带账号
身份，不能据此判定平台重置。
先用先前记录或用户对**该账号**的直接观测确定自然重置时刻，再把 T2 前后读数绑定同一账号；
当前一次 API 查询只给现状，补不出历史。必要时读取另一个已授权账号的产品状态交叉核对，
分别记录 `account_ref`、观察时刻和来源（账号标签只作可读别名，不替代 `account_ref`）；跨账号核验只有概述时，不替那个号补余额或到账时间。

**global reset 落地会把自然周期锚点整体推后重锚**（2026-10-11 实测：该账号自然锚点原为
10-17 12:12，Day 6 global 落地后重锚为 10-18 12:00，干净 +7d 从落地时刻起算——「提前回满」
的代价是自然重置晚一天）。回满读数里的 `reset_at` 以落地后新锚点为准，不沿用落地前的自然
锚点做「下次自然重置」判断。

**官宣到账核查依赖同一 `account_ref` 的前后读数；账号切走后该核查在监测轮内不可完成、按关闭
处理，不是可重试的 unknown。**（2026-10-20 实测：10-17 在账号 660f4c7f 取基线后用户切至 8ed5604f，
Day13 global 的 660f4c7f 到账核查即关闭；切回账号重登是官网 SOP 的常规查询手段，但监测轮不为此
调度切回。）监测轮发现官宣在途时趁账号未切尽早取同账号基线；复查条件只写当前登录账号的到账，
不给已切走的账号虚设 followup 任务。**账号级核查与事件级证据分开**：切号关闭的是账号级
核查；预测的事件级结算可用任何「窗口开启前已取基线」的观测账号——窗口内该账号计数变化
同样是 observed_interval 证据，不为此调度切回（2026-11-01 实测：c8fa7b56 在 2/2 窗口开启前
切走，判据换绑到新当前账号 8ed5604f 的窗口前基线）。
按[预测反馈的关闭入口](forecast-feedback.md#关闭或恢复账号追查)记录 `status=closed`、
依据与原始 finding，读回待查队列；到账是否明确仍保持原值。用户明确要求恢复核查时再写
`status=open`，不靠手写交接文字代替队列状态。

## 官网：复用 Google 登录，逐个查完

1. 先记录当前浏览器/配置文件、当前 ChatGPT 邮箱、切换菜单保存的邮箱集合及待恢复目标。
   查看页面身份后再绑定额度，不能用头像名字或当前 CLI 身份替代网页身份。这些邮箱只用于本次
   汇报里说明账号；写台账按 forecast-feedback.md 的隐私契约，以 `account_ref` 指代账号。
2. 打开官方用量页：`https://chatgpt.com/codex/settings/usage`。2026-09-08 实测会跳转到
   `https://chatgpt.com/codex/cloud/settings/analytics#usage`，页面标题为 `Codex and Work Analytics`。
   跳转或路径变化时按可见 Settings → Analytics → Usage 导航。
3. 读取 `Weekly usage limit … remaining`、页面实际出现的 5 小时窗口、重置时间、
   `Usage limit resets` 区域内的每笔类型与到期时间。`No usage limit resets available` 才是网页
   对零库存的直接证据；`Credits remaining 0` 不是。
4. 对尚未登录的目标账号，用 ChatGPT 的 `Add another account` / `Log in to another account`
   → `Continue with Google`。如果 Google 已保存该邮箱，直接选择这个已有账号继续登录；
   不要求用户重新提供密码，不创建新账号，不重新注册或购买 Pro。登录成功后重新核对 ChatGPT
   邮箱与计划，再读用量。Google 登录成功本身不能证明 ChatGPT 的计划或额度。
5. 一次只切一个账号，同一浏览器的多标签页共享登录状态。不要并行切账号，也不要让旧标签页
   的缓存余额冒充新账号余额。余额采到后记录时间，进入下一账号；不要因正在消耗而反复全表刷新。

仅使用当前宿主提供的浏览器工具；元素索引与 OAuth URL 都从当前页面取得。索引过期后先取
新状态，不重放旧索引。`Loading`、`Switching accounts` 或禁用的个人信息菜单不是失败终态：
等导航完成后读新状态；菜单已打开但仍禁用时可以关闭后重新打开一次。工具超时先确认当前
标签页已经到哪个页面，不能把一次导航超时解释成登录失败。

2026-09-10 kimi-webbridge 宿主实测的执行细节（原则通用）：读 usage 页数据用脚本提取
目标文本，不整页抓无障碍树——主页快照可上万 token，`document.body.innerText` 加正则
一次即可拿全邮箱、weekly 剩余、reset 时刻与 resets 数量。账号菜单经 portal 渲染，快照
可能抓不到菜单内容，菜单是否展开用**截图**确认，不靠快照下结论。页面按钮普遍校验
`isTrusted`，合成 click 与 PointerEvent 事件点不动，要走宿主的**真实输入通道**
（kimi-webbridge 即 CDP `Input.dispatchMouseEvent` 的 mouseMoved→mousePressed→
mouseReleased 序列）；宿主没有真实输入通道时不自起浏览器、不改用外部自动化（上节
「仅使用当前宿主提供的浏览器工具」仍然适用），把点击步骤标记为需人工完成并如实报告。
身份核对走 UI：`/backend-api/me` 与 accounts/check 端点实测返回空 PII（email 为空
字符串），完整邮箱以账号切换菜单的显示为准。点 `Continue with Google` 后当前标签页
可能被浏览器中**另一个扩展**导到 `chrome-extension://` 页，此后宿主全部工具报
「Cannot access a chrome-extension:// URL」——修复是关掉坏标签页再新开标签页导航
（在同一会话 tab group 内完成）；同一 Google OAuth 步骤第二次被劫持就把该步标记为需
人工完成并如实报告，不反复重试。

缩小读取结果到账号菜单、用量卡片和重置列表，避免反复输出全部聊天侧栏。过滤 tab 清单时
去掉 URL 的查询参数与片段；OAuth 回调可能把 token 或授权码放进 URL。不要保存完整回调
URL，不从聊天记录、浏览器 Cookie 库或旧工具回执中搜 token 来替代正常登录。

### 已有 ChatGPT 会话迁移

用户授权迁移现成登录态时，进入[Cookie Copy 接入](browser-session-migration.md)，
由独立 `cookie-copy` 处理复制与登录验证，再回到本 Skill 核对真实额度。
它直接迁移 ChatGPT/OpenAI 站点 Cookie，以重开后的预期账号与真实额度响应验收，
不依赖 Google 账号选择器。仅源有活会话且当前宿主允许该本地脚本通道时执行；
前文关于不得提取 Cookie token 替代正常登录的约束，保留在未授权迁移的普通查询路径。

### 隔离 Chrome profile 自动化：真实输入通道的适用边界（2026-09-16 实测）

用隔离 profile（`~/.chrome-profiles/tibo-codex-{a,b}`）+ Playwright `connectOverCDP` 自动
查询时，逐条是踩过的可执行事实，不是通用教程：

- **Playwright 由 `read-usage-profile.cjs` 自动解析**：优先使用普通安装；未安装时回退到
  `~/.chrome-profiles/tibo-cdp/node_modules/playwright`。其他宿主用 `TIBO_PLAYWRIGHT_PATH`
  指向 playwright 包的绝对路径，不需要手工设置 `NODE_PATH`；加载失败会明确报告依赖路径。
- **`open -na "Google Chrome"` 不继承 macOS 系统代理**。必须显式 `--proxy-server=…`
  （本机 `http://127.0.0.1:1082`），否则 chatgpt.com 直连挂起或 403。日常 Chrome 走系统
  代理正常，隔离 Chrome 不共享这份设置。
- **真实点击走 CDP `Input.dispatchMouseEvent`（mouseMoved→mousePressed→mouseReleased），
  对登录页 `/auth/login` 的 `Continue with Google` 按钮点得动**；但 chatgpt.com 首页那个
  `Log in` 按钮**实测点不动**（事件挂载不同，派发真实事件也无导航）。所以自动化登录一律
  先导航到 `/auth/login` 再点 SSO 按钮，别在首页点 Log in。按钮 `disabled:false`、
  `pointer-events:auto`、坐标在视口内也可能点了没反应——换入口比调坐标有用。
- **登录态判据用正面证据，不猜 URL**：解析到邮箱或 `Weekly usage limit` 文本才算已登录。
  `page.goto()` 抛错或超时、`chrome-error://` 与 `about:blank` 都是本次读取失败/unknown，
  不是登出；即使浏览器仍保留上一张 HTTPS 页面，其中的旧用量或登录文案也不能作为本次账号
  状态证据，必须停止登出与登录驱动分支。只有成功导航后的非错误页面缺少这些正面证据时才
  进入登出分支。登出时 usage 页可能留在 `/` 首页（有 Log in/Sign up）、也可能重定向到
  `/auth/login`，两种 URL 都得覆盖，只认 `/auth/` 会漏掉首页登出态。
- **当次隔离 profile 没有可用的 Google 会话 token**。当时 `import-google-cookies.py` 只搬到
  `ACCOUNT_CHOOSER`（账号记忆列表）+ `LSOLH` + 分析类 cookie，实测 `SID`/`__Secure-1PSID`/
  `__Secure-3PSID`/`HSID`/`SSID`/`SAPISID` 全无。Google 账号选择器会列出全部账号但**每个都
  标 `Signed out`**，点任意一个都要密码/验证码。所以自动化只能驱动到「Google 账号选择器」
  为止；密码/验证码/授权确认交人工，**不自动化输入**。人工登录一次后会话 cookie 存进隔离
  profile，之后验证读模式。这是当次 Google 路线的观察，不是 ChatGPT 现成会话不可迁移的结论；
  已授权迁移走上一节，不能预先宣称任何账号均可免密。
- **Google cookie 读不出明文邮箱**。CDP `Network.getAllCookies` 拿到的是 Google 侧编码值
  （`ACCOUNT_CHOOSER`/`LSOLH` 已是密文/编码），账号身份只能从页面 DOM 读（账号选择器或
  `myaccount.google.com`）。别试图解密 cookie 取邮箱。
- **Google OAuth 页渲染慢**：点击后约需 8–10s 才跳到 `accounts.google.com/…/accountchooser`
  并渲染出账号列表；固定 sleep 7s 会漏。检测用**轮询**等 `accounts.google.com` 页出现，别用
  单次长 sleep。
- **`connectOverCDP` 会间歇 handshake 卡死**（`/json/version` 有响应但 browser-level ws 挂起），
  连续重试无效时是这个 Chrome 实例坏了——`pkill -f 'user-data-dir=…tibo-codex-<x>'` 杀掉重拉
  一个干净的，比重试连接有效。成品脚本已内置 4 次重试。

## 登录上限与恢复

2026-09-08，官方帮助页写每个会话最多两个账号；同日实际点击第三个账号入口，弹窗要求
先选择一个账号退出。这是当时该网页会话的限制，不把它写成永久上限。用户说曾看到三个时，
记录其观察并检查当前菜单与添加提示；文档和单次实测都不能抹掉另一时刻的观察。

遇到上限时，保留用户正在工作的账号，明确选择允许临时替换的另一个网页登录位。
用户已授权逐个查账号且临时退出不影响进行中的工作时可继续；若会丢失草稿、打断其他工作，
或必须选择哪个账号长期保留，则先确认。绝不选择 `Log out of all accounts`。

不要把“菜单收起了”当作退出成功。实测 Codex 页点击某账号的 `Log out` 后菜单消失，但
后续清单仍能保留该账号；具体原因未核实。更明确的路径是回到 ChatGPT 首页，
`Add another account` → `Choose an account to log out` → 选择精确邮箱 → `Log out and continue`。
之后沿可见 Google 登录流程进入目标账号，并读回清单。直接打开登录链接可能改变保存组合，
不能用“两个账号都各登录成功过”证明两者同时保留。

上限弹窗的「选择一个退出」流程会**不可预期地改变整个保存集合**，不止被退出的那个账号：
2026-09-10 实测为添加第三个账号退出账号 B 后，终态集合里剩下的「1」不是未被退出的
账号 A，而是刚被退出的账号 B 的可恢复条目（Welcome back 弹窗可一键回登）——**未被
退出的账号 A 登录位反而消失**，且新账号 C 因 OAuth 被劫持未能加成。所以恢复义务覆盖
完整集合：操作前记录集合与当前账号（官网 SOP 第 1 步的要求），操作后逐项读回对比；
缺位与「当前账号不在」分别报告，缺的登录位需要用户手动走一次 Google 登录才能补回，
不冒称已恢复。

查询结束后按开始时记录的目标恢复：确认原邮箱集合重新出现在切换菜单中，再通过菜单选回
原当前账号，最后读回当前身份。CLI 与网页是两套登录面；网页恢复不证明 CLI 未变，任务不要求
切 CLI 时不运行 `codex login/logout`，也不替换 `auth.json`。恢复失败时保留可操作页面，
准确报告原集合、当前集合与剩余动作；不得宣布已恢复。

切号前确认共享浏览器没有并发操作者。取证标签被关闭、当前身份意外变化或页面被替换时，
立即暂停该浏览器的切号与恢复动作，核实占用后再继续；不要为兑现“切回”承诺覆盖别人的
正在进行的操作。可以继续本机只读取证。恢复未获读回时，将其列为未完成项。

用户希望四个账号都常驻、当前同一会话只容纳两个时，说明未满足的这一项。多个隔离浏览器
配置文件是可讨论的替代方案，需分别登录与验证；本技能没有实测四账号长期保留，不宣称已经
做到，不自动安装扩展、复制 Cookie 或新建整套账号管理系统。达到当前上限后不循环尝试加入。

## 汇报与停止条件

每个用户确认的账号一行：邮箱/标签、查询时间、周剩余、5 小时剩余（如有）、备用重置数量、
必要的到期时间和来源。省略所有账号都没有的 5 小时列；unknown 与 0 分开。
先回答“是否全部耗尽 / 哪个可继续用”，再放表格。100% 与 97% 分别写满额、接近满额，
不要为了附和用户把两者都叫满额。不跨账号相加剩余百分比；可汇总已核实的备用重置数量，
但未查完时必须标明“已核实小计”。

用户确认的所有账号均有当前读数，或某账号的正常认证路径遇到明确阻塞；且网页登录恢复
已读回或具体缺口已交代，即停止。只完成半张表、只读取过期工具记录、只说明没有现成登录态，
都不是提前结束理由。查询不授权点击 `Use reset`、购买 credits、改套餐或启用自动充值。

## 来源

- [OpenAI：banked resets](https://help.openai.com/en/articles/20001498-how-banked-codex-resets-work)
- [OpenAI：account switching](https://help.openai.com/en/articles/20001068)
- 2026-09-08 已授权现场查询：四个独立 Google 登录、官网用量卡与重置列表、官方用量端点、
  第三个登录位提示、最终邮箱集合与当前身份读回。只将这些操作边界归纳进此文，不保存私人邮箱和凭据。
