---
name: agent-message-local-coordination
description: >-
  Maintain local task/resource declarations and coordination request lifecycle after installation.
  Read before independent-session ownership lookup, shared-resource windows, native preflight,
  or receiving a peer-coordination envelope. No Agent Fleet dependency.
---

# 本地协调机制

执行者是使用本 Skill 的 Agent。先从本次加载的 Skill 路径取得绝对目录，
将下文的 `PEER_SKILL_ROOT` 设置为该目录；不要使用当前项目的 `scripts/`：

```bash
PEER_SKILL_ROOT='<absolute-directory-of-loaded-agent-message>'
test -f "$PEER_SKILL_ROOT/SKILL.md"
test -f "$PEER_SKILL_ROOT/scripts/peer.py"
```

使用包内 `scripts/peer.py` 和 `scripts/coordination.py`；仅需 Python 标准库。
首次 `coord` 或发送调用自动初始化共享状态目录，按
`AGENT_MESSAGE_STATE_DIR` → `PEER_MESSAGE_STATE_DIR` → `${XDG_STATE_HOME:-~/.local/state}/peer-message`
顺序解析并创建 `coordination.sqlite3`（保留原有 `peer-message` 历史与游标，升级零数据丢失）。
所有本机安装副本共用此位置，不额外安装服务，不让用户建立或维护记录；调用时更新和检查，不做后台广播。
`--state-dir` 只用于明确隔离的测试或不同操作边界，正常协作不各建一份库。

## 开工、范围变化和退出

执行者在独立会话首次编辑、重跑或派发前运行 `coord start`；Fork 也用相同入口。
任务 key 用工单或交付物的稳定标识，跨 clone/Fork 不改名；从当前宿主取 actor，
不复制历史原件或 context pack 里的宿主 ID。身份相互冲突时保留 unknown，
不清空环境变量绕过现有身份检查。

```bash
python3 "$PEER_SKILL_ROOT/scripts/peer.py" coord start \
  --repo '<absolute-target-checkout>' --path '<owned-repo-relative-file-or-directory-or-glob>' \
  --task '<stable-issue-or-deliverable>' --actor '<exact-current-host-address>' \
  [--ttl 3600]
```

重复 `--path` 只声明本次实际负责的文件、目录或相对 glob 模式（如 `src/*.py`、`scripts/**`）。入口按 origin 的远端身份与仓内路径
识别不同 clone，目录与子路径、以及 glob 与具体文件/目录前缀均会精确判定相交；不使用 cwd、clone 名或相似标题判断同一事项。
缺远端、路径越界、空资源或错误 actor 明确失败。非 Git 资源使用稳定 `--scope` 与
`--resource`；同一桌面或发布窗口在各会话中保持同一 key。不要把整个仓库声明成
一项小改动的资源，从而阻断独立文件。实现与 CLI 帮助由 `scripts/work_start.py` 和
`scripts/peer.py coord start --help` 维护。

**软租约（`--ttl`）与续约（`coord renew`）**：`coord start` 与 `coord claim` 支持可选 `--ttl <seconds>`（合法范围 `60..86400`，写入 companion 表 `owner_leases`，不改变 `owners` 既有 6 列 wire format）。租约到期后，该记录保持在库中并标为 `freshness=expired_unreleased`，**绝不自动删除或允许他人静默抢占**（`staleness != takeover`）；原负责人可用 `coord renew --scope <scope> --task <task> [--ttl <seconds>]` 刷新租约，其他会话撞见时仍需核实或联系原负责人。

`registered`（退出 0）只表示同一事务内完成已参与调用者的检查和本人登记，
`occupancy` 仍为 unknown。`conflict`（退出 3）给出现有负责人与建议的 `next_command`，直接定向协调，
先核实它的在制品或已有成果；不因陈旧或租约过期而抢占。`reconciliation_required`（退出 3）
给出已释放声明的线索与 `next_command`；release 不证明成果已交付。先读实际代码/PR/产物并向原负责人
核对仍缺的范围，确认确有新工作后，将返回的精确 `declaration_id` 作为
`--reconciled-declaration` 再运行同一入口。该参数只声明执行者已核验，不代替证据。
多页线索按 `unreconciled_total` 处理：传入已核过的 ID 后，下一次返回其余未核行；
声明变化会使旧 ID 失效。摘要有截断标记时不从截短身份猜地址，回同库定向 `status`。

范围变化时重跑同一 `start`；完成或已确认交接时仍由本人 `release`。
原生 parent/subagent 和团队内部委派直接沿宿主关联，不调用独立开工登记；
需要统一 CLI 分支的调用方可用 `--mode native-task`，它不查 actor、不打开协调库。
这些入口没有拦截所有文件写入；调用者仍按自己的开工/接续流程实际调用。

`coord status` 读取现存当前版本数据库时不申请写事务，也不执行清理；另一写者持有
RESERVED 锁时仍可读取已提交状态。首次建库及旧版本迁移保留原初始化路径；不支持的版本、
损坏数据库或缺失必要状态记录时明确失败，不返回伪造的空状态。

`coord status` 默认返回有界摘要，不展开消息 `receipt` 或内部 `slot`。每类最多显示
`--limit` 条（默认 20，上限 100）；`owner_page` / `message_page` 给出总数、当前偏移、
显示数、`truncated`、`has_more` 与 `next_offset`。摘要长字段和资源列表另有截断标记，
不能从截短的身份字段猜收件地址。stdout 超过字节上限时明确失败，改用较小页或导出。

`--scope` 只筛负责人；消息没有可靠的项目 scope，仍明确标为 global。
只查占用可加 `--owners-only`，消息行省略但总数和待答请求/未知发送计数仍保留。
查具体事项用 `--topic`，查双方用 `--participant` 的精确已存地址，或用 `--kind request`。
未知发送和有效 request 优先显示；过期记录不自动关闭或消失。计数只覆盖这些筛选条件，
消息数量或空登记不能证明无人使用桌面，也不能代替接收侧送达证据。
省略筛选参数表示不筛选；显式传空白的 scope/topic/participant/message-id 则报错，不扩大查询范围。

```bash
python3 "$PEER_SKILL_ROOT/scripts/peer.py" coord status --scope '<project>' --owners-only
python3 "$PEER_SKILL_ROOT/scripts/peer.py" coord status --topic '<project>:publish-window' --limit 10
python3 "$PEER_SKILL_ROOT/scripts/peer.py" coord status --topic '<project>:publish-window' --limit 10 --offset 10
python3 "$PEER_SKILL_ROOT/scripts/peer.py" coord status --message-id '<exact-message-id>' \
  --details --output '<new-private-json-path>'
```

完整选中行和回执通过 `--details --output` 显式导出；文件必须是新路径，权限为 `0600`，
stdout 只回文件定位、大小和分页信息，不覆盖旧证据。普通 `--output` 则导出摘要页。
保留导出原件，按需要读取字段，不把整个大文件再次灌入上下文。`--offset` 是实时视图的
页偏移，不是冻结快照；并发变化时重新定位事项或精确 ID，不能把拼接多页当成完整静态盘点。
原 Python `Board.status()` 完整读取接口保留；本变化只作用于 CLI 展示，不改变协调生命周期。

`registered` 表示记录本人参与范围；`conflict` 返回已登记负责人和待协调原因，退出 3。
直接定位该负责人，不枚举全机再逐个询问。相交资源也会阻止另一负责人登记。
首次使用的空表只表示尚无参与登记，仍核对实际写者；登记是声明，不是资源锁、
权限或“无人占用”的证明。独立范围可并行，交接仍沿实际执行权合同核验。

低层 `claim` 与现有交接命令保留；独立开工与范围变化使用上面的 `start`，不要以裸
`claim` 替代跨 clone 路径检查。负责人的更新时间只表示声明
新鲜度；陈旧声明保留并返回 stale，不自动换负责人。完成或已核实交接后由本人释放：

```bash
python3 "$PEER_SKILL_ROOT/scripts/peer.py" coord release --scope '<project>' --task '<issue-or-deliverable>'
```

返回 `released`。未释放的陈旧项定向核对，不能通过删库、假身份、超时或重启绕过。
原生 parent/subagent 已有任务树关联，不为每条内部消息调用此板。

**共享 checkout 的写者生命周期与 PR 集成**：同一 checkout 可能有多个写者（peer 会话、并行 agent），进程退场不等于写者消失——2026-12-20 实测：peer 进程按 socket 消失 + registry 零命中 + `ps` 无进程三证判定退场后，同一 checkout 上的写者仍继续推进（rebase、merge main 进分支、squash merge、分支退役）直至 merge 前 1 分钟。判定一个写者是否退场用三证合一：`/tmp/cc-socks/` 消息 socket 消失、session registry 全量扫描零命中（含 `~/.claude` 与全部 `~/.claude-profiles/*/sessions`）、`ps -eo` 全量无该进程（`-r <session>` 恢复的进程带 `-r` flag；无 flag 的裸 `claude --settings` 无法归属）；辅助信号：teams manifest 消失、transcript 尾部只剩 cost-state、仓库提交停更。**收尾前重读现场**：`git branch --show-current`、`ls-remote`、reflog——不拿数小时前的观测当当前态；共享 checkout 上每次 HEAD/远端变更都可能被并行写者推进（`shared-repo-head-drift` 类观测只报变化，不替你判定归属）。**rebase 后重推前核远端**：远端 tip 可能被手改版本号（不在 main 的 marketplace 版本叠加）或被 merge 追上；`--force-with-lease` 报 `stale info` = 远端已动，先 fetch 核内容等价（5 个 skill 文件哈希 + tree diff）再决定 force，不盲推。**PR 集成会自己演进**：base-move 契约要求 rebase 时先 `merge-tree --write-tree` 核内容冲突——GitHub 的 `CONFLICTING/DIRTY` 可能是 mergeability 缓存重算的误报（单树退出 0 即无内容冲突）；集成裁定（rebase 替代 merge、attestation 迁移）归档到 pro 仓后再动 PR。

交接独立会话的声明时，由原负责人和接手者各在自己的真实身份下执行；不替对方 release：

```bash
# 原负责人：确认交接范围和接手者已同意后释放同一事项
python3 "$PEER_SKILL_ROOT/scripts/peer.py" coord release --scope '<project>' --task '<issue-or-deliverable>'
# 接手者：原负责人释放后，用同一 scope/task/resource 登记并读回
python3 "$PEER_SKILL_ROOT/scripts/peer.py" coord claim --scope '<project>' --task '<issue-or-deliverable>' \
  --resource '<shared-repository>:publish'
python3 "$PEER_SKILL_ROOT/scripts/peer.py" coord status --scope '<project>' --owners-only
```

接手者核对读回的 owner、task 和 resource；`conflict` 时回到现有负责人协调，不抢占。
这只交接协调声明，实际写权限、锁和发布窗口仍按资源自己的合同取得。
原负责人交出产物后，继续承担交付责任，直到接手者沿约定入口实际使用并读回所需结果，
或明确接受尚缺步骤的责任；消息已送达、声明已释放都不单独证明业务完成。
可在短窗口结束时先释放发布资源，不为等待产物使用而持续占用它。

## 同一问题只保留一个有效请求

窗口请求是时效性消息。有效期取实际请求的结束时间；相对窗口可用
`--expires-in <seconds>`，已定绝对结束时间则用带时区的 `--expires-at`。
两者不能同时给，不把已过去的窗口换成“从现在再等五分钟”。

```bash
python3 "$PEER_SKILL_ROOT/scripts/peer.py" send '<exact-target>' request.txt \
  --kind request --topic '<project>:publish-window' --expires-in 300 --json
```

这里的 300 是该请求明确需要的五分钟窗口示例，按真实请求调整。发送前自动 reserve
同一 sender/recipient/topic/event；已有待答记录返回 `suppressed_pending` 和原 message id，
不调用 transport。换措辞不新建请求。过期请求返回 `suppressed_expired`，不入队。
`--event` 仅用于实际新增证据/交付版本，不能填随机数或重试计数规避去重。

普通旧式 send/broadcast 仍支持，按相同正文短期抑制重复投递，不凭正文关键词推断
过期或“无需回复”。新阻塞、不同收件人和不同事项仍可发送。默认去重与声明新鲜度
窗口在实现常量维护；它们是可逆运行默认值，不是用户授权或全局业务阈值。

## 可被新版本替代的状态

发送者确认消息是同一事项的当前快照、后续版本可整体替代它时，使用 `--kind state`：

```bash
python3 "$PEER_SKILL_ROOT/scripts/peer.py" send '<exact-target>' status.txt \
  --kind state --topic '<project>:publication-status' --event '<actual-revision>' \
  --expires-at '<actual-deadline-with-timezone>' --json
```

原生发送用同样参数执行 `coord prepare`，随后沿原生工具发送并 `coord commit`。
state 必须有稳定 topic、真实 event 和明确有效期；普通 notice、累计完成证据和
尚需答复的新阻塞继续用 notice/request，不按标题或正文相似度改成 state。
同一 sender/recipient/topic 构成状态流。新版本在 transport 接受或实际收件后生效，
旧版本收件返回 `ignore_superseded`；reserved/unknown/确定未发送的新版本不凭空撤销旧状态。
先后按首次登记版本的顺序，不比较 SHA 大小或接收顺序，也不因重试或时钟回拨倒序。
旧版本重发返回 `suppressed_superseded`，同版本重复返回 `suppressed_state_revision`，
均不调用 transport。同 event 的正文不能改变；发生真实新阻塞时用 notice/request
保留它，不换随机 event 绕过检查。只有已核定 `not_sent`、且尚未被较新生效状态替代的
版本可再次准备发送。

版本身份保存在独立的本地 state_events 表，消息关闭或常规清理后仍保留。
现有 messages 表、旧消息身份及旧模式不改写。发送与接收端必须使用支持 state 的
CLI；旧 CLI 能继续处理原 notice/request/reply，但不提供新状态模式的替代判断。
旧的无 topic/有效期通知仍走语义分流，不给它猜截止时间，不删除已有宿主队列。

## 原生跨会话通信

### 先发现完整工具面，再选通信通道

执行者先检查当前宿主实际暴露的工具，包括可延迟发现的工具，再判断目标是否能用
原生通道到达。只看到父子 agent 的 collaboration 工具，不能据此断言独立会话没有
原生通信。若宿主提供工具目录或搜索接口，用它查找独立会话的列举、读取和发送能力，
再读取所选工具的实际 schema；没有完整发现能力时明确覆盖缺口，不把未看到当不存在。

例如，某次 Codex 工具面另有独立线程的 list/read/send 工具，首次可见列表却只展示
父子协作入口。此时先发现那组原生工具、核对目标线程及发送参数，随后沿现有
`coord prepare → 原生发送 → coord commit` 流程执行。这个例子不保证其他宿主或
下一次会话提供同名工具；消息长度、字段和回执均以当次 schema 为准。
原生通道确实不覆盖目标时才进入既有脚本路线；原生拒绝、Held 或送达未明仍按原边界
处置，不能据此换 transport。这里的发现顺序由执行者负责，不由发送 guard 代查工具。

需要独立会话或跨产品协调时，才按现有身份协议绑定发送者和回信路线；普通父子 agent
交办继续使用宿主身份，不为该例额外执行脚本身份探测、登记或发送。

宿主同时继承 Claude、Codex 与 Antigravity 身份时，在每个写入型 `coord` 子命令后传
`--actor codex:<完整 UUID>`、`--actor claude-session:<完整 UUID>` 或 `--actor antigravity:<完整 UUID>`，明确当前宿主。
它必须逐字匹配所选产品的环境身份（Antigravity 校验 `ANTIGRAVITY_CONVERSATION_ID`）；同产品身份冲突、缺失或空值仍拒绝。
`prepare` 的 `--from` 也受同一校验；后续 `commit/receive/finish/claim/release`
继续传相同的 `--actor`。原生发送仍由宿主事件独立校验，不能用该参数选择另一会话。

在安装或源路径、解释器绑定变化时，从实际安装入口运行：

```bash
python3 "$PEER_SKILL_ROOT/scripts/install_native_guard.py" \
  --python '<absolute-fixed-python-owned-by-the-host-installer>'
```

选用现有宿主 hook 安装器管理且通过安装器版本检查的固定入口，不从 PATH 或其他
产品的版本目录猜运行时解释器；命令中的 `python3` 只用于这次显式安装。
读回返回的 `config` 与 `entry`：前者记录所选模块与解释器，后者是固定启动入口。
安装器使用 `XDG_CONFIG_HOME`、`XDG_STATE_HOME`，未设置时采用其实现的默认目录；
不要手写绑定路径或将它们误当共享协调库。绑定位于包外，同机各安装副本共用协调库。
`bound` 只证明绑定已写入，不表示 hook 已注册、已获信任或实际执行。
插件的 `hooks/hooks.json` 只注册独立会话发送的 PreToolUse 检查。已有宿主统一入口时，
在原入口调用 `scripts/native_guard.py` 的 `installed_check(event)`；保留其他拒绝与权限检查，
不要再注册第二套相同入口。Codex 新增或改变 hook 定义时让用户在 `/hooks` 信任精确
定义，不写信任回执、不重启其他会话。源路径由当前插件入口或已选安装入口取得；
源支持更新时继续读取同一路径，不复制另一份规则。
在 Claude Code 2.1.295+ 保留包内 `onFailure: block`，并验证解释器缺失也被拒绝。
其他宿主的启动失败、超时或 hook 被禁用不凭包装器退出码宣称强制覆盖；实测当前
宿主的这些边界，缺少失败阻断契约时报告该缺口，不修改宿主信任或权限伪造保证。

用实际宿主调用验收：未 prepare 的原生发送须在 transport 前被拒绝，正常 prepare
后须能进入原 transport；再验证过期、改写正文和另一个调用重复使用同一 id 被拒绝。
只运行脚本夹具不声称宿主已生效。宿主缺少匹配的可信前置入口时报告缺口，保持
原通道与权限，不以 Skill 被加载或配置文件存在作为强制拦截的证据。

原生工具覆盖收件人时只发送原生消息。本 Skill 维护同一状态，不换 transport：

### 完整信封限制与失败收口

发送前按当前宿主工具的实际限制核对完整 `body`，包括协调信封；限制按 UTF-8
字节计时，用 `len(body.encode("utf-8"))`，不拿原始正文的字符数代替。
原生工具声明字节上限时，用该实际值执行预检；`NATIVE_MAX_BYTES` 只是本次命令的
shell 参数变量，不是应用配置。它核对包含 metadata、advisory 和 reply 关联行的完整信封：

```bash
: "${NATIVE_MAX_BYTES:?Set the UTF-8 byte limit from the current native tool schema}"
python3 "$PEER_SKILL_ROOT/scripts/peer.py" coord prepare '<exact-target>' request.txt \
  --kind request --topic '<project>:publish-window' --expires-in 300 \
  --max-envelope-bytes "$NATIVE_MAX_BYTES" --json
```

预检超限时不生成可提交的 `message_id`，也不保留
发送预留或新 state revision；`--json` 返回 `status=error / outcome=not_sent`，退出码
为 2。此时不调用原生发送或 `coord commit`，缩短原始正文后沿原准入重新 prepare。
未声明或非字节计量的限制不猜值；省略参数保留原流程，
发送前仍按工具实际合同检查。此检查不发送消息、不改变权限，也不替代原生回执。
只有 `prepared` 才记录其 `message_id` 并将输出的 `body` 原样交给原生工具。
若已取得 prepared id，随后才发现完整信封超限，且已确认 transport 未调用，先执行
`coord commit --message-id '<prepared-id>' --outcome not_sent`，再缩短原始正文，
沿原准入重新 prepare。不得截改 prepared body、只删信封或改走其他 transport；
transport 是否调用不明时，沿下文原通道读回，不凭超限推定未发送。

### 返回值驱动的 Codex 原生执行

当前宿主确实提供 `mcp__codex_tui__send_message_to_thread({threadId,prompt})`、
且其 prompt 上限仍为 1000 UTF-8 bytes 时，使用下面的同 cell 编排。先按上节完成
目标发现与当前宿主身份核对；父子 subagent 继续直接走宿主协作，不进入此入口。
将 `skillRoot`、`actor`、`target`、`message` 填为本次已核实的值，其余参数从返回值派生。

```javascript
const skillRoot = "<absolute-loaded-peer-message-directory>";
const actor = "<exact-current-host-address>";
const target = "<discovered-codex-address>";
const message = "<authorized-message>";
const sh = value => "'" + String(value).replace(/'/g, "'\\''") + "'";
async function coord(tail) {
  let part = await tools.exec_command({
    cmd: ["python3", skillRoot + "/scripts/peer.py", "coord", ...tail].map(sh).join(" "),
    yield_time_ms: 1000
  });
  let output = part.output;
  while (part.session_id) {
    part = await tools.write_stdin({session_id: part.session_id, chars: "", yield_time_ms: 1000});
    output += part.output;
  }
  if (part.exit_code !== 0) throw new Error(output);
  return JSON.parse(output);
}
const prepared = await coord(["prepare", target, "--message", message,
  "--actor", actor, "--max-envelope-bytes", "1000"]);
if (prepared.status !== "prepared") {
  text(prepared);
} else {
  const original = JSON.stringify(prepared);
  const owner = prepared.metadata.sender;
  const call = await coord(["native-call", "--prepared-json", original, "--actor", owner, "--json"]);
  if (call.status !== "prepared") {
    text(call);
  } else {
    let receipt;
    try {
      receipt = await tools.mcp__codex_tui__send_message_to_thread(call.arguments);
    } catch (error) {
      receipt = {error: String(error)};
    }
    text(await coord(["commit-native", "--prepared-json", original,
      "--native-result-json", JSON.stringify(receipt ?? null), "--actor", owner, "--json"]));
  }
}
```

`native-call` 只生成参数，不发送、不代替原生 guard。它和 `commit-native` 均核对原
prepare 的完整信封、ID、收发人和本地准备摘要；suppression 不生成发送参数，也不
commit。保留原 JSON，不重建信封或手抄 UUID。

`commit-native` 仅将已观测的单个 text block、内容为精确
`{"threadId":"<本次目标UUID>"}` 的 JSON 回执识别为 `accepted`；MCP `isError`
缺失或显式 `false` 均可。可选 `structuredContent` 出现时，须与 text 解析出的
`{threadId}` 完全一致；缺失正常，null、空值或冲突都记 `unknown`。
空、畸形、不同目标、错误标记、未知其它顶层字段或异常对象也记 `unknown`，
不从报错文字猜 `not_sent`。accepted 只证明 transport 接受；不证明收件人已读或执行。
拒绝不换 transport；reserved/unknown 继续沿下面的原通道核定屏障处理。
其它原生工具继续按实际 schema 使用原有 prepare/send/commit，不将本例参数套给它们。

### 原生调用与回执

其他 suppression 状态安静结束。前置检查绑定宿主的发送 session、实际收件人、完整
body 和 tool-use id；缺失记录、过期、正文改写、已收件/关闭/结果未知、被新状态替代
或同一 id 用于另一个调用均拒绝。同一宿主调用的 hook 重入不另发消息。
旧安装生成的无正文校验记录保留，但不能假定它尚未发送；先核对旧结果再准备。
前置检查只记录尝试，不记录送达，也不授予权限。随后按原生回执记录结果：

```bash
python3 "$PEER_SKILL_ROOT/scripts/peer.py" coord commit --message-id '<prepared-id>' --outcome accepted
```

确定未发送用 `not_sent`，结果不明用 `unknown`。accepted 只证明 transport 层。
中断留下的 reserved/unknown 不自动重试，即使窗口已过；先在原通道读回精确消息，
再用 commit 将结果核定为 accepted 或 not_sent。不删除宿主队列，不恢复其他会话。
同一未变化请求已经 prepare 后，若原生 transport 不可用或拒绝，且能证明 transport
未被调用，先将该 prepared id 记为 `not_sent` 后停止本轮协调；不要换新 id 对同一
正文和窗口反复 prepare，也不改走脚本 transport。只有正文、目标或实际窗口发生真实
变化时才重新评估新请求。共享 checkout 的 clean status 只说明当时没有文件差异，不是
写窗口 ACK；未取得受影响写者的明确回执，不覆盖、切换或清理其工作树。
不能将 `coord prepare` 的 body 再喂给脚本 send；脚本 send 自己准备并拒绝手写协调元数据。

## 收件、回信和关闭

新信封含 `[peer-coordination: ...]`。先保存实际信封并读取：

```bash
python3 "$PEER_SKILL_ROOT/scripts/peer.py" coord receive received.txt
```

`coord receive` 默认输出 JSON，传入 `--json` 时退出 `2`。

帧格式实测（2026-12-11）：保存的信封若含完整 cross-session-message 文本（`[peer-message-id]` 行 +
coordination 行 + 正文）会报 `unknown coordination envelope framing`；`coord receive` 接受的帧是仅含
`[peer-coordination: {...}]` 那一行的文件。`conflicts with prepared record` 表示该 id 已有接收记录，
不阻断对实际问题的回答——reply 在 accepted 时自动结清协调行，原 request 过期则按 SKILL 的 notice 路径补发。
也可从 stdin 读取（`coord receive -`）。`action_needed` 原子领取该记录一次，随后只
处理它仍有效的问题；`already_processing` 不重复执行，也不声称上次动作已成功。
`ignore_expired/ignore_superseded/ignore_closed` 安静收下，不回 ACK、不申请新窗口。
`legacy/unknown` 回到现有语义分流，保留覆盖缺口，不能丢掉新阻塞。

调用者已按接收分流确认这只是完成/确认通知，或相关问题已有后续证据解决，且没有
未回答问题或会改变下一步的新证据时，直接走无需回复的消费出口：

```bash
python3 "$PEER_SKILL_ROOT/scripts/peer.py" coord receive received.txt --disposition no-reply
```

此参数不分类正文。CLI 先执行同一完整性、身份、过期及重复检查；对已确认 transport
的非 request 记录，在同一事务复用 finish 关闭，返回 `closed`、`reply=not_created` 和
`disposition_source=caller`，不创建 ACK、不调用发送。已过期/关闭/替代仍返回原 ignore
状态；`legacy/unknown` 仍保留原覆盖缺口。request 一律拒绝此捷径，先正常 receive，
回答问题或核实其已解决后再 finish。reserved/unknown transport 也拒绝且回滚本次领取，
保留原发送的核对与重发屏障。摘要冲突不会因无需回复而跳过。

收到 `closed` 后只结束这次协调；它不证明业务完成，也不要求再次读 Git、部署或给用户
新播报。宿主是否允许无文本结束须按当前工具合同判断；CLI 不能保证 ChatGPT 不产生
final，也不通过归档线程实现静默。默认 receive 保留 `action_needed`，由执行者判断是
有效请求、交付失效证据还是普通通知；正文写着“无需回复”不改变这个边界。

保存的是宿主实际收到的完整字符串，包括 metadata 行、advisory、空行和末尾空白。
文件和 stdin 均以 UTF-8 接收，保留原始 LF/CRLF 行尾；不要先通过文本转换器规范化。
从宿主事件或下方 inbox inspection 导出原字段，用 `write_bytes(envelope.encode("utf-8"))`
保存；不要重排 metadata JSON、手抄正文或用 heredoc / `echo` 重建信封：它们可能补一个
原文没有的末尾换行。不要对原文 `strip()`，原本存在的换行也属于内容。
`content conflicts` 后保留失败输入，从原宿主事件重新取件并比较字节；只在取得原件后重试。
不能靠试删空白、重算 prepared 摘要或换通道使冲突输入通过。仅剩手抄件时保留未核实状态。

当前 Claude 原生入站若已有 `type='queue-operation'`、`operation='enqueue'` 记录，
其 `content` 才是完整的 `cross-session-message` 信封；按
[既有 Claude receipt 形态](protocol-and-discovery.md#claude)选择该字段。
不要用附带宿主说明的展开 user message，也不要用剥离 wrapper 的 `origin.body`
替代它。这是原字段选择，不是文本规范化；没有该记录时仍沿所属历史 reader
和未知覆盖出口处理，不全库扫描。

保留完整原信封；有本地 prepared 摘要时，receive 先核对正文及协调元数据，再领取或判断过期/关闭。`integrity=verified_prepared_core` 只证明与该本地准备记录一致，不证明发送者身份或用户授权。正文冲突、损坏摘要或不能识别的包装明确报错，保留输入和状态，不能按旧回执忽略，也不要重写正文凑过检查。无摘要的旧记录仍按旧生命周期处理并标 `unavailable_legacy_digest`；无协调字段标 `legacy_no_metadata`，都不补造摘要或有效期。正常的新消息仍使用自己的 ID 处理，不因话题相同被丢弃。

确需回信时优先使用 `peer.py reply <message-id>`（接受完整 ID 或唯一 `>=8` 位 hex 前缀，自动继承收件人、topic 与 `thread_id`，并在 `accepted` 时自动结清原入站记录）；显式 `send` 仍支持并关联原 id。短时请求已过期/关闭时回信也会被发送前抑制：

```bash
# 推荐：一键回复并自动传播 thread_id、结清原入站记录
python3 "$PEER_SKILL_ROOT/scripts/peer.py" reply '<original-id-or-8hex>' reply.txt --json
# 或显式指定 send + finish
python3 "$PEER_SKILL_ROOT/scripts/peer.py" send '<original-sender>' reply.txt \
  --kind reply --in-reply-to '<original-id>' --json
python3 "$PEER_SKILL_ROOT/scripts/peer.py" coord finish --message-id '<original-id>'
```

若收到来自 Antigravity 子代理的请求且 `peer.py reply` 报 `is a subagent/nested conversation`（exit 3），不要重跑 `reply`：按 `conversation_summaries.db` 的 `parent_conversation_id` 或 `peer.py list --provider antigravity` 定位其顶层父会话，以 `peer.py send antigravity:<top-level-parent> reply.txt --kind notice --topic <topic>` 回传协调结论，再显式执行 `peer.py coord finish --message-id '<original-id>'` 结清原入站行。

原生工具覆盖原发送者时，回复仍走 `coord prepare` → 原生发送 → `coord commit`，不改走脚本 `send`：

```bash
# 前置：已保存完整原信封；action_needed 且判断确需回信。
python3 "$PEER_SKILL_ROOT/scripts/peer.py" coord receive received.txt
python3 "$PEER_SKILL_ROOT/scripts/peer.py" coord prepare '<original-sender>' reply.txt \
  --kind reply --in-reply-to '<original-id>'
# 只有 prepared：把输出的 body 原样交给原生 SendMessage，然后记录本次 prepared id。
python3 "$PEER_SKILL_ROOT/scripts/peer.py" coord commit \
  --message-id '<prepared-id>' --outcome accepted
```

prepare 后原 request 仍可能过期；reply 自身的 `expires` 为 `null` 不延长原请求。
原生 guard 还会检查关联请求。若它明确阻断且可证 transport 未调用，将本次 reply
用 `coord commit --message-id '<prepared-id>' --outcome not_sent` 收口；结果未知则
先沿原通道读回，不重发、不把旧回复改成 notice 绕过原问题。真正的新事实仍按下方
新 notice 分支评估，不恢复旧窗口。

原 request 已过期或关闭时，`peer.py reply <message-id>` 仍退出 `0`。用 `--json` 检查回执中的
`status` 和 `transport_status`。`status=suppressed_closed_reply` 与 `transport_status=not_sent`
表示发送前抑制。对该原请求停止，不重试、不换脚本发送，也不把旧回复改写成新消息绕过抑制。
若另有会改变对方下一步的新事实（如状态变化或交接结果），按 [新 notice 分支](protocol-and-discovery.md) 独立评估，
用 `peer.py send '<target>' notice.txt --kind notice --topic '<topic>' --event '<event>'` 另发通知，不把它当作原请求的回复。
原生 `accepted` 仍只证明 transport 层；原问题处理完后才按上文 `finish`。

正常收件处理完或问题已有后续证据解决时 finish；返回 `closed`，不证明业务完成。
处理中的会话中断后先核对该消息的实际后续动作，再由参与者 finish；不凭
`already_processing` 自动重做，也不将真正未完成的工作报为完成。
发送状态与收件领取/关闭分别记录。实际信封可能先于发送者的 commit 到达，
接收者仍只领取一次；接收者处理后关闭不会被迟到的发送回执重开。
发送状态未知时，发送者仍需原通道读回，不能自行 finish 抹掉未知；实际已收件
并领取的接收者可在处理后关闭。旧协调库升级保留原领取和关闭事实。
错误身份、损坏库或未知 schema 明确报错并保留数据，不另建空库制造“无人负责”。

### 从 Codex 入站原件接收

已知自身 message ID 的脚本 `peer-message` 信封及受支持的原生协调入站使用此配方。先按
[按自身 ID 只读查看入站信封](protocol-and-discovery.md#按自身-id-只读查看入站信封)
核对支持范围和当前 help；原生工具覆盖的通信仍走原生机制。取件器验证受支持的
`codex_delegation` 载体后返回精确的内层协调信封，不手抄、重建或转换包装。

执行 Agent 将 `INBOX_TARGET` 设为当前宿主实际的 `codex:<完整 UUID>`，
`INBOUND_MESSAGE_ID` 设为该入站信封自身的精确 ID，再执行整段。它只从 JSON 的
`.message.envelope` 保存原文，不补标题、协调字段或换行；继承双产品身份时由
现有 `--actor` 校验本次 Codex 身份，不删除环境变量来绕过身份检查。

```bash
(
  set -eu
  umask 077
  : "${PEER_SKILL_ROOT:?Set to the loaded peer-message directory}"
  : "${INBOX_TARGET:?Set to the exact current Codex host address}"
  : "${INBOUND_MESSAGE_ID:?Set to the exact inbound envelope ID}"
  inbound_dir=$(mktemp -d "${TMPDIR:-/tmp}/peer-inbound.XXXXXXXX")
  printf 'Inbound evidence: %s\n' "$inbound_dir"
  python3 "$PEER_SKILL_ROOT/scripts/peer.py" inspect-inbound "$INBOX_TARGET" \
    --message-id "$INBOUND_MESSAGE_ID" --json > "$inbound_dir/inspection.json"
  python3 - "$inbound_dir/inspection.json" "$inbound_dir/received.txt" \
    "$INBOX_TARGET" "$INBOUND_MESSAGE_ID" <<'PY'
import json, sys
from pathlib import Path
source, output, target, message_id = sys.argv[1:]
result = json.loads(Path(source).read_text(encoding="utf-8"))
message = result.get("message") if isinstance(result, dict) else None
if not (isinstance(result, dict) and result.get("target") == target
        and result.get("message_id") == message_id
        and result.get("inspection_status") == "found"
        and type(result.get("message_count")) is int and result["message_count"] == 1
        and result.get("errors") == [] and isinstance(message, dict)
        and message.get("message_id") == message_id
        and message.get("envelope_type") in {"peer-message", "native-coordination"}):
    raise SystemExit("Inbound inspection is not one exact supported match; retain evidence and stop")
envelope = message.get("envelope")
if not isinstance(envelope, str) or not envelope.strip():
    raise SystemExit("Inbound envelope is missing or empty; retain evidence and stop")
with open(output, "xb") as saved:
    saved.write(envelope.encode("utf-8"))
PY
  python3 "$PEER_SKILL_ROOT/scripts/peer.py" coord receive "$inbound_dir/received.txt" \
    --actor "$INBOX_TARGET"
)
```

查询失败、无匹配、没有适用 store、必需字段缺失、冲突或不支持的格式时，在 `receive` 前停止，保留
查询输出与错误。仅缓存缺失且已知精确宿主与入站 ID 时，可进入下面的原始事件取件；
身份、摘要或格式冲突仍按原有完整性分流，不靠换来源放行。不从截断显示或摘要重建信封，
也不自动重查、重发或恢复 session。
`receive` 的结果继续按本节分流；找到原件或领取成功都不证明模型已读、业务完成或用户授权。

### 入站缓存缺失时读取原始宿主事件

适用：上述缓存取件未覆盖一条已知的原生入站。先用已安装的当前宿主历史读取 owner，
以完整会话身份定位唯一原始记录，再按入站 ID 导出包含完整工具事件的 JSON。
会话身份和覆盖边界以该读取 owner 的当前协议核实；不全库扫描、不新写历史解析器，
也不把当前工具的空 turn 或缓存未命中当作原件不存在。没有可用读取 owner 时保留 unknown。

对当前读取 owner 导出的 `results[].original.payload.output`，只接受完整的原生
`function_call_output`。以下取件步骤沿用现有 wrapper 解析器选择精确 ID 与收件人，
保存整个 `output` 原文；只在输出格式确为该 schema、身份核验通过且未截断时使用。
`HISTORY_EXPORT` 是读取 owner 的完整导出，不是人工拼出的 JSON。

```bash
(
set -eu
umask 077
: "${PEER_SKILL_ROOT:?Set to the loaded peer-message directory}"
: "${HISTORY_EXPORT:?Set to the verified complete history export}"
: "${INBOX_TARGET:?Set to the exact current Codex host address}"
: "${INBOUND_MESSAGE_ID:?Set to the exact inbound envelope ID}"
: "${RECEIVED_FILE:?Set to a new private output file}"
python3 - "$PEER_SKILL_ROOT" "$HISTORY_EXPORT" "$INBOX_TARGET" \
  "$INBOUND_MESSAGE_ID" "$RECEIVED_FILE" <<'PY'
import json, sys
from pathlib import Path
root, export, target, message_id, output = sys.argv[1:]
sys.path.insert(0, str(Path(root) / "scripts"))
from coordination import codex_delegation_inner, native_coordination_metadata
data = json.loads(Path(export).read_text(encoding="utf-8"))
if data.get("truncated") is not False or not isinstance(data.get("results"), list):
    raise SystemExit("Incomplete or unsupported history export; retain unknown")
matches = set()
for row in data["results"]:
    if not isinstance(row, dict) or row.get("truncated") is not False:
        raise SystemExit("Incomplete history event; retain unknown")
    original = row.get("original", {})
    payload = original.get("payload", {}) if isinstance(original, dict) else {}
    if not (original.get("type") == "response_item"
            and payload.get("type") == "function_call_output"
            and payload.get("namespace") == "codex_tui"
            and payload.get("name") == "send_message_to_thread"):
        continue
    raw = payload.get("output")
    inner = codex_delegation_inner(raw)
    meta = native_coordination_metadata(inner)
    if meta and meta["id"] == message_id and meta["target"] == target:
        matches.add(raw)
if len(matches) != 1:
    raise SystemExit("No unique exact original; retain unknown")
with open(output, "xb") as saved:
    saved.write(matches.pop().encode("utf-8"))
PY
python3 "$PEER_SKILL_ROOT/scripts/peer.py" coord receive "$RECEIVED_FILE" \
  --actor "$INBOX_TARGET"
)
```

保留导出文件及其源记录定位，由 `coord receive` 验证准备时的正文摘要、身份和生命周期。
不要自行剥离 XML、补换行、重排 JSON 或用引用摘要修补原件；摘要不一致、原件缺失、
多份冲突、读取覆盖不完整时保留 unknown。此分支只恢复同一入站的证据，不授权换通信通道、
重启业务、回复过期请求或绕过宿主拒绝。

### 从 Claude 跨会话入站原件接收

Claude 宿主显示的 `<cross-session-message from-name="…">` 不走 `inspect-inbound`：该命令只接受
`codex:<canonical UUID>`。不要按聊天显示手抄 wrapper，也不要把 `origin.body` 单独喂给
`coord receive`——前者可能丢空白，后者缺少 `_prepared_core` 需要的 host wrapper。

已知当前 Claude Session ID 与入站 coordination ID 时，从该会话的精确宿主事件取件。
宿主既可能在 wrapper 第二行写入 `[peer-message-id: <id>]`，也可能直接让
`[peer-coordination: {...}]` 成为第一正文行；以下形状均须按原始 `content` 保存：

```bash
(
set -eu
umask 077
python3 - "$SESSION_JSONL" "$INBOUND_COORDINATION_ID" "$RECEIVED_FILE" <<'PY'
import json, os, sys
from pathlib import Path
session, message_id, output = sys.argv[1:]
marker = f"[peer-message-id: {message_id}]"
matches = []
for line in Path(session).read_text(encoding="utf-8").splitlines():
    if message_id not in line:
        continue
    row = json.loads(line)
    content = row.get("content") if isinstance(row, dict) else None
    lines = content.splitlines() if isinstance(content, str) else []
    if not (row.get("type") == "queue-operation" and row.get("operation") == "enqueue"
            and lines and lines[0].startswith('<cross-session-message')
            and lines[-1] == '</cross-session-message>'):
        continue
    metadata_index = next((index for index, value in enumerate(lines[1:], 1)
                           if value.startswith("[peer-coordination: ") and value.endswith("]")), None)
    if metadata_index is None:
        continue
    try:
        metadata = json.loads(lines[metadata_index].removeprefix("[peer-coordination: ").removesuffix("]"))
    except ValueError:
        continue
    if metadata.get("id") != message_id:
        continue
    if metadata_index == 2:
        if not (lines[1] == marker or lines[1].startswith(marker + " ")):
            continue
    elif metadata_index != 1:
        continue
    matches.append(content)
if len(matches) != 1:
    raise SystemExit("Claude inbound is not one exact enqueue host-wrapped match; retain unknown")
fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, "wb") as saved:
    saved.write(matches[0].encode("utf-8"))
PY
python3 "$PEER_SKILL_ROOT/scripts/peer.py" coord receive "$RECEIVED_FILE" \
  --actor "claude-session:$SESSION_UUID"
)
```

只接受唯一一条 `type=queue-operation` 且 `operation=enqueue` 的记录；wrapper 首行必须是
`<cross-session-message…>`，末行必须是 `</cross-session-message>`。第一正文行必须是该入站自身
ID 的 `[peer-coordination: {...}]`；若宿主额外写入 marker，marker 只能紧邻在 metadata 前一行。
不得在 metadata 前插入任意文本。hint 的完整合法性由 `coord receive` 的既有解析器校验，这里不重复收窄，
以免拒绝协议允许的空格或方括号 reply 地址。用列表而不是集合计数，避免相同内容的多条 enqueue/remove 被去重后伪装成唯一命中。
`splitlines()` 只用于遍历和校验 JSONL 记录；写回的是原始 `content` 字符串字节，不 strip、不重排、不补行尾，并以 `0600` 创建。
零命中、多条冲突、只有 remove、JSON 损坏或找不到精确会话事件时保留 unknown；能从当前会话事件直接确认的，
不要另起历史全量扫描。领取成功后按正文分流处理，动作完成再 `coord finish`；接收成功只证明协调记录被领取，
不证明业务完成或用户授权。

### 从 Antigravity 入站原件接收

Antigravity 经 `agy -p` 收到的信封在 `transcript.jsonl` 的 `USER_INPUT.content` 中会包一层 `<USER_REQUEST>\n...\n</USER_REQUEST>`，经可选收件箱 Hook 注入的信封在 `SYSTEM_MESSAGE.content`（或 `<state-dir>/antigravity-inbox/<uuid>.jsonl` 的 `envelope` 字段）中为原始 `<peer-message>` 字符串。保存原始字节后直接运行 `python3 "$PEER_SKILL_ROOT/scripts/peer.py" coord receive "$RECEIVED_FILE" --actor "antigravity:$ANTIGRAVITY_CONVERSATION_ID"`：`coord receive` 会自动剥离单层 `<USER_REQUEST>` 包装并核对 prepared digest，无需手工删标签。

### 从 DSH 入站原件接收

用 `whoami` 核验本机 `dsh:<id>`。`coord start`、`renew`、`release`、`receive` 与 `status`
接受 `--actor dsh:<id>`，其 ID 必须等于当前 `DSH_SESSION_ID`（未设置时取 `GRU_DSH_SESSION_ID`）。
`status --actor` 核验当前身份，按需要另传 `--participant dsh:<id>` 筛选消息。

执行 `inbox dsh:worker-1 --json`，按精确 `message_id` 提取对应条目的 `envelope`，以 UTF-8
原样写入 `$RECEIVED_FILE`。只取 JSON 字符串的值，保留其首尾空白与换行。然后执行：

```bash
python3 "$PEER_SKILL_ROOT/scripts/peer.py" coord receive "$RECEIVED_FILE" --actor dsh:worker-1
```

按返回的完整性与处理状态决定下一步。确需回信时用 `reply <message-id>`，它会使用原发送方或
发送方声明的 DSH 回信端点。传输接受后，协调板结清原入站记录。用 `inbox --ack` 标记已读时，
另按需要执行 `coord receive`、`reply` 或 `coord finish` 完成协调。

## 覆盖与验收

新装可初始化、重复调用使用同一状态、并发同事项只 reserve 一条、过期请求不引发
回应、不同任务不误杀、陈旧负责人不被接管，分别验收。先在隔离 state-dir 运行
`python3 -m unittest discover -s "$PEER_SKILL_ROOT/tests" -p 'test_*.py'`，
再独立读回安装副本的命令面。
合成检查不替代实际消息量和协调成本的长期观察。

state 模式还须核对跨 event 替代、同版本重复、未知发送、旧读写接口与消息清理后的
版本记忆；用累计通知和真实新阻塞作健康控制，不能只测旧状态被过滤。

分别验收 Codex 独立线程发送与 Claude SendMessage 的本机独立会话发送；保留原生
父子/团队关系及无正文 idle 订阅，不将模型提供的 recipient_kind 当成内部关系证明。
本机未覆盖的宿主、未执行 receive 的接收者、未登记负责人和跨机器调用仍报告覆盖缺口。
不把出站强制检查宣称为整机消息量已下降，也不修改宿主 inbound/Held/用户权限。
基础原则参考 [Idempotent Receiver](https://www.enterpriseintegrationpatterns.com/patterns/messaging/IdempotentReceiver.html)
和 [Message Expiration](https://www.enterpriseintegrationpatterns.com/patterns/messaging/MessageExpiration.html)：
重复投递不重复产生协作动作，时效性请求在处理前判断有效期。
