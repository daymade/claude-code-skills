#!/usr/bin/env python3
"""Claude/Codex hooks for the Prior Work Retrieval receipt contract.

The hook makes the cheap, mechanical decision only: is this prompt/action a
substantial production attempt, and is the current prompt's receipt present?
The Skill and human/agent judgment decide which prior work is actually useful.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import stat
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import prior_work

RECEIPT_MAX_AGE_SECONDS = 24 * 60 * 60
# Strong signals name prior work outright ("我们之前…", "复用", "reuse"). They
# arm the gate on their own.
PRIOR_WORK_STRONG_SIGNAL = re.compile(
    r"(?:我们之前|之前做过|之前(?:用|跑|做|配|装|搭|建|写)|"
    # 裸「以前」不再独立武装（2026-09-13 审计实证：「和以前的那些 agent browser
    # 有什么区别」是对比句式，被「以前」一词武装）。「以前」须带工作名词或
    # 做事形态才算检索请求；真召回「我们以前是怎么做的」经 做的 命中。
    r"以前[^\n，,。；;]{0,8}"
    r"(?:代码|脚本|方案|框架|配置|文档|流程|做法|做的|做过|工具|库|接口|命令|"
    r"模板|仓库|分支|模块|服务|规则|SOP)|"
    # Bare 已有/现有/既有 used to arm ordinary references to the current
    # checkout ("现有测试或 README 如果冲突才同步"). Existing work must name a
    # reusable asset; current tests/files/behavior are not a history request.
    r"(?:已有|既有)(?:\s*的)?\s*"
    r"(?:(?:[一二两三四五六七八九十百千万0-9]+|好?几|多|若干)\s*)?"
    r"(?:个|套|份|条|版|组|批|项|段)?\s*"
    r"(?:代码|脚本|方案|资产|成果|SOP|流程|做法|工具|模板|系统)|"
    r"历史经验|历史决策|以前的代码|已有代码|"
    # 成功的经验 — the 的 particle broke the literal 成功经验.（2026-09-13 收窄而
    # 不是删除：该词同时是纠偏话术高频词「记得/保证你成功的经验」（语义=记住
    # 本次，非检索已有），系统性误触发 4 个 session；疑问形「成功的经验又是
    # 什么」是真召回。指令形由 IMPERATIVE_REMEMBER 剔除，见下。）
    r"成功(?:的)?经验|"
    # 不希望你重新造轮子 — the literal 不要重新/不要重造/别重复 missed every
    # natural phrasing of the same ask.
    r"(?:别|不要|不想|不希望)(?:你)?\s*(?:重复|重新|重造|再造)|"
    r"复用|重用|沿用|类似的问题|类似问题|当时用的|"
    r"什么来着|叫什么来着|哪个来着|用的是?哪个|"
    r"项目最近进展|会议逐字稿|微信记录|prior work|previous work|existing code(?:base)?s?\b|"
    r"reuse|did this before|"
    # `history` only counts with a carrier in front of it. Bare `history`
    # matched `git history`, `browser history`, and this repo's own
    # read-claude-code-history skill name.
    r"(?:chat|conversation|session|work|project|prior|previous)\s+history)",
    re.IGNORECASE,
)
# Weak signals are hedge/recall phrasing ("好像是", "上次", "记不清"). They are
# the skill's core recall use-case but fire on ordinary speech too, so each
# needs a concrete work noun nearby before it arms anything.
PRIOR_WORK_WEAK_SIGNAL = re.compile(
    r"(?:上次|我记得是|好像是|记不清)",
    re.IGNORECASE,
)
_WORK_NOUN_INNER = (
    r"(?:代码|脚本|方案|框架|配置|文档|流程|做法|工具|库|项目|接口|命令|模板|"
    r"仓库|分支|函数|模块|服务|规则|SOP|skill|agent|prompt|hook|schema)"
)
WORK_NOUN = re.compile(_WORK_NOUN_INNER, re.IGNORECASE)
# The weak tier needs the noun to point AWAY from the current object. 这个脚本
# is the script in front of us ("这个脚本好像是死循环" is a bug report); 那个/某个/
# 哪个 script is one being recalled. Distal and indefinite determiners are the
# grammatical marker for that, so the weak tier keys on them rather than on the
# bare noun.
DISTAL_WORK_NOUN = re.compile(
    r"(?:那|某|哪)(?:[一二三四五六七八九十]+)?[个种份条次回台款道位家份套版]?\s*"
    + _WORK_NOUN_INNER,
    re.IGNORECASE,
)
# Not the user talking: Claude Code's own internal templates (safety
# classifier, suggestion generator), sub-agent role prompts, and pasted
# transcript fragments all arrive through UserPromptSubmit and each opened
# its own gated session.
NON_USER_PROMPT = re.compile(
    r"\A\s*(?:"
    r"You are (?:a|an|the)\b"
    r"|hook_prompt\s*[:=]"
    r"|<hook_prompt\b"
    r"|<codex_delegation\b"
    r"|\[peer-coordination:"
    # Headless orchestrator executor and review-feedback envelopes.
    r"|\[[A-Z][A-Z0-9_-]*-ORCHESTRATOR (?:EXECUTOR CONTRACT\]"
    r"|REVIEW FEEDBACK / FOLLOW-UP[ \t]+\|[ \t]+run=[^\s\]|]+[ \t]+worker=[^\s\]|]+\])"
    r"[ \t]*(?=\r?$)"
    r"|#\s*Overview\s*$"
    # Harness-generated envelopes, not typed by anyone: <agent-message …>,
    # <task-notification …> (a background workflow finishing reaches the same
    # handler), <system-reminder …>.
    r"|<[a-z][a-z0-9-]*-(?:message|notification|reminder)\b"
    r"|⏺\s"
    # Another hook's block message echoed back as a prompt:
    # "• UserPromptSubmit (blocked) says: …". This hook's own guidance is
    # already excluded by HOOK_GUIDANCE_MARKER; every other hook's was not.
    r"|•\s*\w+\s*\(blocked\)\s+says:"
    r")",
    re.IGNORECASE | re.MULTILINE,
)
# "不要复用 X" is a decision against reuse, not a request to retrieve it.
# Excised before signal matching so a same-sentence genuine ask still counts.
# Deliberately excludes 重复造轮子/重造/重新造, which ask FOR reuse.
NEGATED_PRIOR_SIGNAL = re.compile(
    r"(?:不要|不用|无需|不需要|不必|别|勿)\s*(?:再\s*)?(?:去\s*)?"
    r"(?:复用|重用|沿用|参考(?:以前|之前|历史|已有))[^\n，,。；;]{0,60}"
    r"|(?:不要|不用|无需|不需要|不必|别|勿)\s*(?:再\s*)?(?:用|看|查|翻)\s*"
    r"(?:以前|之前|历史|旧)(?:的)?"
    # A declarative clause may deny having an asset needing reuse. Strip only
    # its negative verb span, not its object or a later positive reuse request.
    # Admit only bare original/material declarations ending the prompt or
    # followed by the bounded delivery controls below. Unknown continuations
    # stay scannable, including adjacent verification/uncertainty clauses.
    r"|(?:\A|(?<=[\n，,。；;：:]))[ \t]*(?:当前|现在|本次)?[ \t]*"
    r"没有[ \t]*需要[ \t]*(?:复用|重用|沿用)"
    r"(?=(?:的)?(?:本地)?(?:原件|材料)[ \t]*(?:$|[\n。；;][ \t]*"
    r"(?:$|(?:请给出你将执行的原视频下载命令|只解释当前文件|只读当前文件)"
    r"[ \t]*(?:$|[\n。；;]))))"
    r"|(?:don't|do not|no need to|stop)\s+(?:reuse|reusing|referencing)"
    r"[^\n,.!?;]{0,60}",
    re.IGNORECASE,
)
# "这些 Skill 也是很久之前写的" dates something to argue it is stale — the
# opposite of asking to go find it. Excised like a negation.
STALE_AGE_IDIOM = re.compile(r"(?:很久|太久|好久|老早|早就)\s*(?:以前|之前)")
# 「记得/保证/记住…成功的经验」是让对方**记住本次**的纠偏话术，不是检索已有
# 工作的请求（2026-09-13 审计：4 个 session 被它武装后，只读动作/peer 消息接连
# 被拦）。疑问形「成功的经验又是什么」不在此模式内，仍武装。
IMPERATIVE_REMEMBER = re.compile(
    r"(?:记得|记住|保证|别忘了?|沉淀|记录)[^\n，,。；;]{0,12}成功(?:的)?经验"
)
# "no-reuse"/"no_reuse_reason" 是回执字段名与运维文本里的 ASCII token，
# 不是检索请求。2026-09-29 实证：值守循环的 tick 文本带它（"no-reuse：
# 值守零生产"），每个 tick 武装一次闸门。只带左词边界（"casino reuse"
# 不命中）；右边界不能要——字段名是 no_reuse_reason，下划线是词字符。
# ⚠️ 中文「可复用/可重用」曾在此列，同日独立审阅复现其代价后移除：
# 定语形真召回（"有可复用的现成方案吗"、"哪里能找到可复用的实现"）会被
# 整段剔除后漏武装。属性陈述与召回请求在中文里共形，分不开就不豁免——
# 写值守/运维文本的人自己避开「复用」二字（这是已知残留，不是已修问题）。
NO_REUSE_TOKEN = re.compile(r"\bno[-_ ]?reuse", re.IGNORECASE)
# 「我们这个对话最开始是想要干什么来着」/「我们的主线任务是什么来着」ask what the
# CURRENT session is about. The answer is the conversation already in front of the
# executor: no carrier to search, no candidate to verify, and no artifact produced —
# so the gate can only add friction, and a gate that misfires on healthy input is
# how an operator learns to bypass it reflexively.
#
# This is the same distinction the weak tier already draws with 这个脚本 (the script
# in front of you) vs 那个脚本 (one being recalled), but 什么来着 sits in the strong
# tier and so arms with no distal requirement. Demoting it to the weak tier is the
# wrong fix: 「上次做的方案叫什么来着？」 is a genuine recall and carries no distal
# determiner, so it would stop arming. Excising the proximal construct instead
# leaves every distal phrasing untouched.
#
# The excised span MUST include the recall idiom itself — excising only 这个对话
# leaves 什么来着 behind and the strong tier still matches it.
CURRENT_SESSION_RECALL = re.compile(
    r"(?:这个|这次|本次|当前|我们这)\s*(?:对话|会话|session)[^\n。；;，,]{0,30}"
    r"(?:什么来着|想(?:要)?干什么|要干什么|是要做什么)"
    r"|(?:主线|当前|本次)\s*(?:任务|目标)\s*(?:是)?\s*什么来着",
    re.IGNORECASE,
)
# Continuing the current executor is not a request to retrieve prior work.
# Match the complete coordinated execution-object list. A prefix match would
# remove the governing 沿用 from a list that also names a historical artifact.
_CURRENT_EXECUTION_OBJECT = (
    r"(?:child(?![A-Za-z0-9_])|(?:子|原生)?会话|session(?![A-Za-z0-9_])|"
    r"(?:独立)?工作目录|目录|cwd(?![A-Za-z0-9_])|"
    r"(?:read[- ]only|只读)\s*(?:范围|限制)|执行(?:身份|对象|范围))"
)
CURRENT_EXECUTION_CONTINUITY = re.compile(
    r"沿用[ \t]*(?:当前|本次)(?:的)?[ \t]*" + _CURRENT_EXECUTION_OBJECT
    + r"(?:[ \t]*(?:、|，|,|和|与|以及|及)[ \t]*"
    r"(?:(?:当前|本次)(?:的)?[ \t]*)?" + _CURRENT_EXECUTION_OBJECT + r")*"
    # A comma may begin a separate execution restriction, but an unknown
    # continuation stays scannable. Do not guess whether a following noun is
    # another object governed by 沿用 or an independent historical reference.
    r"(?=[ \t]*(?:$|[\n。；;!?？！]|[，,][ \t]*"
    r"(?:不|不要|禁止)(?:接管|重放|切换|修改|写入|扩大)))",
    re.IGNORECASE,
)
# A timestamped limit for this execution is an execution parameter, not an
# asset lookup. Keep unknown continuations and coordinated artifacts visible.
CURRENT_EXECUTION_DEADLINE = re.compile(
    r"(?:\A|(?<=[\n。；;]))[ \t]*(?:本批|本次|当前)(?:任务|执行)?[ \t]*"
    r"沿用[ \t]*(?:(?:原始|当前|本次)(?:的)?[ \t]*)?"
    r"(?:准备(?:至|到)验收)?(?:截止(?:时间)?|deadline)[ \t]*[:：]?[ \t]*"
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:Z|[+-][0-9]{2}:[0-9]{2})"
    r"(?=[ \t]*(?:$|[\n。；;]|[，,][ \t]*(?:"
    r"不是(?:用户)?(?:业务)?deadline(?=[ \t]*(?:$|[\n，,。；;]))|"
    r"(?:不能|不得|不要|禁止)(?:延长|重设|重置)"
    r"(?:(?:当前|本次|原始)(?:的)?)?(?:时限|截止(?:时间)?|预算|Goal)?"
    r"(?=[ \t]*(?:$|[/\n，,。；;])))))",
    re.IGNORECASE,
)
# Returning the current lease is an execution instruction, not an asset lookup.
# Keep questions, unknown continuations and adjacent recall clauses scannable.
CURRENT_LEASE_RETURN = re.compile(
    r"(?:\A|(?<=[\n，,。；;]))[ \t]*"
    r"(?:(?:本次|当前|该)[ \t]*)?(?:lease|租约|工作目录)[ \t]*"
    r"(?:由[ \t]*(?:控制端|协调者|负责人)[ \t]*)?"
    r"(?:按(?:照)?|依照)[ \t]*(?:既有|现有)(?:的)?[ \t]*流程[ \t]*"
    r"(?:正常[ \t]*)?归还(?=[ \t]*(?:$|[\n，,。；;]))",
    re.IGNORECASE,
)
# A bounded exact-candidate recheck may reuse the supplied passed evidence after
# proving its inputs unchanged. Both full candidate identities and that guard are
# contextual prerequisites; only the narrow reuse clause is excised below.
PREVIOUS_REVIEWED_CANDIDATE = re.compile(
    r"(?:\A|(?<=[.\n]))[ \t]*(?:Previous[ \t]+reviewed[ \t]+candidate|"
    r"Already[ \t]+independently[ \t]+passed[ \t]+candidate)"
    r"[ \t]*[:：]?[ \t]*`?(?P<sha>[0-9a-f]{40})`?(?![0-9a-f])",
    re.IGNORECASE,
)
CURRENT_REVIEWED_CANDIDATE = re.compile(
    r"(?:\A|(?<=[.\n]))[ \t]*(?:Exact[ \t]+new[ \t]+candidate|New[ \t]+exact[ \t]+candidate)"
    r"[ \t]*[:：]?[ \t]*`?(?P<sha>[0-9a-f]{40})`?(?![0-9a-f])",
    re.IGNORECASE,
)
CURRENT_REVIEW_UNCHANGED_GUARD = re.compile(
    r"(?:\A|(?<=[.\n]))[ \t]*Verify[ \t]+all[ \t]+previously[ \t]+reviewed\b"
    r"[^\n.]{0,240}\bremain[ \t]+byte-identical[ \t]+to[ \t]+the[ \t]+passed[ \t]+candidate\b",
    re.IGNORECASE,
)
CURRENT_CANDIDATE_REVIEW_REUSE = re.compile(
    r"(?:\A|(?<=[.\n]))[ \t]*Reuse[ \t]+"
    r"(?:independently[ \t]+observed[ \t]+)?previous[ \t]+passed[ \t]+"
    r"(?:axes|evidence|checks?|results)"
    r"(?P<guard>[ \t]+only[ \t]+after[ \t]+confirming[ \t]+unchanged[ \t]+relevant[ \t]+inputs)?"
    r"(?=[ \t]*(?:$|[.\n;]))",
    re.IGNORECASE,
)
_CONTEXT_RECALL_VERB = r"(?:获取|找回|检索|查找|回查|回看|恢复)"
_CONVERSATION_HISTORY = r"(?:对话|会话|聊天)(?:的)?历史(?:记录)?(?:里|中)"
CONVERSATION_CONTEXT_RECALL = re.compile(
    _CONTEXT_RECALL_VERB + r"[^\n。；;！？!?]{0,30}上下文"
    + r"[^\n。；;！？!?]{0,40}" + _CONVERSATION_HISTORY
    + r"|" + _CONTEXT_RECALL_VERB
    + r"[ \t]*(?:(?:我们|本项目|之前|以前)(?:的)?[ \t]*)?"
    + _CONVERSATION_HISTORY + r"(?:的)?[ \t]*上下文",
)
NEGATED_CONTEXT_PREFIX = re.compile(
    r"(?:禁止|不得|不能|不要|不用|无需|不需要|不必|别|勿|不)[ \t]*(?:再[ \t]*)?(?:去[ \t]*)?$"
)
CONTEXT_QUESTION_TAIL = re.compile(r"^[^\n，,。；;]{0,24}(?:[?？]|吗|呢|是否)")


def _explicit_conversation_context(text: str) -> bool:
    for match in CONVERSATION_CONTEXT_RECALL.finditer(text):
        prefix = text[max(0, match.start() - 16):match.start()]
        if (NEGATED_CONTEXT_PREFIX.search(prefix)
                and not CONTEXT_QUESTION_TAIL.search(text[match.end():])):
            continue
        return True
    return False


HOOK_GUIDANCE_MARKER = "Prior Work Retrieval is required before substantial production"
USER_OPTOUT = re.compile(
    # 「不需要」 matters: a trapped session's own advised escape phrase
    # 「本任务不需要 prior-work 检索」 matched neither the verb list nor the
    # space-only "prior work" spelling, classified as "none", and so never
    # cleared the existing requirement — the session stayed gated (2026-09-10).
    r"(?:不用|不要|无需|不需要|跳过).{0,12}"
    r"(?:查历史|检索历史|已有工作检索|prior[-\s]work|历史检索)"
    # Recorded sub-agent prompts said "Do NOT perform prior-work retrieval" and
    # "The user explicitly opts out of prior-work retrieval" and were gated
    # anyway: the old pattern only accepted skip/disable, and only the
    # space-separated spelling.
    r"|(?:skip|disable|opts?\s+out\s+of|opting\s+out\s+of|"
    r"do\s+not\s+(?:perform|use|load|run|invoke)|don't\s+(?:perform|use|load|run|invoke))"
    r"[^\n]{0,24}(?:prior[-\s]work|history retrieval)"
    # A bare delivery-expediting 「跳过流程」 is only a candidate. The caller
    # proves a current active requirement before _user_optout accepts this
    # alternative; negated instructions and objects such as 流程图 never match.
    r"|(?P<active_optout>\A(?:现在[ \t]*)?跳过(?:(?:一切|所有)[ \t]*)?流程"
    r"(?=$|[\s，,。；;！？!?]))",
    re.IGNORECASE,
)
ACTIVE_OPTOUT_DIRECT = re.compile(
    # Releasing a gate needs a positive command grammar, not an open-ended
    # denylist of question wording. Keep the standalone command and a narrow
    # direct artifact request; every uncertain continuation fails closed.
    r"\A(?:现在[ \t]*)?跳过(?:(?:一切|所有)[ \t]*)?流程"
    r"(?:"
    r"[ \t]*[。；;！!]*[ \t]*"
    r"|[ \t]*[，,；;][ \t]*(?:请[ \t]*)?"
    r"(?:(?:直接|立即|马上|赶紧|先)[ \t]*)?"
    r"(?:给我|发给我)[ \t]*"
    r"(?:zip|文件|交付包|结果|命令|配音|音频|视频|草稿|工程|链接)"
    r"[ \t]*[。；;！!]*[ \t]*"
    r")\Z",
    re.IGNORECASE,
)


def _user_optout(text: str, active_requirement: bool) -> bool:
    for match in USER_OPTOUT.finditer(text):
        if match.lastgroup != "active_optout":
            return True
        if active_requirement and ACTIVE_OPTOUT_DIRECT.fullmatch(text):
            return True
    return False


# A prompt that forbids its executor from reading skills or running the shell
# has removed the very capabilities completing a receipt requires. Gating it
# cannot be satisfied — it only blocks work. Recorded scope-restricted
# sub-agent prompts did exactly this and were gated for it.
INCAPABLE_EXECUTOR = re.compile(
    r"(?:do\s+not|don't|never)\s+(?:read|load|use|execute|inspect|run)"
    r"[^\n]{0,90}(?:SKILL\.md|skills?/|\.claude/|\.agents/|\.codex/)"
    r"|(?:不得|禁止|不要|不能)\s*(?:调用|使用)\s*(?:任何|一切|所有)?\s*"
    r"工具(?=$|[\s，,、。.;；:：])",
    re.IGNORECASE,
)
SHELL_WRITE_SIGNAL = re.compile(
    r"(?:tools\.apply_patch|\bapply_patch\b|\.write_(?:text|bytes)\s*\(|"
    r"\bopen\s*\([^\n)]*,\s*['\"](?:w|a|x)|\b(?:tee|touch|mkdir|install|cp|mv|rsync)\b|"
    r"\b(?:sed|perl)\b[^\n]*(?:\s-i\b|\s-pi\b)|"
    r"\bgit\s+(?:add|commit|push|merge|rebase|tag|checkout|switch|reset|clean)\b)",
    re.IGNORECASE | re.MULTILINE,
)
SHELL_UNKNOWN_EXECUTOR = re.compile(
    # The lookbehind keeps file-suffix collisions out: `report.sh` is a path
    # argument to read, not the interpreter `sh` — a dot (or word char)
    # immediately before the token means it is a filename component.
    # The lookahead keeps directory components out: `cd /workspace/python/x`
    # has `python` followed by `/` — a path segment, not an interpreter
    # (2026-09-13 审计实证：jeepay-monorepo 一条纯只读 sed/grep 被
    # `/python/` 目录名误拦)。绝对路径解释器 `/usr/bin/python3 -c …`
    # 后面跟的是空格，不在豁免内，照样拦。
    r"(?<![\w.])(?:python(?:3)?|node|bash|zsh|sh)\b(?!/)",
    re.IGNORECASE,
)
SHELL_READ_ONLY_EXECUTOR = re.compile(
    r"(?:--help\b|\s-m\s+unittest\b|\bpytest\b|\bruff\s+check\b|"
    r"\b(?:status|validate|check)(?:\s|\(|\b))",
    re.IGNORECASE,
)
RETRIEVAL_ROUTES = {
    "prior_work.py": {"validate-manifest", "retrieve", "complete", "check"},
    "history_index.py": {"recall", "status", "index"},
    "analyze_sessions.py": {"search", "locate-codex"},
    "read_chat.py": None,
}
# Value-taking options each route script declares on its TOP-LEVEL argparse
# parser. The canonical CLI form puts them before the subcommand
# (`prior_work.py --manifest M retrieve ...`), so the route check must skip
# them before matching the subcommand — requiring the subcommand immediately
# after the script name denied the documented unlock command itself as an
# unknown executor and deadlock-gated session 9916c656 for two days
# (2026-09-08 → 2026-09-10). Options not listed here fail closed: an unknown
# `--flag` is skipped as a flag, so a following value token is what gets
# tested against the subcommand set and rejects the route.
RETRIEVAL_GLOBAL_VALUE_OPTIONS = {
    "prior_work.py": {"--manifest"},
    "history_index.py": {"--db", "--simple-root"},
}


def _formal_read_only_reader(script: str, arguments: list[str]) -> bool:
    """Recognize owned read-only entries without trusting an arbitrary basename."""
    scripts = Path(__file__).resolve().parent
    history = scripts.parent.parent / "read-codex-history" / "scripts"
    entries = {
        history / "list_local_history.py": (
            {"--index-only", "--recursive", "--all-projects", "--include-archived",
             "--include-subagents", "--include-automated"},
            {"--source", "--cwd", "--codex-home", "--from-date", "--to-date",
             "--limit", "--max-title-chars", "--format", "--language"},
        ),
        history / "find_codex_session.py": (set(), {"--codex-home", "--format"}),
        history / "read_codex_session.py": (
            {"--full", "--tools"},
            {"--session", "-s", "--project", "-p", "--record", "--contains", "--format"},
        ),
        scripts / "surface_version.py": (set(), set()),
    }
    try:
        path = Path(script).expanduser().resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return False
    if path not in entries:
        return False
    switches, values = entries[path]
    parsed: dict[str, list[str]] = {}
    positional: list[str] = []
    index = 0
    while index < len(arguments):
        token = arguments[index]
        option, separator, value = token.partition("=")
        if option in switches and not separator:
            value = "true"
        elif option in values:
            if not separator:
                index += 1
                if index >= len(arguments):
                    return False
                value = arguments[index]
            if not value.strip() or value.startswith("-"):
                return False
        elif token.startswith("-"):
            return False
        else:
            positional.append(token)
            index += 1
            continue
        option = {"-s": "--session", "-p": "--project"}.get(option, option)
        if option in parsed and option != "--record":
            return False
        parsed.setdefault(option, []).append(value)
        index += 1
    if "--format" in parsed and parsed["--format"][0] not in {"json", "markdown"}:
        return False
    if path.name == "surface_version.py":
        return not arguments
    if path.name == "list_local_history.py":
        return (not positional and "--index-only" in parsed
                and parsed.get("--source") == ["codex"])
    identity = positional if path.name == "find_codex_session.py" else parsed.get("--session", [])
    if len(identity) != 1 or (path.name == "read_codex_session.py" and positional):
        return False
    value = identity[0].lower()
    shape = "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
    minimum = 8 if path.name == "find_codex_session.py" else len(shape)
    return minimum <= len(value) <= len(shape) and all(
        character == "-" if expected == "-" else character in "0123456789abcdef"
        for character, expected in zip(value, shape)
    )


DIRECT_EXEC_WRITE_SIGNAL = re.compile(r"\b(?:tools\.)?apply_patch\s*\(")
EXEC_COMMAND_LITERAL = re.compile(
    r"(?<![\w$])(?:cmd|command|\"cmd\"|\"command\"|'cmd'|'command')"
    r"\s*:\s*([\"'`])(?P<body>.*?)(?<!\\)\1",
    re.DOTALL,
)
FILE_REDIRECTION = re.compile(
    r"(?<![<>=])(?:1|2|&)?(?:>>|>)(?![=&])\s*(?P<target>[^\s;|]+)"
)


def _manifest() -> dict[str, Any]:
    return prior_work.load_manifest(prior_work.default_manifest_path().resolve())


def _strip_current_candidate_review_reuse(text: str) -> str:
    previous = PREVIOUS_REVIEWED_CANDIDATE.search(text)
    current = CURRENT_REVIEWED_CANDIDATE.search(text)
    if (previous is None or current is None
            or previous.group("sha").lower() == current.group("sha").lower()):
        return text
    verified_inputs = CURRENT_REVIEW_UNCHANGED_GUARD.search(text) is not None
    return CURRENT_CANDIDATE_REVIEW_REUSE.sub(
        lambda match: " " if verified_inputs or match.group("guard") else match.group(0),
        text,
    )


CURRENT_CODE_REFERENCE = re.compile(
    r"(?:当前|本次|这个|这份|这段)(?:的)?\s*(?:已有|既有)(?:的)?\s*"
    r"(?:代码|脚本|实现|配置|规则|流程|工具|系统)"
)
CURRENT_CACHE_REUSE = re.compile(
    r"(?:复用|重用)\s*(?:当前|本次|现有)?(?:的)?\s*(?:缓存|哈希|摘要值)"
    r"|\breceipt reuse(?=/retained detection\b)"
    r"|\breuse existing passed checks where inputs unchanged\b"
    r"|\breuse valid qualified retained proof(?= before Git archive/LFS\b)"
    r"|\bpublication-pair predict archive reuse\b"
    r"|\breuse\s+(?:verified\s+)?(?:digests?|cached\s+(?:rows|results?))\b",
    re.IGNORECASE,
)
GENERATED_PREFIX = re.compile(
    r"\A\s*<(hook_prompt|codex_delegation)\b[^>]*>[\s\S]*?</\1>\s*"
    r"|\A\s*hook_prompt\s*[:=][^\n]*(?:\n|$)", re.IGNORECASE,
)
CARRYOVER_OPEN = re.compile(r"\A\s*\[Conversation context carried over\b", re.IGNORECASE)
CARRYOVER_END = re.compile(r"\[End of prior conversation context[^\[\]\n]{0,200}\]", re.IGNORECASE)


def _strip_context_carryover(prompt: str) -> str:
    """Return only the live turn after a context-carryover end marker.

    Session handoffs prepend quoted [user]/[assistant] turns before an explicit
    `[End of prior conversation context...]` marker and append the current
    message after it. Classifying the whole body lets quoted history arm,
    suppress or opt out for an unrelated live turn. Only an envelope that both
    opens with the carryover header and has at least one end marker is stripped;
    anything else is returned unchanged so malformed text cannot bypass checks.
    Requirement identity (prompt hash/preview) still uses the raw event prompt.
    """
    if not CARRYOVER_OPEN.search(prompt):
        return prompt
    ends = list(CARRYOVER_END.finditer(prompt))
    if not ends:
        return prompt
    return prompt[ends[-1].end():]


def _classify_prompt(
    prompt: str,
    receipt_valid: bool,
    *,
    current_execution: bool,
    active_requirement: bool = False,
) -> str:
    """Classify one UserPromptSubmit body.

    `receipt_valid` says this session already holds a receipt that passes
    check_receipt. Hedge-phrased recall is then already covered, so it must
    not mint a fresh requirement and strand the completed one. A generic
    flow-optout is accepted only for a proven active requirement.
    """
    # A closed machine envelope excludes its body, not a trailing user ask.
    text = GENERATED_PREFIX.sub("", _strip_context_carryover(prompt), count=1).strip()
    if not text:
        return "none"
    if HOOK_GUIDANCE_MARKER in text:
        return "none"
    if NON_USER_PROMPT.search(text):
        return "none"
    if _user_optout(text, active_requirement):
        return "opt_out"
    if INCAPABLE_EXECUTOR.search(text):
        return "none"
    scannable = CURRENT_SESSION_RECALL.sub(
        " ", STALE_AGE_IDIOM.sub(" ", IMPERATIVE_REMEMBER.sub(
            " ", NO_REUSE_TOKEN.sub(" ", NEGATED_PRIOR_SIGNAL.sub(" ", text))))
    )
    if current_execution:
        scannable = CURRENT_CODE_REFERENCE.sub(" ", scannable)
        scannable = CURRENT_CACHE_REUSE.sub(" ", scannable)
        scannable = CURRENT_EXECUTION_CONTINUITY.sub(" ", scannable)
        scannable = CURRENT_EXECUTION_DEADLINE.sub(" ", scannable)
        scannable = CURRENT_LEASE_RETURN.sub(" ", scannable)
        scannable = _strip_current_candidate_review_reuse(scannable)
    if (PRIOR_WORK_STRONG_SIGNAL.search(scannable)
            or _explicit_conversation_context(scannable)):
        return "required_prior_signal"
    if PRIOR_WORK_WEAK_SIGNAL.search(scannable) and DISTAL_WORK_NOUN.search(scannable):
        return "none" if receipt_valid else "required_prior_signal"
    return "none"


def classify_prompt(
    prompt: str,
    receipt_valid: bool = False,
    *,
    active_requirement: bool = False,
) -> str:
    return _classify_prompt(
        prompt,
        receipt_valid,
        current_execution=True,
        active_requirement=active_requirement,
    )


def reclassify_requirement(
    event: dict[str, Any], expected_requirement_id: str
) -> dict[str, Any]:
    """Replay an exact original prompt to retire this false-positive scope only.

    Ordinary UserPromptSubmit handling never calls this maintenance operation.
    Keep the original required flag, trigger and identity as historical evidence;
    neither an opt-out nor a retrieval receipt is manufactured.
    """
    prompt = event.get("prompt")
    session_id = event.get("session_id")
    if (event.get("hook_event_name") != "UserPromptSubmit"
            or not isinstance(prompt, str) or not prompt.strip()
            or not isinstance(session_id, str) or not session_id.strip()
            or not isinstance(expected_requirement_id, str)
            or re.fullmatch(r"[0-9a-f]{20}", expected_requirement_id) is None):
        raise prior_work.PriorWorkError("Reclassification needs the original prompt event and exact requirement id")
    manifest = _manifest()
    current = prior_work.load_requirement(manifest, session_id)
    prompt_sha256 = "sha256:" + hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    if (current is None
            or type(current.get("schema_version")) is not int
            or current["schema_version"] != prior_work.SCHEMA_VERSION
            or current.get("kind") != "prior_work_requirement"
            or current.get("requirement_id") != expected_requirement_id
            or current.get("prompt_sha256") != prompt_sha256
            or current.get("prompt_preview") != prompt.strip()[:240]
            or current.get("manifest_sha256") != manifest["manifest_sha256"]
            or current.get("required") is not True
            or current.get("trigger") != "required_prior_signal"
            or not isinstance(current.get("created_at"), str)
            or not current["created_at"].strip()
            or "scope_reclassification" in current
            or ("active_for_prompt" in current
                and current["active_for_prompt"] is not True)):
        raise prior_work.PriorWorkError("Original requirement identity/state does not match; no scope changed")
    try:
        created_at = prior_work.datetime.fromisoformat(
            current["created_at"].replace("Z", "+00:00")
        )
        if created_at.tzinfo is None:
            raise ValueError("timestamp has no timezone")
    except ValueError as error:
        raise prior_work.PriorWorkError("Original requirement timestamp is invalid") from error
    # receipt_valid=False is essential: a valid receipt must not make a genuine
    # weak recall classify as none and thereby authorize a correction.
    if (classify_prompt(prompt, False) != "none"
            or _classify_prompt(prompt, False, current_execution=False)
            != "required_prior_signal"):
        raise prior_work.PriorWorkError("Original prompt is not this current-execution false positive")
    prior_work.set_prompt_scope(
        manifest, session_id, active=False, expected_requirement=current,
        reclassification={
            "reason": "current_execution_continuity",
            "classification": "none",
            "reclassified_at": prior_work.utc_now(),
            "classifier_sha256": "sha256:" + hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        },
    )
    return {"status": "reclassified", "session_id": session_id,
            "requirement_id": expected_requirement_id, "prompt_sha256": prompt_sha256,
            "active_for_prompt": False}


def _tool_name(event: dict[str, Any]) -> str:
    value = event.get("tool_name")
    return value if isinstance(value, str) else ""


def _tool_input(event: dict[str, Any]) -> dict[str, Any]:
    value = event.get("tool_input")
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        return {"input": value}
    return {}


def _base_tool_name(event: dict[str, Any]) -> str:
    return _tool_name(event).rsplit("__", 1)[-1].rsplit(".", 1)[-1]


def _tool_payload_text(event: dict[str, Any]) -> str:
    tool_input = _tool_input(event)
    for key in ("command", "cmd", "input", "code", "source"):
        value = tool_input.get(key)
        if isinstance(value, str):
            return value
    return ""


def _shell_fragments(event: dict[str, Any]) -> list[str]:
    payload = _tool_payload_text(event)
    if _base_tool_name(event) == "exec":
        fragments = []
        for match in EXEC_COMMAND_LITERAL.finditer(payload):
            body = _decode_exec_literal(match.group(1), match.group("body"))
            if body is None:
                # Do not grant a retrieval exemption to an unknown literal.
                return [payload]
            fragments.append(body)
        return fragments
    return [payload]


def _decode_exec_literal(quote: str, body: str) -> str | None:
    """Decode static JavaScript string escapes without executing the cell."""
    if quote == "`" and "${" in body:
        return None
    simple = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "v": "\v"}
    output: list[str] = []
    index = 0
    while index < len(body):
        char = body[index]
        index += 1
        if char != "\\":
            output.append(char)
            continue
        if index == len(body):
            return None
        escaped = body[index]
        index += 1
        if escaped in "\r\n":
            if escaped == "\r" and body[index:index+1] == "\n":
                index += 1
            continue
        if escaped in ("x", "u"):
            if escaped == "u" and body[index:index+1] == "{":
                end = body.find("}", index+1)
                if end < 0:
                    return None
                digits = body[index+1:end]
                index = end+1
            else:
                width = 2 if escaped == "x" else 4
                digits = body[index:index+width]
                if len(digits) != width:
                    return None
                index += width
            if not re.fullmatch(r"[0-9a-fA-F]+", digits):
                return None
            try:
                output.append(chr(int(digits, 16)))
            except ValueError:
                return None
        elif escaped.isdigit():
            return None  # Legacy octal/NUL spellings are outside this exemption.
        else:
            output.append(simple.get(escaped, escaped))
    return "".join(output)


def _shell_segments(fragment: str) -> list[str]:
    """Split a shell fragment on command separators outside quotes.

    Single pass, quote state only — no parallel arrays. Substitution bodies
    ($(...) and backticks) are deliberately not parsed; the write-signal scan
    already treats their contents as plain text.
    """
    segments: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    i = 0
    while i < len(fragment):
        ch = fragment[i]
        if quote == '"':
            if ch == "\\" and i + 1 < len(fragment) and fragment[i + 1] in '"\\$`':
                buf.append(fragment[i : i + 2])
                i += 2
                continue
            if ch == '"':
                quote = None
            buf.append(ch)
            i += 1
            continue
        if quote == "'":
            if ch == "'":
                quote = None
            buf.append(ch)
            i += 1
            continue
        if ch in {'"', "'"}:
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if ch == "\\" and i + 1 < len(fragment):
            # Outside quotes, a backslash escapes the next byte. In particular,
            # `\;` is argument data, not a command separator.
            buf.append(fragment[i : i + 2])
            i += 2
            continue
        if fragment.startswith("&&", i) or fragment.startswith("||", i):
            segments.append("".join(buf))
            buf = []
            i += 2
            continue
        if ch == "&" and not (i > 0 and fragment[i - 1] in "><"):
            segments.append("".join(buf))
            buf = []
            i += 1
            continue
        if ch in ";|\n":
            segments.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    segments.append("".join(buf))
    return segments


def _segment_is_retrieval_route(segment: str) -> bool:
    """True when the segment's main command is a whitelisted retrieval tool.

    Its arguments are data, so prose tokens there (e.g. a --reject reason
    quoting "cp→symlink") must not trip the write signal. Stay closed when a
    real write hides around the retrieval token: a write command in the
    prefix (git commit -m "prior_work.py complete ...") or a command
    substitution in the arguments (which the shell would really execute).
    """
    try:
        words = shlex.split(segment, posix=True)
    except ValueError:
        return False
    # VAR=$(route …) 整段就是「检索并接住输出」：解开赋值+替换包装递归判定
    # （2026-09-13 审计：receipt 过期后的标准解锁动作被 $( 包装误拦）。
    # 只解「整段=赋值* + 一个替换 + 可选 stderr 合并」的形态；藏在参数里的
    # 替换（script.py "$(rm -rf x)"）仍由下方 fail-closed 检查拦死。
    unwrapped = re.match(
        r"^\s*(?:[A-Za-z_][A-Za-z0-9_]*=\s*)*\$\((?P<inner>.*)\)"
        r"\s*(?:2>&1|2>/dev/null)?\s*$",
        segment, re.DOTALL)
    if unwrapped:
        return _segment_is_retrieval_route(unwrapped.group("inner"))
    substitution_tokens = ("$(", "`", "<(", ">(", "=(")
    if not words or any(
        token in word for word in words for token in substitution_tokens
    ):
        return False

    assignment = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$", re.DOTALL)
    index = 0
    while index < len(words) and assignment.match(words[index]):
        index += 1

    if index < len(words) and Path(words[index]).name == "env":
        index += 1
        while index < len(words):
            word = words[index]
            if word in {"-u", "--unset"}:
                index += 2
            elif word.startswith("-") or assignment.match(word):
                index += 1
            else:
                break

    if index < len(words) and words[index] == "command":
        index += 1
        while index < len(words) and words[index].startswith("-"):
            index += 1

    if index < len(words) and Path(words[index]).name == "uv":
        index += 1
        if index >= len(words) or words[index] != "run":
            return False
        index += 1
        uv_value_options = {
            "--with", "--with-editable", "--project", "--directory",
            "--python", "--index", "--default-index", "--find-links",
            "--env-file",
        }
        while index < len(words) and words[index].startswith("-"):
            option = words[index].split("=", 1)[0]
            index += 1
            if option in uv_value_options and "=" not in words[index - 1]:
                if index >= len(words):
                    return False
                index += 1

    if index < len(words) and re.fullmatch(r"python(?:3(?:\.\d+)?)?", Path(words[index]).name):
        index += 1
        # `python -c '...prior_work.py...'` is arbitrary code, not a route.
        if index < len(words) and words[index].startswith("-"):
            return False

    if index >= len(words):
        return False
    if _formal_read_only_reader(words[index], words[index + 1:]):
        return True
    script = Path(words[index]).name
    subcommands = RETRIEVAL_ROUTES.get(script)
    if script not in RETRIEVAL_ROUTES:
        return False
    if subcommands is None:
        return True
    index += 1
    value_options = RETRIEVAL_GLOBAL_VALUE_OPTIONS.get(script, set())
    while index < len(words) and words[index].startswith("-"):
        option = words[index].split("=", 1)[0]
        index += 1
        if option in value_options and "=" not in words[index - 1]:
            if index >= len(words):
                return False
            index += 1
    return index < len(words) and words[index] in subcommands


def _strip_quoted_text(fragment: str) -> str:
    """Blank out quoted regions so argument data is not scanned as redirection.

    A prose token like '未合并>7天' inside a quoted retrieval-route argument is
    data, not `> 7天...` redirection. Unquoted `>` survives the strip, so real
    redirections — including one chained after a route command — stay gated.
    """
    out: list[str] = []
    quote: str | None = None
    i = 0
    while i < len(fragment):
        ch = fragment[i]
        if quote == '"':
            if ch == "\\" and i + 1 < len(fragment) and fragment[i + 1] in '"\\$`':
                out.append("  ")
                i += 2
                continue
            if ch == '"':
                quote = None
            out.append(" ")
            i += 1
            continue
        if quote == "'":
            if ch == "'":
                quote = None
            out.append(" ")
            i += 1
            continue
        if ch in {'"', "'"}:
            quote = ch
            out.append(" ")
            i += 1
            continue
        if ch == "\\" and i + 1 < len(fragment):
            out.append(fragment[i : i + 2])
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _has_formal_file_redirection(event: dict[str, Any]) -> bool:
    for fragment in _shell_fragments(event):
        for segment in _shell_segments(fragment):
            # 检索路由自身的输出落盘是检索动作的一部分（2026-09-13 审计实证：
            # 「receipt 过期后重新 retrieve > /tmp/out」被当写信号拦）。
            # 非路由段里的重定向不受影响，照旧计写信号。
            if _segment_is_retrieval_route(segment):
                continue
            for match in FILE_REDIRECTION.finditer(_strip_quoted_text(segment)):
                target = match.group("target").strip("\"'")
                if target in {"/dev/null", "&1", "&2"}:
                    continue
                return True
    return False


def substantial_tool_use(event: dict[str, Any]) -> tuple[bool, str]:
    base = _base_tool_name(event)
    tool_input = _tool_input(event)
    path_value = tool_input.get("file_path") or tool_input.get("path")
    if base == "Write":
        content = tool_input.get("content")
        target = Path(path_value).expanduser() if isinstance(path_value, str) else None
        event_cwd = event.get("cwd")
        if target is not None and not target.is_absolute() and isinstance(event_cwd, str):
            target = Path(event_cwd).expanduser() / target
        new_file = bool(target and not target.exists())
        size = len(content) if isinstance(content, str) else 0
        return new_file or size >= 120, f"Write:new={new_file}:chars={size}"
    if base in {"Edit", "MultiEdit", "NotebookEdit"}:
        strings = []
        for key in ("new_string", "new_source", "content"):
            value = tool_input.get(key)
            if isinstance(value, str):
                strings.append(value)
        edits = tool_input.get("edits")
        if isinstance(edits, list):
            for edit in edits:
                if isinstance(edit, dict):
                    value = edit.get("new_string")
                    if isinstance(value, str):
                        strings.append(value)
        size = sum(len(value) for value in strings)
        lines = sum(value.count("\n") + 1 for value in strings)
        return size >= 200 or lines >= 6, f"{base}:chars={size}:lines={lines}"
    if base == "apply_patch":
        patch = next(
            (
                value
                for key in ("patch", "input", "text")
                if isinstance((value := tool_input.get(key)), str)
            ),
            "",
        )
        added_lines = sum(
            1
            for line in patch.splitlines()
            if line.startswith("+") and not line.startswith("+++")
        )
        new_file = "*** Add File:" in patch
        return new_file or added_lines >= 5, (
            f"apply_patch:new={new_file}:added_lines={added_lines}"
        )
    if _tool_name(event) == "Agent" and tool_input.get("subagent_type") == "Explore":
        return False, "Agent:read_only_explore"
    if base in {"Agent", "Task", "spawn_agent"}:
        prompt = tool_input.get("prompt") or tool_input.get("message")
        size = len(prompt) if isinstance(prompt, str) else 0
        return size >= 240, f"{base}:prompt_chars={size}"
    if base in {"Bash", "exec", "exec_command"}:
        payload = _tool_payload_text(event)
        if DIRECT_EXEC_WRITE_SIGNAL.search(payload):
            return True, f"{base}:write_signal"
        if base == "exec":
            # Literal retrieval arguments are data. Keep the rest of the cell
            # visible: one literal read must not hide a computed write beside it.
            residual = EXEC_COMMAND_LITERAL.sub(" ", payload)
            if SHELL_WRITE_SIGNAL.search(residual):
                return True, f"{base}:write_signal"
        fragments = _shell_fragments(event)
        # functions.exec can carry either JavaScript orchestration or a plain
        # command string. With no cmd/command literal, treat the payload itself
        # as the command so direct retrieval calls keep working.
        if not fragments:
            fragments = [payload]
        segments = [
            segment
            for fragment in fragments
            for segment in _shell_segments(fragment)
            if segment.strip()
        ]
        route_flags = [_segment_is_retrieval_route(segment) for segment in segments]
        gated = [segment for segment, is_route in zip(segments, route_flags) if not is_route]
        if any(SHELL_WRITE_SIGNAL.search(s) for s in gated):
            return True, f"{base}:write_signal"
        if _has_formal_file_redirection(event):
            return True, f"{base}:write_signal"
        if any(
            # Quoted arguments are data, not commands — for BOTH directions of
            # this check. A peer message saying 「我当前 Bash 被闸门拦了」 must
            # not read as an interpreter invocation (2026-09-10: exactly that
            # prose word blocked even the help request about the gate); and a
            # quoted "check" must not grant the read-only exemption either —
            # under raw-text matching `bash -c "check; rm -rf x"` was allowed,
            # because rm is not a write-signal word and the quoted "check"
            # exempted the whole segment. The interpreter itself (`bash -c`,
            # `python3 -c`) sits outside quotes and still gates here; code
            # inside those quotes remains covered by the raw write-signal scan
            # above, which also keeps `eval "git …"` closed.
            SHELL_UNKNOWN_EXECUTOR.search(_strip_quoted_text(segment))
            and not SHELL_READ_ONLY_EXECUTOR.search(_strip_quoted_text(segment))
            for segment in gated
        ):
            return True, f"{base}:unknown_executor"
        if any(route_flags):
            return False, f"{base}:retrieval_route"
        return False, f"{base}:read_only"
    return False, "unsupported_tool"


def _pretool_deny(reason: str) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def _stop_block(reason: str) -> dict[str, Any]:
    return {"decision": "block", "reason": reason, "systemMessage": reason}


def _inject(message: str) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit",
            "additionalContext": message,
        }
    }


def _hook_command(wrapper: Path) -> str:
    return shlex.quote(str(wrapper.resolve()))


def desired_hook_groups(wrapper: Path, host: str) -> dict[str, dict[str, Any]]:
    command = _hook_command(wrapper)
    base: dict[str, Any] = {"type": "command", "command": command, "timeout": 15}
    matcher = (
        "Write|Edit|MultiEdit|NotebookEdit|Agent|Task|Bash"
        if host == "claude"
        else "^(apply_patch|Write|Edit|MultiEdit|NotebookEdit|spawn_agent|exec|exec_command|functions\\.exec)$"
    )
    return {
        "UserPromptSubmit": {
            "hooks": [{**base, "statusMessage": "Checking prior-work retrieval scope"}]
        },
        "PreToolUse": {
            "matcher": matcher,
            "hooks": [{**base, "statusMessage": "Checking prior-work receipt"}],
        },
        "Stop": {
            "hooks": [{**base, "statusMessage": "Checking prior-work completion"}]
        },
    }


def merged_hooks(
    current: dict[str, Any],
    wrapper: Path,
    host: str,
    *,
    remove_legacy_recall: bool,
) -> dict[str, Any]:
    result = json.loads(json.dumps(current))
    hooks = result.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise prior_work.PriorWorkError("hook config top-level hooks must be an object")
    for event_name, desired_group in desired_hook_groups(wrapper, host).items():
        groups = hooks.setdefault(event_name, [])
        if not isinstance(groups, list):
            raise prior_work.PriorWorkError(f"hooks.{event_name} must be an array")
        cleaned = []
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                cleaned.append(group)
                continue
            kept = []
            for handler in group["hooks"]:
                command = handler.get("command") if isinstance(handler, dict) else None
                command_parts = []
                if isinstance(command, str):
                    try:
                        command_parts = shlex.split(command)
                    except ValueError:
                        command_parts = []
                command_path = Path(command_parts[0]) if len(command_parts) == 1 else None
                ours = bool(command_path and command_path == wrapper.resolve())
                legacy = (
                    remove_legacy_recall
                    and event_name == "UserPromptSubmit"
                    and command_path is not None
                    and command_path.name == "recall-first-evidence.sh"
                )
                if not ours and not legacy:
                    kept.append(handler)
            if kept:
                next_group = dict(group)
                next_group["hooks"] = kept
                cleaned.append(next_group)
        cleaned.append(desired_group)
        hooks[event_name] = cleaned
    return result


def _atomic_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    old_mode = None
    try:
        old_mode = stat.S_IMODE(path.stat().st_mode)
    except OSError:
        pass
    descriptor, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        if old_mode is not None:
            os.fchmod(descriptor, old_mode)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _load_hook_config(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"hooks": {}}
    payload = prior_work._read_json(path)
    if not isinstance(payload, dict):
        raise prior_work.PriorWorkError(f"Hook config must be an object: {path}")
    return payload


def install_hooks(*, check_only: bool, remove_legacy_recall: bool) -> bool:
    source_wrapper = Path(__file__).with_name("prior-work-retrieval.sh").resolve()
    claude_link = Path.home() / ".claude" / "hooks" / "prior-work-retrieval.sh"
    if check_only:
        if not claude_link.is_symlink() or claude_link.resolve() != source_wrapper:
            return False
    else:
        claude_link.parent.mkdir(parents=True, exist_ok=True)
        if claude_link.exists() or claude_link.is_symlink():
            if not claude_link.is_symlink() or claude_link.resolve() != source_wrapper:
                raise prior_work.PriorWorkError(
                    f"Refusing to replace unrelated hook path: {claude_link}"
                )
        else:
            claude_link.symlink_to(source_wrapper)
    targets = [
        (
            Path.home() / ".claude" / "settings.json",
            claude_link,
            "claude",
        ),
        (
            Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
            / "hooks.json",
            source_wrapper,
            "codex",
        ),
    ]
    all_current = True
    for config_path, wrapper, host in targets:
        current = _load_hook_config(config_path)
        desired = merged_hooks(
            current,
            wrapper,
            host,
            remove_legacy_recall=remove_legacy_recall and host == "claude",
        )
        if desired != current:
            all_current = False
            if not check_only:
                _atomic_text(
                    config_path,
                    json.dumps(desired, ensure_ascii=False, indent=2) + "\n",
                )
    return all_current if check_only else True


def _receipt_error(manifest: dict[str, Any], session_id: str) -> str | None:
    try:
        prior_work.check_receipt(
            manifest, session_id, RECEIPT_MAX_AGE_SECONDS
        )
    except prior_work.PriorWorkError as error:
        return str(error)
    return None


def _guidance(reason: str, session_id: Any = None) -> str:
    text = (
        "Prior Work Retrieval is required before substantial production. "
        f"Trigger: {reason}. Load the prior-work-retrieval Skill, run "
        "scripts/prior_work.py retrieve with one --business-outcome sentence, "
        "artifact/event --outcome-term values, and separate implementation terms "
        "across the explicit manifest; open and "
        "verify candidates, then complete a reuse/adapt/no-reuse receipt for this "
        "session. Read-only discovery remains allowed. If the user judges this "
        "task needs no prior-work retrieval, their own prompt saying so (e.g. "
        "不用查历史 / 不需要 prior work 检索) clears the requirement."
    )
    if isinstance(session_id, str) and session_id:
        text += (
            f" Pass exactly this id to retrieve, complete, and check: "
            f"--session-id '{session_id}'. validate-manifest has no session-id option. "
            "The receipt filename in Trigger is its sha256, not the id itself."
        )
    return text


def _status_stop_marker(session_id: str) -> Path:
    state_root = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    identity = str(prior_work.default_manifest_path().resolve()) + "\0" + session_id
    return state_root / "prior-work-status-stop" / hashlib.sha256(identity.encode()).hexdigest()


def _clear_status_stop_marker(session_id: str) -> bool:
    try:
        _status_stop_marker(session_id).unlink()
        return True
    except FileNotFoundError:
        return True
    except OSError:
        return False


def _prompt_identity(event: dict[str, Any]) -> str | None:
    value = event.get("prompt_id")
    return value if isinstance(value, str) and value else None


def update_status_stop_scope(
    prompt: str, session_id: str, prompt_id: str | None
) -> None:
    """Let standalone status questions finish while retaining the write gate."""
    if (GENERATED_PREFIX.match(prompt) or NON_USER_PROMPT.search(prompt)
            or HOOK_GUIDANCE_MARKER in prompt):
        return
    status_only = bool(prompt_id) and re.fullmatch(
        r"(?:检查|查看|核对|看看|看)(?:一下|下)?(?:当前)?(?:现状|进度|状态)[。？！?.!]*",
        prompt.strip(),
    ) is not None
    marker = _status_stop_marker(session_id)
    if not status_only:
        if marker.exists():
            try:
                manifest = _manifest()
                current = prior_work.load_requirement(manifest, session_id)
                if current is not None and current.get("status_only_stop") is True:
                    prior_work.set_prompt_scope(
                        manifest, session_id,
                        active=current.get("active_for_prompt") is not False,
                        expected_requirement=current,
                        status_only_stop=False, status_only_prompt_id=None,
                    )
            except (prior_work.PriorWorkError, OSError):
                pass
            _clear_status_stop_marker(session_id)
        return
    try:
        manifest = _manifest()
        current = prior_work.load_requirement(manifest, session_id)
        if current is None or not current.get("required"):
            _clear_status_stop_marker(session_id)
            return
        marker.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        marker.touch(mode=0o600, exist_ok=True)
        if (current.get("status_only_stop") is True
                and current.get("status_only_prompt_id") == prompt_id):
            return
        prior_work.set_prompt_scope(
            manifest, session_id,
            active=current.get("active_for_prompt") is not False,
            expected_requirement=current,
            status_only_stop=True, status_only_prompt_id=prompt_id,
        )
    except (prior_work.PriorWorkError, OSError):
        _clear_status_stop_marker(session_id)
        return


def handle_user_prompt(event: dict[str, Any]) -> dict[str, Any] | None:
    prompt = event.get("prompt")
    session_id = event.get("session_id")
    if not isinstance(prompt, str) or not prompt.strip():
        return None
    # Ordinary followups and machine envelopes cannot create a requirement.
    # Avoid receipt/source validation work until the prompt actually needs it;
    # an existing explicit-history requirement remains intact.
    if isinstance(session_id, str) and session_id:
        update_status_stop_scope(_strip_context_carryover(prompt), session_id, _prompt_identity(event))
    # A generic 「跳过流程」 may release an existing requirement, so let that
    # candidate through the early return and resolve current state below. The
    # final classification still requires an active requirement and clean
    # human text; this cannot create a new opt-out state or release other gates.
    initial = classify_prompt(prompt, active_requirement=True)
    if initial == "none":
        return None
    if not isinstance(session_id, str) or not session_id:
        if initial == "required_prior_signal":
            return _inject(
                "Prior-work retrieval applies, but this hook event has no session_id; "
                "do not produce until the session identity and receipt can be recorded."
            )
        return None
    try:
        manifest = _manifest()
        current = prior_work.load_requirement(manifest, session_id)
    except prior_work.PriorWorkError as error:
        if initial == "required_prior_signal":
            return _inject(
                f"Prior-work manifest is unavailable ({error}). Fix the explicit "
                "manifest before substantial production; do not silently fall back."
            )
        return None
    active_requirement = (
        current is not None
        and current.get("required") is True
        and current.get("active_for_prompt") is not False
    )
    receipt_valid = current is not None and _receipt_error(manifest, session_id) is None
    classification = classify_prompt(
        prompt,
        receipt_valid,
        active_requirement=active_requirement,
    )
    if classification == "none":
        return None
    required = classification != "opt_out"
    requirement = prior_work.mark_requirement(
        manifest,
        session_id,
        prompt=prompt,
        trigger=classification,
        required=required,
    )
    if not required:
        return None
    return _inject(_guidance(requirement["trigger"], session_id))


def handle_pre_tool(event: dict[str, Any]) -> dict[str, Any] | None:
    session_id = event.get("session_id")
    if not isinstance(session_id, str) or not session_id:
        return None
    try:
        manifest = _manifest()
        requirement = prior_work.load_requirement(manifest, session_id)
        if (requirement is None or not requirement.get("required")
                or requirement.get("active_for_prompt") is False):
            return None
    except prior_work.PriorWorkError:
        # This feature is explicit-only. If no readable requirement can prove
        # that the current prompt opted into prior-work retrieval, an ordinary
        # write must not be converted into a global production gate.
        return None
    substantial, reason = substantial_tool_use(event)
    if not substantial:
        return None
    error = _receipt_error(manifest, session_id)
    if error is not None:
        return _pretool_deny(_guidance(f"{reason}; receipt: {error}", session_id))
    return None


def handle_stop(event: dict[str, Any]) -> dict[str, Any] | None:
    if event.get("stop_hook_active") is True:
        return None
    session_id = event.get("session_id")
    if not isinstance(session_id, str) or not session_id:
        return None
    try:
        manifest = _manifest()
        requirement = prior_work.load_requirement(manifest, session_id)
        if (requirement is None or not requirement.get("required")
                or requirement.get("active_for_prompt") is False):
            return None
        if requirement.get("status_only_stop") is True:
            marker_exists = _status_stop_marker(session_id).exists()
            prompt_id = _prompt_identity(event)
            prompt_matches = (
                prompt_id is not None
                and requirement.get("status_only_prompt_id") == prompt_id
            )
            prior_work.set_prompt_scope(
                manifest, session_id, active=True,
                expected_requirement=requirement,
                status_only_stop=False, status_only_prompt_id=None,
            )
            _clear_status_stop_marker(session_id)
            if marker_exists and prompt_matches:
                return None
            # The exception is bound to one prompt id and marker. If either is
            # missing or belongs to another turn, clear the stale state and fall
            # through to normal receipt validation instead of failing open.
        error = _receipt_error(manifest, session_id)
    except prior_work.PriorWorkError as error:
        return _stop_block(
            f"Prior Work Retrieval configuration/state failed: {error}. "
            "Repair it before finishing this substantial response."
        )
    if error is not None:
        return _stop_block(_guidance(f"final response; receipt: {error}", session_id))
    # This batch completed its obligation. A notification or later continuation
    # must not resurrect it when the old receipt ages out.
    prior_work.set_prompt_scope(manifest, session_id, active=False)
    return None


def handle_event(event: dict[str, Any]) -> dict[str, Any] | None:
    event_name = event.get("hook_event_name")
    if event_name == "UserPromptSubmit":
        return handle_user_prompt(event)
    if event_name == "PreToolUse":
        return handle_pre_tool(event)
    if event_name == "Stop":
        return handle_stop(event)
    return None


def selftest() -> None:
    with tempfile.TemporaryDirectory(prefix="prior-work-hook-") as name:
        root = Path(name)
        source = root / "source"
        source.mkdir()
        (source / "known.md").write_text("known existing contract\n", encoding="utf-8")
        manifest_path = root / "manifest.json"
        manifest_path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "state_dir": str(root / "state"),
                    "sources": [
                        {
                            "id": "docs",
                            "carrier": "docs",
                            "mode": "filesystem",
                            "root": str(source),
                            "includes": ["**/*.md"],
                            "authority": "project_ssot",
                            "required": True,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        old_manifest = os.environ.get("PRIOR_WORK_MANIFEST")
        os.environ["PRIOR_WORK_MANIFEST"] = str(manifest_path)
        try:
            prompt_event = {
                "hook_event_name": "UserPromptSubmit",
                "session_id": "selftest-session",
                "prompt": "以前做过类似系统，复用已有代码实现这个功能",
            }
            assert handle_event(prompt_event) is not None
            write_event = {
                "hook_event_name": "PreToolUse",
                "session_id": "selftest-session",
                "tool_name": "Write",
                "tool_input": {
                    "file_path": str(root / "formal.py"),
                    "content": "x = 1\n" * 30,
                },
            }
            assert handle_event(write_event) is not None
            manifest = _manifest()
            run = prior_work.retrieve(
                manifest,
                "Reuse the verified existing contract before writing new code.",
                ["known existing"],
                "reuse known contract",
                ["known existing"],
                "selftest-session",
                filesystem_scopes=[str(root)],
            )
            candidate = run["candidates"][0]
            prior_work.complete(
                manifest,
                run["run_id"],
                "selftest-session",
                [f"{candidate['candidate_id']}=reuse verified existing contract"],
                [],
                [],
                [],
                None,
            )
            assert handle_event(write_event) is None
            opt_out = {
                "hook_event_name": "UserPromptSubmit",
                "session_id": "selftest-session",
                "prompt": "这次不用查历史，跳过已有工作检索",
            }
            assert handle_event(opt_out) is None
            assert handle_event(write_event) is None
            stop_event = {
                "hook_event_name": "Stop",
                "session_id": "new-session",
                "stop_hook_active": False,
                "last_assistant_message": "- item\n" * 100,
            }
            # No requirement yet: Stop must not invent one from a long,
            # list-shaped final message.
            assert handle_event(stop_event) is None
            prior_work.mark_requirement(
                manifest,
                "new-session",
                prompt="Produce the requested implementation",
                trigger="required_prior_signal",
                required=True,
            )
            assert handle_event(stop_event) is not None
            stop_event["stop_hook_active"] = True
            assert handle_event(stop_event) is None
        finally:
            if old_manifest is None:
                os.environ.pop("PRIOR_WORK_MANIFEST", None)
            else:
                os.environ["PRIOR_WORK_MANIFEST"] = old_manifest
    print("prior-work hook selftest: OK")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--selftest", action="store_true")
    modes.add_argument("--install", action="store_true")
    modes.add_argument("--check-install", action="store_true")
    modes.add_argument(
        "--reclassify-requirement", metavar="EXACT_ID",
        help="Retire a current-execution false positive using its exact original UserPromptSubmit JSON on stdin",
    )
    parser.add_argument(
        "--keep-legacy-recall-hook",
        action="store_true",
        help="Do not remove the superseded recall-first-evidence handler",
    )
    args = parser.parse_args(argv)
    if args.selftest:
        selftest()
        return 0
    if args.install:
        install_hooks(
            check_only=False,
            remove_legacy_recall=not args.keep_legacy_recall_hook,
        )
        print(
            "Installed prior-work hooks for Claude and Codex. Run the profile "
            "settings synchronizer, then review/trust new Codex hook definitions "
            "once with /hooks."
        )
        return 0
    if args.check_install:
        current = install_hooks(
            check_only=True,
            remove_legacy_recall=not args.keep_legacy_recall_hook,
        )
        if current:
            print("Prior-work hook configuration is current.")
            return 0
        print("Prior-work hook configuration is missing or stale.", file=sys.stderr)
        return 1
    try:
        event = json.load(sys.stdin)
        if not isinstance(event, dict):
            raise TypeError("hook input must be a JSON object")
    except (json.JSONDecodeError, OSError, TypeError) as error:
        print(f"prior-work hook invalid input: {error}", file=sys.stderr)
        return 2
    if args.reclassify_requirement is not None:
        try:
            output = reclassify_requirement(event, args.reclassify_requirement)
        except prior_work.PriorWorkError as error:
            print(f"prior-work hook: {error}", file=sys.stderr)
            return 2
    else:
        output = handle_event(event)
    if output is not None:
        print(json.dumps(output, ensure_ascii=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
