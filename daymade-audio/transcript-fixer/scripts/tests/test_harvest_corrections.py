"""Tests for scripts.harvest_corrections — native-pass -> trap-candidate harvest.

Use a fictional kite festival. Test CJK neighbors, glue characters,
unbroken Latin runs and bullet round trips through the real trap parser.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from harvest_corrections import (  # noqa: E402
    _bullet,
    _candidates_from_pair,
    _common_affixes,
    _expand,
    _keep,
    _latin_cut,
    _parses,
    _quote,
    harvest,
)


def _cands(raw: str, new: str) -> list[tuple[str, str]]:
    from harvest_corrections import _extract_pairs
    out = []
    for f, t in _extract_pairs(raw, new):
        out.extend(_candidates_from_pair(f, t))
    return out


class TestCandidateGranularity:
    """Use a fictional kite festival to test the seven extraction cases."""

    def test_two_entity_fixes_in_one_clause_split(self):
        got = _cands("拿星魁魁去风玲塔参加绘画课", "拿星盔去风铃塔参加绘画课")
        assert ("星魁魁", "星盔") in got
        assert ("风玲塔", "风铃塔") in got

    def test_neighbor_char_survives(self):
        got = _cands("这张画以星葵为主", "这张画以星盔为主")
        assert ("星葵", "星盔") in got
        assert ("葵", "盔") not in got
        assert ("以星葵", "以星盔") not in got

    def test_glue_char_vetoes_left_right_still_grows(self):
        # 去 is glue on the left; the completer 塔 on the right must win.
        got = _cands("去风玲塔观景", "去风铃塔观景")
        assert ("风玲塔", "风铃塔") in got
        assert ("去风玲", "去风铃") not in got

    def test_right_truncation_is_substring_consistent(self):
        got = _cands("地图上有月影岭谷的插画", "地图上有月映林谷的插画")
        assert ("月影岭", "月映林") in got  # 截短形：子串替换下自洽

    def test_mixed_span_trims_cjk_affixes(self):
        got = _cands("看纸鸢图册的封面", "看example的封面")
        assert ("纸鸢图册", "example") in got

    def test_latin_run_never_cut(self):
        got = _cands("颜色选paintbrush", "颜色选paintBrush")
        assert ("paintbrush", "paintBrush") in got
        assert ("aintbrush", "aintBrush") not in got

    def test_spoken_domain_span_kept_whole(self):
        got = _cands("sketches 点星葵园点org", "art.example.net")
        assert len(got) == 1
        f, t = got[0]
        assert "sketches" in f and "art" in t


class TestKeepFilter:
    def test_punct_only_dropped(self):
        assert not _keep("，", "。")
        assert not _keep("点", ".")

    def test_to_punct_dropped(self):
        assert not _keep("星盔园", "，")

    def test_identical_dropped(self):
        assert not _keep("abc", "abc")

    def test_overlong_dropped(self):
        assert not _keep("超" * 25, "短")
        assert not _keep("短", "超" * 25)

    def test_real_term_kept(self):
        assert _keep("星葵", "星盔")


class TestExpand:
    def test_grows_to_min_len(self):
        cnt = "恒阳科技".count
        assert _expand("阳", "央", "恒", "科技", cnt) == ("恒阳科", "恒央科")

    def test_glue_stops_growth(self):
        # 两侧都是黏着字时保持短形，不硬凑长度
        f, t = _expand("缺陷", "确幸", "的", "这个", lambda s: 0)
        assert f == "缺陷"

    def test_frequency_oracle_picks_recurring_side(self):
        # 彩风玲出现 1 次、风玲塔出现 3 次 → 向右扩展
        raw = "彩风玲塔。又说风玲塔。还是风玲塔。"
        f, t = _expand("风玲", "风铃", "彩", "塔", raw.count)
        assert (f, t) == ("风玲塔", "风铃塔")

    def test_frequency_oracle_left_when_left_dominant(self):
        raw = "星葵，星葵，葵为"
        f, t = _expand("葵", "盔", "星", "为", raw.count)
        assert (f, t) == ("星葵", "星盔")

    def test_tie_goes_left_deterministic(self):
        # 同分回退左侧（确定性兜底）——count=1 时语料无法判断哪侧邻居属于
        # 词，可能带出一个游离邻字，由裁决环节人工修齐（见 _expand docstring）
        f, t = _expand("阳", "央", "恒", "科技", lambda s: 1)
        assert (f, t) == ("恒阳科", "恒央科")


class TestLatinCut:
    def test_mid_run(self):
        assert _latin_cut("sketches", 3)

    def test_boundary_ok(self):
        assert not _latin_cut("sketches 点", 9)

    def test_common_affixes_reextend(self):
        p, s = _common_affixes("paintbrush", "paintBrush")
        assert p == 0  # 'b|B' 切进词内 → 回退到 0


class TestQuoteAndParses:
    def test_bare_unquoted(self):
        assert _quote("星葵") == "星葵"

    def test_space_backticked(self):
        assert _quote("win tale") == "`win tale`"

    def test_emitted_bullets_roundtrip(self):
        for f, t in [("星葵", "星盔"), ("`win tale`", "windtail"),
                     ("月影岭", "月映林")]:
            bullet = f"- **{_quote(f)} → {_quote(t)}** — cue"
            assert _parses(bullet), bullet


class TestHarvestEndToEnd:
    RAW = "我去风零塔画一个星葵的图，win tale 起飞了，星葵为主"
    NEW = "我去风铃塔画一个星盔的图，windtail 起飞了，星盔为主"

    def test_counts_and_fields(self):
        out, _ = harvest(self.RAW, self.NEW)
        by_from = {c["from"]: c for c in out}
        assert by_from["星葵"]["fixed"] == 2
        assert by_from["风零塔"]["to"] == "风铃塔"
        assert by_from["win tale"]["to"] == "windtail"
        assert by_from["星葵"]["raw_occurrences"] == 2
        assert by_from["星葵"]["remaining"] == 0

    def test_clustering_absorbs_wider_form(self):
        # sketches 点星葵园点 是 Latin 保护留下的宽形；并入窄形 星葵园点
        raw = "sketches 点星葵园点org，星葵园点"
        new = "art.example.net，example."
        out, _ = harvest(raw, new)
        by_from = {c["from"]: c for c in out}
        assert "星葵园点" in by_from
        assert not any("sketches" in f for f in by_from)
        assert by_from["星葵园点"]["fixed"] == 2

    def test_same_from_different_to_not_merged(self):
        # from 相同、to 不同 = 两个不同修正，各自呈现（分隔符不变才能切开）
        raw = "纸鸢图册，纸鸢图册"
        new = "example，example.com"
        out, _ = harvest(raw, new)
        tos = {c["to"] for c in out if c["from"] == "纸鸢图册"}
        assert tos == {"example", "example.com"}

    def test_multi_change_cjk_run_with_latin_target_stays_whole(self):
        # 已知边界：一个 CJK run 内两处改动且目标是 Latin 时无法切分
        # （old 侧是单个 token），整段作为一条候选呈现，交给人工裁决
        out, _ = harvest("纸鸢图册和纸鸢图册", "example和example.com")
        assert len(out) == 1
        assert out[0]["from"] == "纸鸢图册和纸鸢图册"

    def test_remaining_flagged(self):
        out, _ = harvest("code 和 code", "Code 和 code")
        code = next(c for c in out if c["from"] == "code")
        assert code["remaining"] == 1


class TestTermFiltering:
    """Check parsing, alignment, and filtering of synthetic terms."""

    def test_cross_paragraph_fused_region_recovers_term(self):
        # HIGH-1：实体+标点+段落相邻修改熔合，term 对必须回收、不产生
        # 含换行的不可解析 bullet（原形态 exit 2 杀全批）
        out, _ = harvest("星葵。\n\n新话题开始", "星盔，旧话题结束")
        froms = [c["from"] for c in out]
        assert "星葵" in froms
        assert all("\n" not in f for f in froms)

    def test_bare_numbers_dropped(self):
        # HIGH-3：星数/日期/展品号修正是数据不是词汇
        for raw, new in [("画了 3 颗星", "画了 2 颗星"),
                         ("日期 21 号", "日期 22 号"),
                         ("展品号 401 待挂", "展品号 402 待挂")]:
            out, _ = harvest(raw, new)
            assert not any(c["from"].isdigit() for c in out), raw

    def test_slash_pair_dropped(self):
        # MED-6：/ 在 FROM 会被 parser 拆成多 variant，无法表达 → 丢弃
        out, _ = harvest("接口是 API/SDK 两套", "接口是 REST-GRPC 两套")
        assert not any("/" in c["from"] for c in out)

    def test_substring_fusion_dropped(self):
        # MED-5 变体：插入型错位（你好→你好世界）不是替换修正
        out, _ = harvest("他说：你好，世界。", "他说：你好世界。")
        assert not any(c["from"] == "你好" for c in out)

    def test_phantom_alignment_dropped(self):
        # MED-5：TO 在 raw 已存在 + FROM 在 corrected 残留 = 对齐幻影
        out, _ = harvest("他说：你好，世界。然后走了；真的。",
                         "他说：你好世界，然后走了；真的。")
        assert not any(c["to"] == "然后走了" for c in out)

    def test_fragmentation_converges(self):
        # MED-7：同一 trap 的不同左邻字不再碎裂，计数合并到高频形
        out, _ = harvest("彩风玲塔在用。又说风玲塔。还是风玲塔。",
                         "彩风铃塔在用。又说风铃塔。还是风铃塔。")
        top = out[0]
        assert (top["from"], top["to"]) == ("风玲塔", "风铃塔")
        assert top["fixed"] == 3

    def test_trailing_punct_stripped(self):
        # LOW-12：口述域名修正的 TO 不带游离句号
        out, _ = harvest("sketches 点纸鸢图册点org。", "art.example.net。")
        assert all(not c["to"].endswith(".") for c in out)

    def test_bare_cjk_marked(self):
        # MED-8：两侧黏着字扩不动的裸形被标记（--write 跳过）
        out, _ = harvest("它的缺陷。", "它的确幸。")
        bare = [c for c in out if c["bare"]]
        assert any(c["from"] == "缺陷" for c in bare)

    def test_dropped_count_reported(self):
        _, dropped = harvest("画了 3 颗星", "画了 2 颗星")
        assert dropped >= 1

    def test_end_to_end_punct_only_yields_nothing(self):
        # 审阅指出的集成层缺口：纯标点修改端到端必须零候选
        out, _ = harvest("他说：你好，世界。然后走了；真的。第二段，没什么。",
                         "他说：你好世界，然后走了；真的。第二段，没什么。")
        assert out == []


class TestCandidateRendering:
    """二轮审阅（修复引入的新问题）回归网。"""

    def test_partially_fixed_real_trap_survives(self):
        # R2-HIGH-1：部分修复 + 正确形在 raw 预存在 = 真 trap，必须存活
        # （旧幻影过滤把它和「残留>0 要 surfaced」的设计一起杀死）
        out, _ = harvest("风玲塔开灯。风铃塔不错。风玲塔也行。",
                         "风铃塔开灯。风铃塔不错。风玲塔也行。")
        assert any(c["from"] == "风玲塔" and c["remaining"] == 1 for c in out)

    def test_long_latin_quoted_no_exit2(self):
        # R2-HIGH-2：13-24 字 Latin 候选加反引号走 explicit-literal 路径，
        # 产出的每条 bullet 都能过真 parser（不再触发 exit 2）
        out, _ = harvest("选watercolorpen涂色", "选sketchingbrush涂色")
        assert out and all(_parses(_bullet(c["from"], c["to"], "cue")) for c in out)

    def test_to_interior_punct_rejected(self):
        # R2-HIGH-2 触发形 2：TO 含句读 → parser 硬拒 → 提前在 _keep 丢弃
        out, _ = harvest("他说axc了", "他说a。b了")
        assert not any("。" in c["to"] for c in out)

    def test_verb_glue_blocked(self):
        # R2-HIGH-3：用 已入黏着字集——用风玲→用风铃 不再生成，右补全胜出
        out, _ = harvest("我说用风玲塔当背景", "我说用风铃塔当背景")
        assert any(c["from"] == "风玲塔" for c in out)
        assert not any(c["from"] == "用风玲" for c in out)

    def test_bare_never_absorbs_good(self):
        # R2-MED-4：裸形不作吸收方——好候选与裸形并列呈现，不被吞
        out, _ = harvest("它的缺陷很大。画面以星葵为主。",
                         "它的确幸很大。画面以星盔为主。")
        froms = [c["from"] for c in out]
        assert "星葵" in froms

    def test_dedup_symmetric_containment(self):
        # R2-LOW-6：已知宽 trap 也吞窄候选（恒阳科技 覆盖 恒阳）
        import tempfile, subprocess
        with tempfile.TemporaryDirectory() as d:
            ctx = f"{d}/ctx.md"
            with open(ctx, "w") as fh:
                fh.write("- **恒阳科技 → 恒央科技** — 已有\n")
            raw_f, new_f = f"{d}/r.md", f"{d}/n.md"
            with open(raw_f, "w") as fh:
                fh.write("他说恒阳的事。")
            with open(new_f, "w") as fh:
                fh.write("他说恒央的事。")
            r = subprocess.run(
                ["uv", "run", "scripts/harvest_corrections.py", raw_f, new_f,
                 "--context-file", ctx],
                capture_output=True, text=True,
                cwd=str(Path(__file__).resolve().parent.parent.parent))
            assert "恒阳" not in r.stdout or "已跳过 context 已有 trap" in r.stdout

    def test_split_fused_recovers_and_no_unparsable(self):
        # R2-MED-5 补充：fused 区域的每条产出 bullet 都必须可解析
        out, _ = harvest("星葵。\n\n新话题开始", "星盔，旧话题结束")
        assert out and all(_parses(_bullet(c["from"], c["to"], "cue")) for c in out)


class TestUnrenderablePairs20260905:
    """One transcript vendor redacts brand names as `***`; diffed against the
    real word that produced a `*** → 公众号` candidate whose FROM the bullet
    grammar cannot carry (`*` is the bold delimiter, and _BOLD_TRAP rejects
    it on either side even inside backticks). The self-check caught the
    unparseable bullet — and aborted the WHOLE harvest, so every other
    candidate from the same two-hour transcript went unprinted."""

    def test_side_without_lexical_content_dropped(self):
        assert not _keep("***", "公众号")
        assert not _keep("公众号", "***")
        assert not _keep("……", "等等")

    def test_lexical_content_is_script_agnostic(self):
        """Row 15 of the 2026-09-05 review: the lexical test must not be
        narrower than the parser. Fullwidth Latin, hangul, kana and CJK
        compatibility ideographs are real ASR output and still render."""
        assert _keep("ＡＩ", "AI") is True
        assert _keep("삼성", "三星") is True
        assert _keep("ソニー", "索尼") is True
        assert _keep("﨑", "崎") is True
        assert _keep("……", "公众号") is False
        assert _keep("→", "公众号") is False

    def test_star_on_either_side_dropped(self):
        assert not _keep("a*b", "abc公司")
        assert not _keep("abc公司", "a*b")

    def test_mask_pair_no_longer_hides_the_real_candidate(self):
        raw = "在微信的***里面有一篇文章，巨神智能怎么样。又有人说巨神智能好。"
        cor = "在微信的公众号里面有一篇文章，具身智能怎么样。又有人说具身智能好。"
        cands, _ = harvest(raw, cor)
        pairs = [(c["from"], c["to"]) for c in cands]
        assert ("***", "公众号") not in pairs
        assert any(f.startswith("巨神") and t.startswith("具身") for f, t in pairs)

    def _run_main(self, tmp_path, monkeypatch, capsys, extra=()):
        import harvest_corrections as hc
        raw = tmp_path / "raw.md"
        cor = tmp_path / "cor.md"
        raw.write_text("巨神智能怎么样。巨神智能好。星魁魁去参展。", encoding="utf-8")
        cor.write_text("具身智能怎么样。具身智能好。星盔去参展。", encoding="utf-8")
        real_parses = hc._parses
        # Simulate a future generator gap: one candidate cannot be rendered.
        monkeypatch.setattr(hc, "_parses",
                            lambda b: False if "星魁魁" in b else real_parses(b))
        monkeypatch.setattr(sys, "argv",
                            ["harvest_corrections.py", str(raw), str(cor), *extra])
        rc = hc.main()
        out, err = capsys.readouterr()
        return rc, out, err

    def test_unrenderable_bullet_is_excluded_not_fatal(self, tmp_path, monkeypatch, capsys):
        rc, out, err = self._run_main(tmp_path, monkeypatch, capsys)
        assert rc == 0
        bullet_lines = [ln for ln in out.splitlines() if ln.startswith("- **")]
        assert any("具身" in ln for ln in bullet_lines)      # the survivor is still delivered
        assert not any("星魁魁" in ln for ln in bullet_lines)  # the excluded pair is not a candidate
        assert "星魁魁" in err                                  # ...but it is reported, not swallowed

    def test_unrenderable_bullet_listed_in_json(self, tmp_path, monkeypatch, capsys):
        import json
        rc, out, err = self._run_main(tmp_path, monkeypatch, capsys, extra=("--json",))
        assert rc == 0
        data = json.loads(out)
        assert [c["from"] for c in data["candidates"]] and all(
            c["from"] != "星魁魁" for c in data["candidates"])
        assert any("星魁魁" in b for b in data["unrenderable"])
        assert all("星魁魁" not in b for b in data["bullets"])


class TestLedgerProjectionAtTheReadSite:
    """`remaining` must not count the corrected file's own correction ledger.

    A native pass records what it fixed in `asr_note: 星魁=星葵`. That line
    quotes the OLD form, so a raw `corrected.count(old)` is > 0 on a file that
    is in fact clean — and harvest prints 「残留 N」, i.e. "本轮没修干净",
    sending the operator back to a transcript with nothing left to fix.
    Measured 2026-09-01: 8 of 11 candidates carried that false warning
    (independent-review-20260831, "harvest 走同一个投影").
    """

    RAW = (
        "---\ntitle: 讨论\n---\n\n画布上的星魁很醒目。\n把星魁涂成红色。\n"
    )
    CORRECTED = (
        "---\ntitle: 讨论\n"
        "asr_note: 星魁=星葵\n"
        "---\n\n画布上的星葵很醒目。\n把星葵涂成红色。\n"
    )

    def _run(self, tmp_path, raw_text, corrected_text):
        import json as _json
        import harvest_corrections as hc
        raw_p = tmp_path / "raw.md"
        cor_p = tmp_path / "corrected.md"
        raw_p.write_text(raw_text, encoding="utf-8")
        cor_p.write_text(corrected_text, encoding="utf-8")
        argv = sys.argv
        sys.argv = ["harvest", str(raw_p), str(cor_p), "--json"]
        try:
            import io, contextlib
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = hc.main()
            return rc, buf.getvalue()
        finally:
            sys.argv = argv

    def test_ledger_citation_does_not_inflate_remaining(self, tmp_path):
        import json as _json
        rc, out = self._run(tmp_path, self.RAW, self.CORRECTED)
        assert rc == 0
        payload = _json.loads(out)
        rows = payload if isinstance(payload, list) else payload.get("candidates", [])
        assert rows, "the 星魁→星葵 fix should still be harvested"
        for row in rows:
            assert row["remaining"] == 0, (
                f"{row['from']}→{row['to']} reported 残留 "
                f"{row['remaining']} from the asr_note ledger alone")

    def test_ledger_only_delta_is_not_a_correction(self, tmp_path):
        """If the ONLY difference is the ledger line, there is nothing to harvest."""
        import json as _json
        corrected_ledger_only = self.RAW.replace(
            "---\n\n", "asr_note: 星魁=星葵\n---\n\n", 1)
        rc, out = self._run(tmp_path, self.RAW, corrected_ledger_only)
        assert rc == 0
        # The projection leaves the bare `asr_note:` key (only its value is
        # stripped), so the two texts are not byte-identical and the early
        # exit does not fire — but nothing may be harvested from a ledger line.
        payload = _json.loads(out)
        assert payload["candidates"] == [], payload
        assert payload["bullets"] == [], payload
