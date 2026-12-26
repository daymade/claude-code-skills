# kimi-cu macOS 桌面自动化操作法

适用：通过 kimi-cu 驱动 macOS 桌面应用。先读取当前宿主实际加载的工具合同；下列 Electron/webview 配方来自 2026-10-02 的实测，不能替代当前版本的路由、权限或效果验证。

## 动作前绑定目标与权限

由执行 agent 核对本次机器、应用、账号/工作区、窗口、目标对象和用户要求的结果，再从新观察取得节点或坐标。输入前读取目标控件当前值及相关在制状态；未观察到的保持 unknown，只暂停可能覆盖它的动作，不从“本 agent 未输入”推成空白或没有在制工作。当前工具接受 `snapshot_id`、`window_id`、`screenshot_id` 时，使用同次观察提供的值；过期、上下文变化或用户接管后重新观察，不重放旧索引。

默认选择已授权且不抢焦点的后台通道。用户已有的任务授权与宿主运行时许可分别核对：当前宿主要求 `request_foreground` 和精确 human grant 时，长期授权或一句“继续”都不自动生成该 grant。激活、前台 fallback、粘贴、启动或 `AXRaise` 按当前合同判权，不用另一工具、客户端或 agent 绕过明确拒绝。

只按回执确认归因：客户端 `decline` 只证明该次未创建许可；`cancel`、RPC 错误、缺失或畸形结果也不证明用户亲自拒绝、系统/TCC 拒绝或已有许可。没有取得当前有效许可就不执行依赖它的动作。保留被拒对象、来源与范围；一条前台路线受阻不能推出后台读取、当前合同允许的后台输入、其它已授权来源或整个业务任务都不可用。后台输入仍须绑定已授权目标、当前路由与实际效果，不能改名执行被拒的前台动作。动作获准不证明查询能跨账号/工作区覆盖目标；命中后仍核实际身份、目标对象和原任务结果，同名结果不代签身份。继续独立可执行的工作，最终结果未读到时仍记未完成。

先协调已知 agent 占用；观察到用户接管、实际竞争或状态被外部覆盖时停止输入、让出，不恢复旧焦点。缺少占用接口本身不制造新的用户确认要求；宿主的明确拒绝仍须遵守。

## 可靠性分层：先选通道再动手

将旧实测的 `set_value` → 目标应用键盘 → 点击作为候选顺序，按当前控件与工具能力选择，不当作必成功保证：

1. **`set_value`**：原生控件通常走 AXValue，Electron/web 文本可能走后台替换。先读回实际值与表单状态；遮挡下曾成功、返回 `ok:true` 或文本改变，均不保证每个组件触发 onChange 或提交成功。
2. **目标应用键盘**：核对目标窗口和控件焦点，按当前合同后台投递。AX 焦点不等于应用已在前台；焦点存在也不保证按键生效。
3. **点击**：从新快照定位目标。当前工具可能支持指定窗口和不同后台路由；不要沿用“只落 primary”或“被遮挡一定丢失”的旧结论。`ok:true` 只代表工具报告的投递结果，业务效果另行读回。

## 「控件不响应」先核对目标与投递

- 先区分拒绝、未投递、已投递但效果未知和已确认无效果，再核对目标窗口、焦点、遮挡与控件状态。不凭一次无响应判“防自动化”，也不把遮挡直接当作根因或抬窗授权。
- 区分观察字段：`focused` 描述焦点，`occluded` 描述遮挡，实际前台 owner 描述前台归属；它们互不代签。某个角标节点 `enabled:false` 不能证明整个企业或应用切换入口都禁用。
- 截图范围按当前 `get_app_state` 合同和返回窗口身份确认；画面正常不证明点击命中。需要判断窗口前后序时，可只读 Quartz `CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly)` 并按 owner PID 过滤；z-order 只解释窗口顺序，不证明动作效果。
- `osascript activate` 会抬起应用，不能代选应用内目标窗口；不把它当后台恢复或绕过当前宿主判权。

## 窗口与 AX 树恢复

### 技术能力错误与权限拒绝分开处理

后台路由报告 Qt 模态窗口吞掉输入等技术限制时，保存错误原文、工具版本、目标窗口及原动作结果，核实限制适用于该路由还是整个目标。权限判断沿[动作前绑定目标与权限](#动作前绑定目标与权限)执行；已投递但效果未知时，沿[投递后必须验证，再决定重试](#投递后必须验证再决定重试)核原动作，不重建另一套拒绝或重试规则。只有技术限制范围已明确、另一已提供原生通道独立获准且满足本次目标与焦点要求时，才尝试一次最小恢复。

若宿主配置的 CodeAct 报告运行面关闭（如 `runtimeSocket: disabled`），先核对当前安装的 KimiCU MCP 入口。支持 legacy 时，用已安装的 KimiCU 可执行文件启动 `mcp --surface legacy`，依次检查 `initialize`、`tools/list` 和一次获准的最小只读操作。明确的权限拒绝沿[动作前绑定目标与权限](#动作前绑定目标与权限)处理。

若 CodeAct 和 legacy 都握手超时，或工具列表可读但目标应用与独立获准的对照应用都读不出来，停止重复操作窗口。先核对当前宿主的 MCP 连接和工具目录，再只读检查本机 KimiCU 的 launchd/XPC 服务与 runtime socket 的监听状态。服务已恢复、原会话仍报旧连接错误时，从新连接重做最小原动作，把恢复结论限定在实际通过的宿主、应用和动作。

恢复全屏等局部状态时，先核对同机已有获准通道；不因一个后台路由失败就要求用户代操作，或先迁移到另一台尚未就绪的机器。确需升级时用官方升级入口，并分别读回安装版本、实际观察能力与原失败动作；版本更新不能代签问题已解决。

恢复后读回同一应用的真实画面，并核对本次焦点要求。动作前后读取的前台 owner 相同，只证明两个观测点一致，不证明全程无焦点变化；单个窗口的成功也不保证别的窗口可恢复。没有原失败动作和结果证据时，保留未验证，不写“升级已修好”或“后台恢复成功”。

先按当前工具合同重新观察目标窗口；full snapshot 是否改变 primary 跟踪以当前版本为准，不把观察回执当成抬窗成功。

- 旧实测中新窗口曾成为 primary；关闭重开可能恢复 AX，但会改变窗口或任务状态。先核目标、在制工作和可恢复性，仅在本次授权覆盖且不会丢工作时采用。
- 工具支持 `perform_secondary_action` / `AXRaise` 时，仍按其当前前台许可执行；没有有效许可就不抬窗。
- `get_app_state` 只剩 menubar 时，先核窗口目录与当前状态，不直接判 app 失效。重开目标窗口曾恢复 AX；重启 app 会断开 MCP、模拟器或其它 session，不能作为默认恢复。
- System Events 的枚举与尺寸调整属于不同能力；旧实测中调整尺寸可用而窗口枚举不稳定。只在当前接口和任务授权覆盖时使用，调整后重新绑定观察。

### 锁屏态 AX 失效（`-25201`）与无前台接管边界

系统防休眠（如 `Amphetamine`、`caffeinate -i`）阻止的是系统睡眠，不阻止显示屏息屏锁屏。控制台锁屏后，即使 KimiCU 服务与 TCC 权限全部正常，macOS Accessibility 也会返回 `ax_error: -25201` 或 0 个 AX 节点。

- **先判锁屏再决定恢复**：遇到大面积 `-25201` 或 AX 树归零时，先运行只读检查：
  `ioreg -n Root -d1 -a | plutil -extract IOConsoleUsers.0.CGSSessionScreenIsLocked raw -`
  （返回 `true` 即已锁屏；`false` 或键缺失为未锁屏），不要盲目循环重试 AX 或重启目标应用/MCP。
- **锁屏下的无 GUI 替代路径**：若剩余任务只需向**已登录且运行中的浏览器**触发 URL 跳转或文件下载、无需点击 DOM 或填表，可通过 LaunchServices 后台交付（如 `open -g -a "Google Chrome" "<url>"`）——该通道不依赖 Accessibility、不抢前台，锁屏状态下仍可触发已登录浏览器拉取；交付是否完成一律按目标落盘目录与文件格式/解码校验独立读回，不把 `open` 返回 0 当成下载成功。真正依赖 GUI/DOM 交互的步骤在锁屏态下必须暂停，待会话解锁后重新观察再继续。

## 表单/表格填写配方

以下是旧 Electron/webview 的可验证候选；当前页面或合同不匹配时停止套用：

- **加行按钮（“+ Add a Line”类）**：焦点在当前行 value 字段时，曾通过 Tab 到行尾 delete、再 Tab 到加行按钮、Space 激活。聚焦曾让虚拟化塌陷的按钮恢复渲染；每步读回实际焦点与行数。
- 塌陷元素（degenerate frame）的 index 点击可能被拒；可在已有授权内核对键盘焦点，或调整窗口尺寸使其进入渲染区。换方法前仍核原动作结果。
- 多行 TSV 合成粘贴曾未落入 webview 表格；逐字段 `set_value` 后读回，不据此推断当前所有粘贴或表单都不可靠。
- 弹窗滚动参数按当前 schema；报“already at end”而按钮仍塌陷时，保留该容器状态，不直接判全页到底或自动放大窗口。

### macOS 原生 AppKit / SwiftUI 表单与邮件客户端

以下配方来自 macOS 原生表单实测，按当前宿主工具合同和控件状态选用，不得用 `ok:true` 替代消费端读回：

- **`NSSecureTextField` 密码框**：`paste()` 在部分原生密码框会返回 `ok:true` 但静默不写入；改用绑定目标控件的键盘输入（确认焦点落在该密码框），随后用截图核对密文圆点数与预期密码长度一致。
- **`NSNumberFormatter` 数值框与 `NSTableView` 单元格**：仅 `set_value` 或界面显示默认值不代表已提交 Cocoa 底层绑定（例如 Apple Mail SMTP 端口显示 `465` 但未提交导致底层仍连 `port 0`）；应实际键入或粘贴后发 `Tab` / `Return` 提交，再独立读回。对 `NSTableView` 内联编辑单元（如 Apple Mail `Edit Email Addresses…`），`AXConfirm` 会切换编辑态开/关——触发前先核 `focused_element`，仅在未聚焦时调用 `AXConfirm`，避免先 `set_value` 预写后再粘贴导致表委托未感知变更；附着模态 sheet 的父窗 `activateWindow` 若报告聚焦窗口为 sheet `window_id`，说明 sheet 已随父窗抬起，直接按该 sheet `window_id` 继续观察。
- **SwiftUI 模态表与用户接管**：系统设置等 SwiftUI 模态表（如 `Internet Accounts → Details…`）的原生输入框可能拒绝后台公用通道、右对齐文本易偏靶或把点击透传至后方父窗；当目标应用自身提供原生 AppKit 编辑入口（如 Apple Mail `Accounts`）时，优先走原生入口。工具回执或现场观察到用户接管（如 `user_intervened: true`）时立即停手让出，不与用户抢焦点。
- **邮件客户端配置后的消费端验收**：配置完账户后不能仅凭面板显示 `Online` 判完成；在 Apple Mail 中用 **Connection Doctor** 同屏核对 IMAP 与 SMTP 双绿，检查收件同步时避开 Mail Categories 默认停在 `Primary` 造成的假空，改核侧栏未读数与 `All Mail`，改完发件人显示名后实开一封新邮件核对 `From:` 下拉项真实呈现，并在收尾关净临时设置、诊断和撰写窗口。

以上判断与读回由执行 agent 按当前工具合同落实，文档本身不强制拦截。

## 弹窗（授权/确认）SOP

1. 通过当前窗口目录或只读 Quartz 观察定位弹窗；无名、尺寸或 layer 只能提供候选身份。
2. 重新观察该窗口，核对应用、弹窗文字和操作对象；按当前合同取得需要的许可。
3. 从该观察取得节点或坐标后执行，并读回弹窗消失及目标结果。Delete 等动作必须核对准确对象；对象不对时取消，取消本身同样受当前动作合同约束。
4. 在 macOS 原生文件选择弹窗（`NSOpenPanel` / `Cmd+Shift+G` 跳转路径）提交最终确认（`Return` 或点击「打开」）时若工具调用超时，不得假设未生效并盲目重投；先读回弹窗是否已关闭以及宿主应用的任务/传输状态，确认未触发后再按新观察决定下一步（由执行 agent 通过应用状态读回落实，不靠猜状态）。
5. 后台操作 macOS `NSOpenPanel` 选目录时，若未前置窗口下发 `Cmd+Shift+G` 报 `no native open panel is present`，改点弹窗内的 `Where:`（`AXPopUpButton`）加 `AXPress` 跳至目标卷或上级目录，逐级定位目标文件夹后核对 AX 节点中的 `URL: file:///...` 再点 `Open`，全程无需抢前台；对目录行执行 `AXOpen` 返回 `-25205` 不代表未进入目录，先重读 `Where:` 当前值确认所在位置，再决定下一步。
6. 连续上传同一目录的文件时，先读取 `NSOpenPanel` 的 `Where:`。若它记住了上次访问的目标目录，先在 `AXOutline` 中点选目标文件名行，再点击 `Open`，省去重复的 `Cmd+Shift+G` 跳转。每次 `js` 调用最多处理 2 个文件，为 45 秒内核上限留出余量。

## 大 AX 树：落盘解析与分页过期

- 调用 `app.getState({ mode: 'ax' })` 时省略 `include_screenshot`，该字段会被参数校验拒绝。需要截图时，按当前 SDK 合同使用独立的截图观察。
- 输出超限自动落盘时，先看实际结构，再用 python/jq 有界解析 `tree_text` 等返回字段，不把 limit 拉满硬读，也不把截断树当完整页面。
- 当前合同若把 AX 分页保存为固定树，使用同一 `snapshot_id` 和返回的 `next_offset` 读该树；`has_more` 只描述保存节点，不保证应用 AX 全量。保存页不会替后续动作刷新现场。
- 遇到 stale、过期或替换快照时重新捕获；需要更旧聊天内容则先按已授权方式滚动，再取新观察。旧无限流页面曾需 `disable_diff:true` 重捕获，不能把当时现象推广为所有分页都会随 DOM 变化失效。

## 投递后必须验证，再决定重试

每个关键动作后，用绑定同一目标的 AX 或真实渲染读回检查状态；有持久业务结果时再查对应文件、事件或接收端。`verify_after` 若只做 AX 后置检查，就不能证明像素变化或最终业务结果。`ok:true`、`verified:true`、焦点、截图和按钮启用分别只支持其实际检查范围；`verified:false`、`effect:unverifiable`、缺失或空验证字段保留效果未知，不能直接当“确定没写入”。

涉及磁盘或配置变更时，从 `kimi-cu` JavaScript 沙箱外的宿主 shell 独立读回。沙箱内用 `fs.readFileSync` 读取用户主目录下受保护的配置文件可能返回 `EPERM`，此时文件状态仍待验证。

重试或换通道前，先指出新增的成功前提及其证据，例如新快照、已确认修复的连接、明确未投递后的目标修正，或当前合同接受的新许可。用户催继续、重复次数或换工具名称本身不是条件变化。已投递但效果未知时先查原动作，不重复可能已发生的发送、提交或删除；安全 unknown 不因想推进就放松。已明确拒绝的路线停止原样循环申请，按其具体恢复条件处理；可继续不依赖该路线的获准工作。

### Ghostty 终端的 AX 与滚动读回

以下配方来自已授权的 Ghostty 实测。先读取当前工具合同，并先排除[锁屏态 AX 失效](#锁屏态-ax-失效-25201与无前台接管边界)；它们不把某个版本的返回形状提升为永久接口保证。

1. **普通 AX 观察为空**：窗口实际可见且未锁屏时，可按当前合同改用 `view:'interactive'` 获取完整交互节点；当前合同禁止与分页参数组合时，不要同时传 `offset`、`limit` 或 `snapshot_id`。仍为空则保留 unknown，不据此前进或推断标签已关闭。

   ```javascript
   const state = await app.getState({
     mode: 'ax',
     view: 'interactive',
     emit: false
   });
   const selected = (state.nodes || [])
     .filter(n => n.role === 'AXRadioButton')
     .find(n => n.value === 'true');
   ```

2. **标签选中值类型**：本例 Ghostty 的 `AXRadioButton.value` 是字符串 `'true'`，因此用 `value === 'true'` 比较，不用布尔真值判断；先检查当前返回类型，避免把字符串 `'false'` 也当成真值。
3. **滚动错误回执**：`no scroll movement / already at end` 只作为该后端调用的结果，不能直接当成“已确认没有移动”。每次只执行一次滚动，随后用新的 `app.getState` 或截图独立比较滚动前后正文、选中标签与输入区，再决定是否重试。动作调用附带的截图可能先于动作，不能替代动作后的新观察。
4. **窗口句柄失效**：`stale_window` 时通过当前 SDK 的窗口目录接口（本例为 `listWindows()`）重新取得窗口，再做新观察并绑定 `snapshot_id` / `window_id`，不重放旧点击。若选中标签已变化或观察到用户接管，停止输入并让出。
5. **多 Tab 批量遍历防 1 MiB 溢出**：在单次 `js` 调用中循环读取多标签终端窗口（如 20+ Tab）时，`app.getState({ mode: 'ax' })` 默认 `emit: true` 会将每个 Tab 的完整滚动缓冲 diff 持续打印到 stdout，遍历 2–4 个 Tab 即触发 `Error: execution output exceeds 1 MiB` 中断。批量巡检须显式传 `{ mode: 'ax', emit: false }` 并在循环内复用最新 `state`（每个 Tab 仅 1 次 `getState`），仅从内存 `state.nodes` 提取有界摘要输出，结束后切回原活跃 Tab。
6. **重复读同一窗口的 diff 占位串与 `document_text` 截断**：连续观察同一窗口时若需要每次都拿到完整正文，传 `{ mode: 'ax', emit: false, disable_diff: true }`。不传 `disable_diff: true` 且 AX 树未变时，`tree_text` 只返回 `"There has been no change in the accessibility tree."` 占位串而非正文；参数名是 `disable_diff`，传 `diff: false` 会被参数校验拒绝（`unknown field(s)`）。另外 `document_text` 本身有约 10 万字符上限（实测 `len === 100001`、末尾为 `…`）；若再经外层 AX 脚本读取（其可能对 `AXValue` 自行 `prefix(N)` 截断），拿到的字符串会更短。长会话（如大滚动缓冲的 `agy`）里 `doc.slice(-N)` 取到的是**截断前缀的末尾**而非屏幕底部，不能据此验收底部 composer；底部输入行与状态栏改用下节的窗口像素截图验收。
7. **后台快切时 `AXRadioButton` 选中态滞后与精确绑定**：连续后台切换标签时，`AXRadioButton` 的 `value === 'true'` 可能滞后于实际前台标签，造成「按键已投递，但读回选中项仍是上一个标签」的假错位。需要按指定标签精确验收或精确切回时，优先用 Ghostty 原生窗口结构接口：`ghostty_windows.select_tab(tab_id, expected_window_id=window_id)` 后立刻以 `capture_window_structure()` 独立读回，核对 `windows[].tabs[]` 中目标 `tab_id` 的 `selected is True` 且其 `terminals[].tty` 等于目标会话 TTY；不以标签全名相等作为返回判据（Claude 标签标题中的 `◐/◑/✳` 旋转符与状态后缀会随运行变化），只比对稳定的 `title_override` 前缀。

### 批量清理邮件

按用户最新要求核对账号、发件来源、未读状态和获准操作。范围收窄后，从新观察重建选择。需要保留邮件时，按授权选择可恢复的操作。处理后在原邮件客户端用同一范围独立读回剩余匹配项。客户端未显示完整结果时，仅报告已核范围。

### 原生标签页的顺序验收

当前应用把标签暴露为 `AXRadioButton`、且读回包含当前正文时，可减少每次验收的观察载荷：

1. 读取应用当前实际键绑定，用 `press_key` 后台投递并显式 `activate:false`；不要以“没有调用 activate”代替不提前台的效果核对。若某条 AX 路径被观察到提前台，停止该路径并重新选择已授权通道。
2. 每次只前进一步，随后独立调用 `get_app_state`。可试 `mode=ax, ax_filter=AXRadioButton`；只有实际响应同时含目标标签的 `Value:true` 和当前 `document_text` 时，才把这次响应同时用于选中态与正文验收，否则重新取得完整或有界的有效观察。
3. 给每个目标单独记录 `ready / loading / missing / unreadable`；标签索引和标题不是稳定身份。标签消失或顺序变化时重新观察并对账，不把相邻标签记成已验收，也不把 missing 归因为崩溃。
4. 每次读回都证明选中项前进时，重复使用同一个下一标签键是有意的顺序遍历，不是盲重试；读回不变或无新证据时停止该输入路径。不要轮换等价快捷键来规避重复动作提醒。
5. **底部 composer 的像素兜底与被遮挡窗口截图**：当 `document_text` 被截断（见上节第 6 条）或读不到底部输入区时，用窗口像素截图验收。后台 `activate:false` 场景下目标窗口常被其他前台应用遮挡，`screencapture -x -R x,y,w,h` 截的是屏幕坐标处当前最上层应用的像素（会把遮挡它的前台窗口拍下来）；必须改用 `screencapture -x -o -l <CGWindowID>` 按窗口号截图——被遮挡的窗口也能截出自身画面，再用图像读回确认目标标签高亮、历史对话、底部 `>` / `›` 输入行及状态栏同时在场。
6. **三套窗口 ID 命名空间不可混用**：kimi-cu 的 `window_id`（`app.listWindows()` / `getState({ window_id })` 使用的整数）、Ghostty AppleScript 字典的 `window.id` / `tab_id`（形如 `tab-group-...` / `tab-...` 的字符串），以及 `screencapture -l` 消费的 `CGWindowID`（整数）是三套不同标识；把 kimi-cu 的 `window_id` 当 `CGWindowID` 传给 AX 窗口脚本会出现 `matches: 0` 或匹配错窗口。`CGWindowID` 通过 `CGWindowListCopyWindowInfo` 或 AX 元素上的 `_AXUIElementGetWindow` 取得；注意 macOS AppKit 标签组下**每个标签各自对应一个原生 NSWindow 与 `CGWindowID`**（不是全窗口组共用一个号），需按当次读回的确切标签标题（`kAXTitleAttribute`）唯一匹配到目标标签对应的 `CGWindowID` 再截图，并与该标签 `tab_id` / TTY 交叉核对。

这里的加速是减少每页观察载荷；仍需逐页验证，不把顺序操作称作一次批处理。

复用历史成功时，同时比较工具/版本、账号与目标身份、授权模式、窗口状态和当时实际结果。旧 CUA 的成功可以提供目标身份或结果判据，不能证明当前 Kimi 后台可执行；从当前观察重新绑定方法与动作，不重放旧坐标或索引。只有正确目标上的实际结果才能关闭本轮验收。

**可选的本地防护**：宿主已有重复动作 hook 时，核实其实际注册、当前调用封装是否进入判定及执行读回，再作为辅助提醒。源码、自测和配置存在不证明实际宿主已覆盖；本 Skill 不安装 hook，也不保证自动拦截。以上判断由执行 agent 按当前合同和读回落实，文档本身不强制执行。
