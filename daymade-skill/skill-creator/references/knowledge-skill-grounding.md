# Knowledge-Skill Grounding — 事实锚定与发布前验收

适用对象:**知识型 skill**——内容主体是"关于某外部系统的事实"(API 端点/参数/字段、平台行为、CLI 用法、计费规则)的 skill。这类 skill 的核心价值就是事实准确;一条错误契约会让使用者在第一步就撞墙,并让他们怀疑整个 skill(乃至自己的 key/网络)。

本文是 SKILL.md 两大纪律之一 "Verify before you write" 的**操作化**:那条纪律说"每条技术断言必须 trace 到执行观察",本文回答"具体怎么做、按什么优先级、发布前怎么验收"。

非知识型 Skill 改动涉及代码或操作流程时,也用 §3–4 做文档同步;其余事实锚定步骤只用于本次实际写到的外部契约。

## 1. 权威源阶梯(写每条契约前先问:我抄的是哪一级?)

从高到低,能用高的绝不用低的:

| 级别 | 源 | 为什么 |
|---|---|---|
| L1 | **实际运行观察**(成功请求/响应、抓包、可复现实验产物) | 它是"实际发生过"的直接证据,连参数大小写、字段嵌套层级都可核对 |
| L2 | **机器可读规范**(OpenAPI/JSON Schema/proto,从服务方拉取) | 全量、含 required/枚举值;一次拉取可对账全部端点 |
| L3 | **调用该 API 的生产代码**(经过真实运行的) | 代码不会说谎,但只覆盖它用到的端点 |
| L4 | **官方文档/网页** | 可能过时或与实现不符 |
| L5 | **记忆/对话转写** | 禁止直接落稿;必须升级到 L1-L3 验证,或显式标注 `未验证——凭记忆` |

操作规则:
- **写端点/参数/字段名时,从 L1/L2 复制粘贴,不要手打**——转写就是错误注入点(单复数、下划线、家族前缀都是这么错的)。
- **OpenAPI 规范值得专门拉一次**:`curl <base>/openapi.json` 之类通常成本很低,拿到后可以对账文档里**每一个** method/路径/required 参数/枚举值。不要只抽查你记得最清楚的那一条。
- **同名概念跨域要逐个验证**:相邻平台/版本里的类似字段(如 `created_at` vs `createdAt`)和同名端点最容易凭印象混写。写到"平台 A 和平台 B 都有 X"时,两边各找一条独立证据。

## 2. 证据边界标注(防"实证"被过度概括)

写"已实证/verified"时,**注明实证了什么、没实证什么**。例如,一级端点的成功调用不能证明同一家族的嵌套端点使用相同参数;"X 家族实证过"≠"X 家族每个端点都实证过"。

写法示例:
- 好:`参数名 resource_ids(复数;<verified-date> 在单条端点实测;批量端点未验证)`
- 坏:`参数用 resource_ids(已实证)` ——哪个端点?什么时候?单条还是批量?

**证据来源分级(live / replay / synthetic,分开报告,不许互相冒称)**:

| 级 | 是什么 | 能证明 | 不能证明 |
|---|---|---|---|
| live | 真实链路原始跑通(真账号/真端点;付费链路要真付费) | 这条输入在这条链路真实成功过 | 任意输入必成功、人工级质量 |
| replay | 已验证产物在新代码路径上重放 | 新路径没改写/截断原产物 | 新路径能重新拿到该产物 |
| synthetic | 合成夹具/模拟或录制的响应 | 契约形状与解析正确 | 真实服务行为 |

"N 项合成测试 + SDK 模拟契约检查 + M 份原稿重放"与"两条真实全链路"是不同强度的证据——合并计数就是夸大。按阶段写"能证明 / 不能证明"双列,并在末尾单列**仍未验证**清单;策略与事实分开(实测用过的参数策略不是服务方的永久限制)。

历史成功的网络流程还要从原始客户端、抓包或成功证据保留实际请求指纹:HTTP method、path、query 与 body 的分界、认证头和空正文等约束。不得用相邻接口或库默认值替换该次事实,也不得让一个 endpoint 的特例改写其他调用的既定方法。

mock 只能证明传参。改动网络 transport 或请求形状时,用真实 transport 对 loopback HTTP server 做窄回归,读取服务端实际收到的 method、path/query、认证头和 body;先让旧错误实现变红,再确认修复后变绿。该 synthetic 证据仍不证明真实服务行为或补丁状态。

## 3. 首个候选冻结前:文档与示例对齐

执行者在首次编辑前,把直接受影响的流程、代码、配置、文档列入已有计划,
逐份判定 `update` 或按项目治理 `archive/retire`,并指认各事实的权威来源。
代码行为、运行结果或明确配置与说明冲突时先裁决实现,再更新说明。
这不是另一份永久台账:只检查本次会改变的路径,不为找冗余打开无关文件。

在提交首个供独立审阅的候选前,执行者用起始不可变 ref 的
`git diff <base-ref> -- <直接影响的文件...>` 核对这些决定已经落到同一份候选,
并按 §4 检索改动事实。读者能从正文或权威明细算出的计数、汇总状态和目录复述
删除,不改成引用脚手架;其他已有权威定义的事实改为直接入口。frontmatter、
帮助文字、示例、注释、表格和 metadata 同样受检。路过要改的文件时顺手清理
同类存量冗余,但不扩大扫描范围。CLAUDE.md 只留稳定触发、关键步骤和文档入口。

沿用 [编辑步骤](../SKILL.md#step-4-edit-the-skill) 的 `reference_net.sh` 检查新增的散文指针,运行 `quick_validate`
并检查本仓已有相关校验;它们能检测引用或结构,不能证明 SSOT 选对、事实准确
或派生值已清完,后者仍由执行者逐项对照实际权威源。不要把绿灯当内容审核。
后续候选只有改动、失败或未解决疑点才重复相关验证;未变的代码与样例复用结果。

### Interpret validation warnings

Run `quick_validate` from this Skill's locked project. Preserve its default text
output for interactive checks; request JSON when an execution plan must read the
result without treating a successful exit as a clean diagnostic report:

```bash
uv run --frozen python -m scripts.quick_validate "<absolute-skill-directory>" \
  --audience public --format json
```

The existing validity decision still owns exit 0/1. JSON reports `valid`, the
original `message`, advisory `warnings`, and full captured `diagnostics` separately.
Private portability notes remain diagnostics rather than public warnings. Parser
or missing-runtime failures can exit before JSON exists; inspect stderr and retain
an unknown result instead of inventing `valid=false` or an empty warning list.

For each warning, the executor identifies the actual consumer and defining root
before deciding its disposition. A bundled reference resolves inside the distributed
Skill; a repository CI registry belongs to the maintainer repository; an external
source requires its own source check. When prose presents a repository file as a
bundled path, point to its actual owner instead of copying it into the package or
weakening the validator. Record unresolved or deliberately retained cases with
their scope. Warnings do not create a universal zero-warning publication requirement.

Replay the affected old input and its repaired form with the same validator:
the old input must still emit the intended warning, and the repaired form must
resolve it for the actual consumer. Both may legitimately be structurally valid
and exit 0. That comparison establishes the warning's disposition, not document
truth, complete test execution, publication or installation. Check affected
project-entry navigation with `docs-cleaner`'s delivery-entry replay; keep the
link-checking procedure with that owner.

**skill 文档里每一条可执行示例,发布前至少真跑一次**(或明确标注为什么跑不了)。这比 eval 便宜一个数量级,却能抓住最伤人的错误——一条看似合理的参数示例可能在第一次真实调用时就被 schema 拒绝,即使它此前在多份文档里互相"印证"。

- 付费 API 的冒烟成本可控:挑每类端点最便宜的一次真调;免费端点(余额/health)全跑。记录调用次数和实际费用,但不要把私人账单数据写进公开 skill。
- **`--help`/docstring 里的示例也算文档**:修文档时最容易漏的就是脚本内嵌示例(见 §4)。
- 跑不了的(需要特定环境/危险操作)在示例旁标注前置条件,别让使用者当成"复制即用"。

## 4. 改动事实的定向检索(不只 .md)

事实的副本可能藏在 Markdown、**脚本 docstring**、**`--help`/argparse epilog**、
代码注释及 metadata。只改 `.md` 会让用户从脚本帮助入口继续执行过时步骤。

针对本次变化的契约、命令、路径或环境变量,用 `rg -n` 在所属 Skill 的直接
影响文件与其调用/说明入口检索旧写法和新权威键,命中后读上下文而非机械替换。
改完用相同边界确认没有冲突;明确保留的兼容分支或反例要可辨认。
若新事实推翻本轮较早的写入,把那些已写文件纳入同一次定向核对。

## 5. 受众环境声明与自包含验收

创建时就写下(并在打包前逐条验收):

1. **谁用**:工程师还是非工程师?后者需要:一键诊断脚本、明确的"照抄可用"命令、错误信息里带下一步动作。
2. **什么机器**:如果受众可能用 Windows(非工程师大概率是),逐条检查 bash-only 语法——见 §6。
3. **有什么依赖**:声明"零依赖(标准库)"就要真零依赖;声明"需要 X"就在上手第一步给安装/检查命令。
4. **配置怎么给**:凭据类配置优先 `.env` 文件方案(放脚本旁一行搞定,免记 shell 语法,天然跨 OS),其次才是环境变量双语法。
5. **视角一致**:skill 的读者是使用者本人——统一用"你",不要出现"给某某配 key""她问的时候"这类作者视角残留(蒸馏自真实对话的 skill 最容易带进来)。
6. **环境专属内容隔离**:绑定某个仓库/内网环境的内容,集中到一个明确标注适用范围的 reference,主文档只留指针;别让外部使用者读到一半发现命令全跑不了。

## 6. Windows 兼容速查(受众含 Windows 时逐条过)

| 陷阱 | 症状 | 修法 |
|---|---|---|
| Python `print` 含 emoji/中文,stdout 被管道/重定向 | 中文 Windows(cp936)下 `UnicodeEncodeError` 崩溃——常在操作已经成功后崩,被误读为操作失败 | 脚本入口 `sys.stdout/stderr.reconfigure(encoding="utf-8", errors="replace")`(PEP 528 只保护 console 直连,不保护管道) |
| `export FOO=...` | PowerShell/cmd 直接报错,第一行就卡死 | 双语法(`$env:FOO=...`)或推荐 `.env` 文件方案 |
| `python3` 命令 | Windows 官方安装器只装 `python`/`py`;Store alias 还会弹商店 | 文档标注"Windows 用 `python`" |
| 单引号包 JSON `-j '{...}'` | cmd/PowerShell 引号规则不同,JSON 被拆散 | CLI 支持 `-j @file.json` 从文件读,文档给 Windows 替代写法 |
| 行尾 `\` 续行 | PowerShell/cmd 不认,整块复制变两条断命令 | 示例旁标注,或 Windows 版合成一行 |
| shell 变量 `$VAR`(如 curl 示例) | PowerShell 展开为空串、cmd 原样字面传出→静默错误结果(比语法报错更险) | curl 兜底段标注"仅 macOS/Linux" |
| 双引号字符串里的 Windows 用户目录 | `\U` 被解释为 Unicode escape 并触发 SyntaxError | Python 示例用 `r""` 原始字符串或 `%USERPROFILE%` |

## 7. Guards carry the discipline(纪律内建为工具默认行为)

SKILL.md 的分工原则是"scripts carry the execution, docs carry the understanding";对涉及**计费/不可逆操作**的 skill 再加一层:**把纪律做成工具的默认行为,而不是文档里的叮嘱**。前置条件无法确认就 fail-closed;失败结果不能被持久化成成功状态;每次状态变更都留下可审计记录。判据:war story 里每条"教训",问一句"能不能变成 guard 的默认行为?"能变的就别只写在文档里。

## 8. 发布前多角度审核菜单(大型知识 skill 用)

单一 review 视角抓不全;diff-scope review 抓不到"没改过的行"里的存量错误。对内容量大、要外发的知识型 skill,按领域挑 finder 角度做一轮全量审核(每条 finding 要求可证伪锚点:file:line + 原文摘录 + 复现步骤;再独立对抗验证):

| 角度 | 抓什么 |
|---|---|
| api-contract | 每条端点/method/参数/字段 vs L1/L2 权威源逐条对账 |
| standalone-acceptance | 模拟目标受众在干净机器上照文档逐条走,找"文档说能做但做不到" |
| 平台兼容(如 windows-compat) | §6 的清单 + 编码/路径/shell 语法 |
| money-safety | 一切可能不知情多花钱的路径(重试风暴/缓存空洞/翻页无上限/计费语义) |
| doc-consistency | 交叉引用断链、同一事实多处表述矛盾、重构后的旧语境残留 |
| package-audit | 包内容 vs 源目录 diff、是否发了旧代码(mtime)、垃圾文件、secret 残留 |
| script-deep | 并发竞态、损坏输入容错、相对路径 cwd 敏感、exit code 语义 |

修复后**重放同一批 finding 做修复复核**(缓存机制下只重跑未完成的验证):已修的会因锚点消失被判"不存在",仍被坐实的就是漏网之鱼。

## 9. 验证器自身要被证伪测试

"检查器绿灯"只在检查器本身正确时有意义。事故案例:安全扫描的完整性标记(content hash)因为一个路径判断 bug,长期在哈希**零字节**——标记看起来存在、格式正确、扫描全绿,但它从未真正锚定过任何内容,改内容也不会被发现。直到有人问"这个哈希是什么的哈希",才发现它等于空字符串的 SHA-256。

规则:每个验证器/扫描器要有**已知坏样本测试**——构造一个"必须被抓住"的输入(含假 secret 的文件、被篡改的内容、坏 frontmatter),断言检查器真的报警。skill-creator 自带 `scripts/selftest_validators.py` 做这件事;你给自己的 skill 写校验脚本时,同样配一个最小自测。
