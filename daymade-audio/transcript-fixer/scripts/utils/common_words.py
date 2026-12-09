#!/usr/bin/env python3
"""
Common Chinese Words Safety Check

Detects when a correction's from_text is a common Chinese word,
which would cause false positive replacements across transcripts.

This is the core defense against the "仿佛→反复" class of bugs:
valid corrections for one ASR model that corrupt correct text from better models.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Set

# Shapes that can never be a global rule, with or without --force. One predicate
# serves check_correction_safety (add time) and the import path; the people-roster
# loader carries a copy of the same rule (core/people_roster.py) — keep in sync.
HONORIFIC_SUFFIXES = ("老师", "老師", "总", "總")
UNFORCEABLE_CATEGORIES = frozenset({"numeric_text", "honorific_only"})

# SafetyWarning categories that mean "the FROM text is itself real text" — a
# common word, a very short (substring-prone) string, a substring of common
# words, or a string jieba decomposes into all-known words. CLI --add requires
# in-corpus calibration (--check-corpus --corpus <dir>) on the record for these
# shapes, and --force does not bypass that gate.
REAL_WORD_SHAPE_CATEGORIES = frozenset({
    "common_word", "both_common", "substring_collision", "valid_phrase", "short_text",
})


def _is_cjk_char(ch: str) -> bool:
    cp = ord(ch)
    return (0x3400 <= cp <= 0x4DBF or 0x4E00 <= cp <= 0x9FFF or 0xF900 <= cp <= 0xFAFF
            or 0x20000 <= cp <= 0x2EE5F or 0x2F800 <= cp <= 0x2FA1F or 0x30000 <= cp <= 0x323AF)


def unforceable_shape(from_text: str) -> Optional[str]:
    """Return ``numeric_text`` / ``honorific_only`` when the FROM (surrounding
    whitespace ignored) is a shape no rule may carry, else ``None``.

    A bare number matches timestamps, scores and prices in every transcript; a
    one-character surname plus 老师/老師/总/總 names everyone with that surname.
    Neither is a judgement call, so ``--force`` does not apply.
    """
    v = from_text.strip()
    if v and re.fullmatch(r"\d+", v):
        return "numeric_text"
    for suffix in HONORIFIC_SUFFIXES:
        if v.endswith(suffix) and len(v) == len(suffix) + 1 and _is_cjk_char(v[0]):
            return "honorific_only"
    return None

# jieba is an OPTIONAL enhancement used only by the audit-time "valid phrase"
# heuristic (is_likely_valid_phrase). It is advisory — it NEVER gates
# auto-application — so when jieba is absent the heuristic returns False and
# audit falls back to the structural checks. fix_transcription.py declares jieba
# in its PEP 723 inline deps so the shipped CLI always has it.
#
# jieba is loaded LAZILY because importing it builds the prefix dictionary,
# which adds ~0.2-0.5s to every CLI startup even for commands that never use it
# (e.g. --stage 1, --list). The first call to is_likely_valid_phrase() triggers
# the import.
import functools
import importlib.util
import re

_JIEBA_AVAILABLE = importlib.util.find_spec("jieba") is not None
_JIEBA_MODULE = None


def _get_jieba():
    """Lazy-load jieba on first use. Returns the module or None if unavailable."""
    global _JIEBA_AVAILABLE, _JIEBA_MODULE
    if _JIEBA_MODULE is None and _JIEBA_AVAILABLE:
        try:
            import jieba
            _JIEBA_MODULE = jieba
        except ImportError:
            _JIEBA_AVAILABLE = False
    return _JIEBA_MODULE


# High-frequency Chinese words that should NEVER be dictionary correction sources.
# These are words that appear correctly in normal Chinese text and replacing them
# would cause widespread collateral damage.
#
# Organized by category for maintainability. Not exhaustive -- the heuristic
# checks below catch additional cases.
#
# IMPORTANT: This list was curated from actual production false positives found
# in a 187-video transcription run (2026-03). Each entry caused real damage.

COMMON_WORDS_2CHAR: Set[str] = {
    # --- Production false positives (confirmed damage, 2026-03 run) ---
    # lifestyle domain
    "仿佛", "正面", "犹豫", "传说", "演技", "无果", "旗号", "应急", "正经",
    # lifestyle/beauty domain
    "保健", "内涵",
    # manufacturing domain
    "仅供", "供气", "出头", "几口",
    # lifestyle - previously disabled then re-confirmed
    "增加", "教育", "大一", "曲线", "分母",
    # various domains - discovered in manual review
    "两本", "初五", "数据", "力竭", "充于",
    # general/manufacturing/education - substring collision sources
    "被看", "天差", "亮亮", "金流",
    # caused substring issues in production
    "看见", "分钟",
    # --- High-frequency general vocabulary ---
    "我们", "他们", "你们", "这个", "那个", "什么", "怎么", "为什么",
    "可以", "因为", "所以", "但是", "虽然", "如果", "已经", "正在",
    "需要", "应该", "可能", "一定", "非常", "比较", "特别", "一般",
    "开始", "结束", "继续", "发展", "问题", "方法", "工作", "时间",
    "学习", "研究", "分析", "讨论", "了解", "知道", "觉得", "认为",
    "希望", "表示", "提出", "建议", "要求", "计划", "设计", "管理",
    "技术", "系统", "数据", "网络", "平台", "产品", "服务", "市场",
    "企业", "公司", "团队", "项目", "客户", "用户", "资源", "成本",
    "效果", "质量", "安全", "标准", "流程", "模式", "策略", "方案",
    "结构", "功能", "接口", "模块", "组件", "测试", "部署", "运维",
    "目标", "任务", "进度", "优化", "调整", "更新", "升级", "维护",
    "配置", "参数", "设置", "选项", "状态", "信息", "内容", "格式",
    "教育", "培训", "实践", "经验", "能力", "水平", "素质", "思维",
    "创新", "合作", "沟通", "交流", "反馈", "评估", "考核", "激励",
    # --- Common verbs and adjectives ---
    "实现", "完成", "处理", "解决", "执行", "操作", "运行", "启动",
    "关闭", "打开", "保存", "删除", "修改", "添加", "移除", "查看",
    "搜索", "过滤", "排序", "导入", "导出", "上传", "下载", "同步",
    "重要", "关键", "核心", "基本", "主要", "次要", "简单", "复杂",
    "明确", "清晰", "具体", "详细", "准确", "完整", "稳定", "灵活",
    # --- Domain terms that look like ASR errors but are valid ---
    "线数", "曲线", "分母", "正面", "旗号", "无果", "演技",
    # --- Common verb+一 patterns (打一个/来一个/做一下 etc.) ---
    # "打一" caused production false positive: "打一个锚" → "答疑个锚" (2026-04)
    "打一", "来一", "做一", "写一", "给一", "拉一", "开一", "看一",
    "跑一", "找一", "选一", "试一", "走一", "问一", "搞一", "聊一",
    # --- 2026-06 production false positives ---
    # Real common words that had been mis-added as correction sources and
    # silently corrupted clean transcripts: "多深"→"多申" hit "抓多深", and a
    # food word / its 3-char form (below) hit a project codename. Listing them
    # here makes --add block the bad rule, _assess_risk flag it high, and
    # --audit surface it — the three guards that all read ALL_COMMON_WORDS.
    "龙虾", "多深", "早生",
    # 2026-08 production corpus: all three appeared with their ordinary
    # meanings and were proposed/replaced as person or domain terms.
    "买买", "争论", "冲锋",
}

# Common 3+ character words that should also be protected.
# These serve dual purpose:
# 1. Never used as correction sources (same as 2-char words)
# 2. Used by DictionaryProcessor._is_inside_longer_word() to detect
#    when a short correction target is embedded inside a valid longer word
COMMON_WORDS_3PLUS: Set[str] = {
    "自动化", "智能化", "数字化", "信息化", "标准化", "规范化",
    "产线数", "服务器", "数据库", "操作系统", "人工智能", "机器学习",
    "深度学习", "自然语言", "计算机视觉", "强化学习",
    "区块链", "云计算", "大数据", "物联网", "互联网",
    # --- Production collision targets (longer words containing short false positives) ---
    # These must be here so _is_inside_longer_word() can detect them
    "产线数据", "现金流", "资金流", "现金流量", "资金流向",
    "被看见", "被看到", "被看作", "被看成", "被看好",
    "漂漂亮亮", "亮亮堂堂", "明明亮亮",
    "天差地别", "天差地远",
    "被看见", "没看见",
    "出头露面", "出头之日",
    "正月初五", "大年初五",
    "保健品", "保健操", "医疗保健",
    "文化内涵",
    "无果而终",
    # --- Common verb+一+量词 patterns (防止"打一"→X 类误纠) ---
    "打一个", "打一针", "打一下", "打一次", "打一把",
    "来一个", "来一下", "来一次", "来一杯",
    "做一个", "做一下", "做一次",
    "写一个", "写一下", "写一篇",
    "给一个", "看一下", "看一看", "看一遍",
    "跑一下", "跑一遍", "跑一次",
    "试一下", "试一试", "试一次",
    # --- Common Chinese idioms/phrases containing short words ---
    # These are needed to prevent idiom corruption
    "正面临", "正面对",
    "应急响应", "应急预案", "应急处理",
    "仅供参考", "仅供参阅",
    # --- 2026-06 production false positives (see COMMON_WORDS_2CHAR note) ---
    "小龙虾",
}

# Words that commonly contain other words as substrings.
# Key: the short word, Value: common words containing it.
# Used to warn about substring collision risk.
SUBSTRING_COLLISION_MAP: dict[str, list[str]] = {
    "线数": ["产线数据", "曲线数", "线数量"],
    "增加": ["新增加", "增加值"],
    "数据": ["大数据", "数据库", "数据集", "元数据"],
    "服务": ["服务器", "服务端", "微服务", "云服务"],
    "测试": ["单元测试", "集成测试", "压力测试", "测试用例"],
    "模型": ["大模型", "模型训练", "预训练模型"],
    "学习": ["学习率", "深度学习", "机器学习", "强化学习"],
    "正面": ["正面临", "正面对"],
    "应急": ["应急响应", "应急预案", "应急处理"],
    "无果": ["无果而终", "毫无果断"],
    # --- Production substring collision patterns (2026-03 manual review) ---
    # "线数" inside "产线数据" → corrupts to "产线束据"
    # (already covered above)
    # "金流" inside "现金流" → corrupts to "现现金流" (replacement contains match)
    "金流": ["现金流", "资金流", "资金流向", "现金流量"],
    # "被看" inside "被看见" → corrupts to "被砍见"
    "被看": ["被看见", "被看到", "被看作", "被看成", "被看好"],
    # "亮亮" inside "漂漂亮亮" → corrupts to "漂漂亮哥"
    "亮亮": ["漂漂亮亮", "亮亮堂堂", "明明亮亮"],
    # "天差" inside "天差地别" → corrupts idiom to "偏差地别"
    "天差": ["天差地别", "天差地远"],
    # "看见" inside longer phrases → substring collision risk
    "看见": ["被看见", "看见过", "没看见"],
    # "分钟" inside longer phrases → substring collision risk
    "分钟": ["几分钟", "十分钟", "三十分钟", "一分钟"],
    # "出头" common in phrases
    "出头": ["出头露面", "出头之日", "冒出头"],
    # "初五" common in date phrases
    "初五": ["正月初五", "大年初五"],
    # "保健" common in compound words
    "保健": ["保健品", "保健操", "医疗保健"],
    # "内涵" common in compound words
    "内涵": ["内涵段子", "文化内涵"],
    # "打一" common in verb+一+量词 (2026-04 production false positive)
    "打一": ["打一个", "打一针", "打一下", "打一次", "打一把"],
}

ALL_COMMON_WORDS: Set[str] = COMMON_WORDS_2CHAR | COMMON_WORDS_3PLUS


@dataclass
class SafetyWarning:
    """A warning about a potentially dangerous correction rule."""
    level: str          # "error" (should block) or "warning" (should confirm)
    category: str       # "common_word", "short_text", "substring_collision"
    message: str
    suggestion: str     # What to do instead


@functools.lru_cache(maxsize=4096)
def is_likely_valid_phrase(text: str) -> bool:
    """
    Advisory heuristic: does `text` look like a legitimate multi-char Chinese
    phrase (rather than ASR garble)? Surfaces the "4+ char real-word"
    false-positive class that the structural risk rules (length / confidence /
    280-word list) provably cannot catch — e.g. 济南大学→暨南大学,
    关税证明→完税证明, where from_text is itself valid text.

    Cached because it is called repeatedly during Stage 1 risk assessment.

    Returns True when every multi-char token jieba produces is a known
    dictionary word, i.e. the string decomposes cleanly into real words.

    IMPORTANT — ADVISORY ONLY at add-time; during Stage 1 it is used as one
    signal among several to promote 4+ char real phrases to medium risk in
    safe mode. It has known false positives (e.g. '语音是别' → '语音' + single
    chars, all-known → True even though it is garble), so it must NEVER be the
    sole gate for auto-application.
    """
    jieba = _get_jieba()
    if jieba is None or len(text) < 4:
        return False
    tokens = jieba.lcut(text)
    multi = [t for t in tokens if len(t) >= 2]
    if not multi:
        return False
    return all(jieba.dt.FREQ.get(t, 0) > 0 for t in multi)


def check_correction_safety(
    from_text: str,
    to_text: str,
    strict: bool = True,
) -> List[SafetyWarning]:
    """
    Check if a correction rule is safe to add to the dictionary.

    This is the main entry point. Returns a list of warnings/errors.
    Empty list = safe to add.

    Args:
        from_text: The text to be replaced (the "wrong" text)
        to_text: The replacement text (the "correct" text)
        strict: If True, common word matches are errors; if False, warnings

    Returns:
        List of SafetyWarning objects (empty = safe)
    """
    warnings: List[SafetyWarning] = []

    # Check 0: shapes no rule may carry (see unforceable_shape). Errors in every
    # mode and not overridable by --force: a bare number matches timestamps,
    # scores and prices everywhere (real incident 2026-09: a numeric
    # name-variant deferred 122 items in one rerun); a single surname plus an
    # honorific names everyone with that surname (real incident 2026-09-07).
    shape = unforceable_shape(from_text)
    if shape == "numeric_text":
        warnings.append(SafetyWarning(
            level="error",
            category="numeric_text",
            message=(
                f"'{from_text}' is a bare number. Numbers appear correctly as "
                f"timestamps, scores, prices and quantities in normal text, so "
                f"replacing them with '{to_text}' always produces false positives."
            ),
            suggestion=(
                "A number heard as a name/term needs a context rule scoped to the "
                "exact recurring phrase (a context-file trap), not a dictionary entry."
            ),
        ))
    elif shape == "honorific_only":
        warnings.append(SafetyWarning(
            level="error",
            category="honorific_only",
            message=(
                f"'{from_text}' is a single surname plus an honorific. It names "
                f"everyone with that surname, so replacing it with '{to_text}' "
                f"rewrites people who were named correctly."
            ),
            suggestion=(
                "Put the misheard token itself on the roster if it recurs, or scope "
                "the mapping to the exact recurring phrase as a context-file trap."
            ),
        ))

    # Check 1: Is from_text a known common word?
    if from_text in ALL_COMMON_WORDS:
        level = "error" if strict else "warning"
        warnings.append(SafetyWarning(
            level=level,
            category="common_word",
            message=(
                f"'{from_text}' is a common Chinese word that appears correctly "
                f"in normal text. Replacing it with '{to_text}' will cause "
                f"false positives across all transcripts."
            ),
            suggestion=(
                f"Use a context rule instead: add a regex pattern that matches "
                f"'{from_text}' only in the specific context where it's an ASR error. "
                f"Example: match '{from_text}' only when preceded/followed by specific characters."
            ),
        ))

    # Check 2: Is from_text very short (<=2 chars)?
    if len(from_text) <= 2:
        # Even if not in our common words list, 2-char Chinese words are risky
        if from_text not in ALL_COMMON_WORDS:
            # Not already flagged above -- add a length warning
            warnings.append(SafetyWarning(
                level="warning",
                category="short_text",
                message=(
                    f"'{from_text}' is only {len(from_text)} character(s). "
                    f"Short corrections have high false positive risk in Chinese "
                    f"because they match as substrings inside longer words."
                ),
                suggestion=(
                    f"Verify '{from_text}' is never a valid word in any context. "
                    f"If unsure, use a context rule with surrounding text patterns instead."
                ),
            ))

    # Check 3: Could from_text match as a substring inside common words?
    # This catches the "线数" matching inside "产线数据" bug.
    if from_text in SUBSTRING_COLLISION_MAP:
        collisions = SUBSTRING_COLLISION_MAP[from_text]
        warnings.append(SafetyWarning(
            level="error" if strict else "warning",
            category="substring_collision",
            message=(
                f"'{from_text}' is a substring of common words: "
                f"{', '.join(collisions)}. "
                f"Replacing '{from_text}' with '{to_text}' will corrupt these words."
            ),
            suggestion=(
                f"Use a context rule with negative lookahead/lookbehind to exclude "
                f"matches inside these common words. Example regex: "
                f"'(?<!产){from_text}(?!据)' to avoid matching inside '产线数据'."
            ),
        ))
    else:
        # Dynamic check: scan our common words for substring matches
        _check_dynamic_substring_collisions(from_text, to_text, warnings)

    # Check 4: Is from_text == to_text except for tone/similar sound?
    # (Catch obvious non-errors like 仿佛→反复 where both are valid words)
    if from_text in ALL_COMMON_WORDS and to_text in ALL_COMMON_WORDS:
        warnings.append(SafetyWarning(
            level="error" if strict else "warning",
            category="both_common",
            message=(
                f"Both '{from_text}' and '{to_text}' are common Chinese words. "
                f"This is almost certainly a false correction -- both forms are "
                f"valid in different contexts."
            ),
            suggestion=(
                f"This rule should NOT be in the dictionary. If '{from_text}' is "
                f"genuinely an ASR error in a specific domain, use a context rule "
                f"tied to that domain's vocabulary."
            ),
        ))

    # Check 5 (advisory, audit-focused): does from_text look like a valid
    # multi-char Chinese phrase? This catches the 4+ char real-word class the
    # structural rules miss (济南大学→暨南大学…). It is a WARNING, never an error,
    # because the jieba heuristic has false positives and must not block
    # legitimate 4+ char ASR-garble rules (巨升智能 etc. decompose with an OOV
    # token → not flagged). Skipped if the exact-word checks already flagged it.
    if not any(w.category in ("common_word", "both_common") for w in warnings):
        if is_likely_valid_phrase(from_text):
            warnings.append(SafetyWarning(
                level="warning",
                category="valid_phrase",
                message=(
                    f"'{from_text}' decomposes into all-known Chinese words (jieba), "
                    f"so it is likely valid text that appears correctly in normal "
                    f"transcripts. Replacing it with '{to_text}' risks corrupting "
                    f"clean text — the structural length/confidence rules cannot "
                    f"catch this class, so review it by hand."
                ),
                suggestion=(
                    f"If '{from_text}' is a genuine ASR error only in a specific "
                    f"context, convert it to a context rule. Otherwise disable it "
                    f"(--report-false-positive, or set is_active=0)."
                ),
            ))

    return warnings


def _check_dynamic_substring_collisions(
    from_text: str,
    to_text: str,
    warnings: List[SafetyWarning],
) -> None:
    """
    Check if from_text appears as a substring in any common word,
    where the common word is NOT the from_text itself.
    """
    if len(from_text) > 4:
        # Long enough that substring collisions are unlikely to be problematic
        return

    collisions: List[str] = []
    for word in ALL_COMMON_WORDS:
        if word == from_text:
            continue
        if from_text in word:
            collisions.append(word)

    if collisions:
        # Only show first 5 to avoid spam
        shown = collisions[:5]
        more = f" (and {len(collisions) - 5} more)" if len(collisions) > 5 else ""
        warnings.append(SafetyWarning(
            level="warning",
            category="substring_collision",
            message=(
                f"'{from_text}' appears inside {len(collisions)} common word(s): "
                f"{', '.join(shown)}{more}. "
                f"This replacement may cause collateral damage."
            ),
            suggestion=(
                f"Review whether '{from_text}→{to_text}' could corrupt any of "
                f"these words. Consider using a context rule instead."
            ),
        ))


def audit_corrections(
    corrections: dict[str, str],
) -> dict[str, List[SafetyWarning]]:
    """
    Audit all corrections in a dictionary for safety issues.

    Used by the --audit command.

    Args:
        corrections: Dict of {from_text: to_text}

    Returns:
        Dict of {from_text: [warnings]} for entries with issues.
        Entries with no issues are not included.
    """
    results: dict[str, List[SafetyWarning]] = {}

    for from_text, to_text in corrections.items():
        warnings = check_correction_safety(from_text, to_text, strict=False)
        if warnings:
            results[from_text] = warnings

    return results
