"""Tests for core.review_queue — the persistent review queue.

These started life as an adversarial validation battery run against real-shaped
payloads (CJK text, embedded quotes, trailing spaces) rather than synthetic
ASCII: the failure modes this module guards against (anchor drift, ambiguous
edits, partial application) only show up with realistic data.

Covers:
  * enqueue: normalization, priority-by-kind, dedupe (any status), temp-dir skip
  * resolve: accept with explicit action pack (file_edit + dict_add),
    convenience-default file_edit, override retargeting, guard rails
    (no suggestion / missing override text)
  * fail-closed: anchor drift -> ReAnchorNeeded, item stays pending, file untouched
  * validate-all-first atomicity: one bad action vetoes the whole pack
  * ambiguity: multiple anchor occurrences without a line hint are refused
  * reopen: file edits reverted, dict_add explicitly NOT auto-reverted
  * window disambiguation: the hinted line's occurrence wins over an earlier
    in-window look-alike (regression test for a fixed first-match bug)
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

import cli.commands as commands_module

from core.review_queue import (  # noqa: E402
    ReAnchorNeeded,
    ReviewQueue,
    ReviewQueueError,
    is_temp_path,
    validate_actions,
)

SCHEMA_PATH = Path(__file__).parent.parent / "core" / "schema.sql"


def test_same_line_repeated_span_is_not_the_first_match():
    text = "先读旧词，再校对旧词。\n"
    with pytest.raises(ReAnchorNeeded, match="more than once"):
        ReviewQueue._locate_anchor(text, "旧词", 1, text.strip())


def test_same_line_unique_context_selects_second_occurrence():
    text = "先读旧词，再校对旧词。\n"
    offset = ReviewQueue._locate_anchor(text, "旧词", 1, "再校对旧词。")
    assert offset == text.rindex("旧词")


def test_same_line_unique_span_still_works():
    text = "先读说明，再校对旧词。\r\n"
    assert ReviewQueue._locate_anchor(text, "旧词", 1, text.strip()) == text.index("旧词")


def test_overlapping_same_line_span_refuses_ambiguous_context():
    with pytest.raises(ReAnchorNeeded, match="more than once"):
        ReviewQueue._locate_anchor("哈哈哈\n", "哈哈", 1, "哈哈哈")


def test_overlapping_span_verdict_preserves_transcript_and_pending(queue, tmp_path):
    target = tmp_path / "overlap.txt"
    before = "哈哈哈\r\n".encode("utf-8")
    target.write_bytes(before)
    item_id = queue.enqueue([{"file": str(target), "line": 1, "original": "哈哈",
                              "suggested": "笑声", "context": "哈哈哈"}])["added"][0]
    with pytest.raises(ReAnchorNeeded, match="more than once"):
        queue.resolve(item_id, "accepted")
    assert target.read_bytes() == before
    assert queue.get(item_id).status == "pending"


def test_repeated_span_refusal_preserves_transcript_and_pending_verdict(queue, tmp_path):
    target = tmp_path / "same-line.txt"
    before = "先读旧词，再校对旧词。\r\n".encode("utf-8")
    target.write_bytes(before)
    item_id = queue.enqueue([{"file": str(target), "line": 1, "original": "旧词",
                              "suggested": "新词", "context": before.decode().strip()}])["added"][0]
    with pytest.raises(ReAnchorNeeded, match="more than once"):
        queue.resolve(item_id, "accepted")
    assert target.read_bytes() == before
    assert queue.get(item_id).status == "pending"


def test_unique_context_verdict_changes_only_the_selected_same_line_occurrence(queue, tmp_path):
    target = tmp_path / "same-line.txt"
    target.write_text("先读旧词，再校对旧词。", encoding="utf-8")
    item_id = queue.enqueue([{"file": str(target), "line": 1, "original": "旧词",
                              "suggested": "新词", "context": "再校对旧词。"}])["added"][0]
    queue.resolve(item_id, "accepted")
    assert target.read_text(encoding="utf-8") == "先读旧词，再校对新词。"
    assert queue.get(item_id).status == "accepted"


def test_same_line_distinct_contexts_survive_and_reruns_dedupe(queue, tmp_path):
    target = tmp_path / "occurrences.txt"
    target.write_text("先读 actor，再校对 actor；查看 actual，再解释 actual。", encoding="utf-8")
    items = [
        {"file": str(target), "line": 1, "original": old, "suggested": new,
         "context": context}
        for old, new, context in [
            ("actor", "agent", "先读 actor"), ("actor", "agent", "校对 actor"),
            ("actual", "action", "查看 actual"), ("actual", "action", "解释 actual"),
        ]
    ]
    result = queue.enqueue(items)
    assert len(result["added"]) == 4
    assert queue.enqueue(items)["skipped_duplicates"] == 4
    for item_id in result["added"]:
        queue.resolve(item_id, "accepted")
    assert target.read_text(encoding="utf-8") == "先读 agent，再校对 agent；查看 action，再解释 action。"
    assert queue.enqueue(items)["skipped_duplicates"] == 4


@pytest.mark.parametrize("reverse", [False, True])
def test_context_offset_selects_each_span_and_survives_sibling_edit(queue, tmp_path, reverse):
    target = tmp_path / "offsets.txt"
    text = "先读 actor，再校对 actor。"
    target.write_bytes((text + "\r\n").encode())
    items = [{"file": str(target), "line": 1, "original": "actor", "suggested": "agentic",
              "context": text, "context_offset": p}
             for p in (text.index("actor"), text.rindex("actor"))]
    result = queue.enqueue(items)
    assert len(result["added"]) == 2
    assert queue.enqueue(items)["skipped_duplicates"] == 2
    order = result["added"][::-1] if reverse else result["added"]
    queue.resolve(order[0], "accepted")
    expected = "先读 actor，再校对 agentic。" if reverse else "先读 agentic，再校对 actor。"
    assert target.read_bytes() == (expected + "\r\n").encode()
    assert queue.get(order[1]).status == "pending"
    queue.resolve(order[1], "accepted")
    assert target.read_bytes() == "先读 agentic，再校对 agentic。\r\n".encode()


@pytest.mark.parametrize("offset", [-1, True, "3", 999, 0, "", [], {}])
def test_invalid_context_offset_is_not_silently_ignored(queue, transcript, offset):
    with pytest.raises(ReviewQueueError, match="context_offset"):
        queue.enqueue([_item(transcript, context="今天我们请到了王晓明老师来讲课。", context_offset=offset)])
    assert queue.list_items() == []


def test_legacy_missing_and_null_offsets_keep_decisions(queue, transcript):
    raw = _item(transcript)
    item_id = queue.enqueue([raw])["added"][0]
    queue.resolve(item_id, "kept_original", note="keep this utterance")
    assert queue.enqueue([{**raw, "context_offset": None}])["skipped_duplicates"] == 1
    item = queue.get(item_id)
    assert item.status == "kept_original"
    assert item.decision_note == "keep this utterance"


def test_offset_schema_upgrade_preserves_historical_row(db_path, fake_tempdir):
    with sqlite3.connect(db_path) as conn:
        conn.execute("ALTER TABLE review_items DROP COLUMN context_offset")
        conn.execute("INSERT INTO review_items (source, original_text, status, decision_note) "
                     "VALUES ('manual', 'actor', 'kept_original', 'keep this utterance')")
    upgraded = ReviewQueue(db_path)
    assert upgraded.get(1).context_offset is None
    assert upgraded.get(1).status == "kept_original"
    assert upgraded.get(1).decision_note == "keep this utterance"
    assert upgraded.enqueue([{"original": "actor"}])["skipped_duplicates"] == 1
    assert ReviewQueue(db_path).get(1).decision_note == "keep this utterance"


def test_legacy_ambiguous_row_does_not_swallow_distinct_context(queue, tmp_path):
    target = tmp_path / "legacy.txt"
    target.write_text("先读 actor，再校对 actor。", encoding="utf-8")
    raw = {"file": str(target), "line": 1, "original": "actor", "suggested": "agent"}
    old_id = queue.enqueue([raw])["added"][0]
    queue.resolve(old_id, "kept_original")
    added = queue.enqueue([{**raw, "context": "再校对 actor。"}])["added"]
    assert len(added) == 1
    assert queue.get(old_id).status == "kept_original"
    queue.resolve(added[0], "accepted")
    assert target.read_text(encoding="utf-8") == "先读 actor，再校对 agent。"


def test_different_contexts_for_same_occurrence_dedupe(queue, tmp_path):
    target = tmp_path / "same-slot.txt"
    target.write_text("先读 actor，再校对 actor。", encoding="utf-8")
    raw = {"file": str(target), "line": 1, "original": "actor", "suggested": "agent"}
    assert len(queue.enqueue([{**raw, "context": "再校对 actor。"}])["added"]) == 1
    assert queue.enqueue([{**raw, "context": "校对 actor"}])["skipped_duplicates"] == 1


def test_selected_slot_hand_edit_does_not_consume_sibling(queue, tmp_path):
    target = tmp_path / "hand-edit.txt"
    text = "先读 actor，再校对 actor。"
    target.write_text(text, encoding="utf-8")
    item_id = queue.enqueue([{"file": str(target), "line": 1, "original": "actor",
                              "suggested": "agent", "context": text,
                              "context_offset": text.index("actor")}])["added"][0]
    edited = text.replace("actor", "agent", 1)
    target.write_text(edited, encoding="utf-8")
    queue.resolve(item_id, "accepted")
    assert queue.get(item_id).apply_log[0]["skipped"]
    assert target.read_text(encoding="utf-8") == edited


def test_reanchor_keeps_selected_same_line_slot_and_does_not_collide_with_sibling(queue, tmp_path):
    target = tmp_path / "reanchor-slot.txt"
    text = "先读 actor，再校对 actor。"
    target.write_text(text, encoding="utf-8")
    items = [{"file": str(target), "line": 1, "original": "actor", "suggested": "agent",
              "context": text, "context_offset": p}
             for p in (text.index("actor"), text.rindex("actor"))]
    first, second = queue.enqueue(items)["added"]
    target.write_text("标题\n" * 5 + text, encoding="utf-8")
    queue.reanchor(second)
    assert queue.get(second).line_number == 6
    assert queue.get(second).context_offset == text.rindex("actor")
    queue.reanchor(first)
    queue.resolve(second, "accepted")
    assert target.read_text(encoding="utf-8") == "标题\n" * 5 + "先读 actor，再校对 agent。"
    queue.resolve(first, "accepted")
    assert target.read_text(encoding="utf-8") == "标题\n" * 5 + "先读 agent，再校对 agent。"


def test_legacy_row_can_gain_a_verified_slot_without_changing_verdict(queue, tmp_path):
    target = tmp_path / "legacy-repair.txt"
    text = "先读 actor，再校对 actor。"
    target.write_text(text, encoding="utf-8")
    raw = {"file": str(target), "line": 1, "original": "actor", "suggested": "agent", "context": text}
    item_id = queue.enqueue([raw])["added"][0]
    with pytest.raises(ReAnchorNeeded):
        queue.resolve(item_id, "accepted")
    queue.reanchor(item_id, context_offset=text.rindex("actor"))
    assert queue.get(item_id).status == "pending"
    assert queue.get(item_id).context_offset == text.rindex("actor")
    assert target.read_text(encoding="utf-8") == text
    assert queue.enqueue([{**raw, "context_offset": text.rindex("actor")}])["skipped_duplicates"] == 1
    assert len(queue.enqueue([{**raw, "context_offset": text.index("actor")}])["added"]) == 1
    queue.resolve(item_id, "accepted")
    assert target.read_text(encoding="utf-8") == "先读 actor，再校对 agent。"


def test_invalid_reanchor_slot_preserves_row_and_file(queue, tmp_path):
    target = tmp_path / "bad-repair.txt"
    text = "先读 actor，再校对 actor。"
    target.write_text(text, encoding="utf-8")
    item_id = queue.enqueue([{"file": str(target), "line": 1, "original": "actor",
                              "suggested": "agent", "context": text}])["added"][0]
    before = queue.get(item_id).to_dict()
    with pytest.raises(ReviewQueueError, match="context_offset"):
        queue.reanchor(item_id, context_offset=0)
    assert queue.get(item_id).to_dict() == before
    assert target.read_text(encoding="utf-8") == text


def test_selected_slot_without_neighbours_never_retargets_survivor(queue, tmp_path):
    target = tmp_path / "neighbours.txt"
    target.write_text("actor actor", encoding="utf-8")
    item_id = queue.enqueue([{"file": str(target), "line": 1, "original": "actor",
                              "suggested": "agent", "context": "actor actor", "context_offset": 0}])["added"][0]
    target.write_text("agent actor", encoding="utf-8")
    with pytest.raises(ReAnchorNeeded, match="neighbours"):
        queue.resolve(item_id, "accepted")
    assert target.read_text(encoding="utf-8") == "agent actor"
    assert queue.get(item_id).status == "pending"


def test_offset_zero_and_override_keep_other_occurrence(queue, tmp_path):
    target = tmp_path / "zero.txt"
    text = "actor 是开头，另一个 actor 是结尾。"
    target.write_text(text, encoding="utf-8")
    item_id = queue.enqueue([{"file": str(target), "line": 1, "original": "actor",
                              "suggested": "agent", "context": text,
                              "context_offset": 0}])["added"][0]
    queue.resolve(item_id, "overridden", override_to="agentic")
    assert target.read_text(encoding="utf-8") == "agentic 是开头，另一个 actor 是结尾。"


def test_context_offset_drift_refuses_without_writing(queue, tmp_path):
    target = tmp_path / "drifted.txt"
    text = "先读 actor，再校对 actor。"
    target.write_text(text, encoding="utf-8")
    item_id = queue.enqueue([{"file": str(target), "line": 1, "original": "actor",
                              "suggested": "agent", "context": text,
                              "context_offset": text.rindex("actor")}])["added"][0]
    drifted = "先读 actor，段落已经重写。"
    target.write_text(drifted, encoding="utf-8")
    with pytest.raises(ReAnchorNeeded):
        queue.resolve(item_id, "accepted")
    assert target.read_text(encoding="utf-8") == drifted
    assert queue.get(item_id).status == "pending"


def test_long_context_selected_slot_drift_never_retargets_first(queue, tmp_path):
    target = tmp_path / "long-drift.txt"
    text = "先读 actor，" + "中" * 90 + "再校对 actor。"
    target.write_text(text, encoding="utf-8")
    item_id = queue.enqueue([{"file": str(target), "line": 1, "original": "actor",
                              "suggested": "agent", "context": text,
                              "context_offset": text.rindex("actor")}])["added"][0]
    drifted = text[:text.rindex("actor")] + "other。"
    target.write_text(drifted, encoding="utf-8")
    with pytest.raises(ReAnchorNeeded):
        queue.resolve(item_id, "accepted")
    assert target.read_text(encoding="utf-8") == drifted
    assert queue.get(item_id).status == "pending"


def test_long_context_selected_slot_keeps_healthy_sibling_independent(queue, tmp_path):
    target = tmp_path / "long-healthy.txt"
    text = "先读 actor，" + "中" * 90 + "再校对 actor。"
    target.write_text(text, encoding="utf-8")
    ids = queue.enqueue([{"file": str(target), "line": 1, "original": "actor",
                          "suggested": "agentic", "context": text, "context_offset": offset}
                         for offset in (text.index("actor"), text.rindex("actor"))])["added"]
    assert len(ids) == 2
    queue.resolve(ids[1], "accepted")
    assert target.read_text(encoding="utf-8") == text[:text.rindex("actor")] + "agentic。"
    assert queue.get(ids[0]).status == "pending"
    queue.resolve(ids[0], "accepted")
    assert target.read_text(encoding="utf-8") == text.replace("actor", "agentic")


def test_long_context_drift_cannot_reanchor_or_dedupe_survivor(queue, tmp_path):
    target = tmp_path / "long-reanchor.txt"
    text = "先读 actor，" + "中" * 90 + "再校对 actor。"
    target.write_text(text, encoding="utf-8")
    raw = {"file": str(target), "line": 1, "original": "actor", "suggested": "agent"}
    item_id = queue.enqueue([{**raw, "context": text,
                              "context_offset": text.rindex("actor")}])["added"][0]
    before = queue.get(item_id).to_dict()
    drifted = text[:text.rindex("actor")] + "other。"
    target.write_text(drifted, encoding="utf-8")
    with pytest.raises(ReAnchorNeeded):
        queue.reanchor(item_id)
    assert queue.get(item_id).to_dict() == before
    assert len(queue.enqueue([{**raw, "context": "先读 actor，"}])["added"]) == 1
    assert target.read_text(encoding="utf-8") == drifted


@pytest.fixture
def fake_tempdir(tmp_path: Path, monkeypatch) -> Path:
    """Redirect the temp-dir boundary is_temp_path() checks against.

    On macOS, pytest's tmp_path itself lives under tempfile.gettempdir()
    (/private/var/folders/...), so every file-anchored fixture would be
    skipped as a "temp staging copy" — the guard working exactly as designed,
    just aimed at the test harness. Pointing the boundary at a subdirectory
    keeps the semantics testable and the rest of tmp_path "durable"."""
    fake = tmp_path / "faketmp"
    fake.mkdir()
    import core.review_queue as rq

    monkeypatch.setattr(rq.tempfile, "gettempdir", lambda: str(fake))
    return fake


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "corrections.db"
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def dict_calls() -> list[tuple]:
    return []


@pytest.fixture
def queue(db_path: Path, dict_calls: list, fake_tempdir: Path) -> ReviewQueue:
    def dict_add(from_text: str, to_text: str, domain: str, note: str) -> None:
        dict_calls.append((from_text, to_text, domain, note))

    return ReviewQueue(db_path, dict_add_fn=dict_add)


def _identical_repoint_case(queue, tmp_path):
    source = tmp_path / "source file.md"
    target = tmp_path / "published file.md"
    other = tmp_path / "other context.md"
    other.write_text("## Notes\n", encoding="utf-8")
    original = "旧词先保留，另一处保留错字。"
    source.write_text(original + "\r\n", encoding="utf-8")
    item_id = queue.enqueue([{
        "file": str(source), "line": 1, "original": "旧词", "suggested": "新词",
        "context": original, "context_offset": 0, "kind": "homophone",
        "actions": [
            {"type": "file_edit", "path": str(source), "old": "旧词", "new": "新词",
             "expect_line": 1},
            {"type": "append_note", "path": str(other), "anchor": "## Notes", "text": "- Note"},
        ],
    }])["added"][0]
    source.write_bytes("归档说明\r\n旧词先保留，另一处已经校对。\r\n".encode())
    target.write_bytes(source.read_bytes())
    queue.get(item_id)  # Complete any additive schema setup before snapshots.
    return item_id, source, target, other


def _queue_row(db_path, item_id):
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        return dict(conn.execute("SELECT * FROM review_items WHERE id=?", (item_id,)).fetchone())


def test_identical_repoint_preserves_stale_anchor_and_verdict(queue, db_path, tmp_path):
    item_id, source, target, other = _identical_repoint_case(queue, tmp_path)
    before = _queue_row(db_path, item_id)
    with sqlite3.connect(db_path) as conn:
        evidence = {table: conn.execute(f"SELECT * FROM {table} ORDER BY 1,2").fetchall()
                    for table in ("review_anchors", "review_candidates")}
    payloads = {p: p.read_bytes() for p in (source, target, other)}
    result = queue.reanchor(item_id, reanchor_to=str(target))
    expected = dict(before, file_path=str(target))
    actions = json.loads(before["actions_json"])
    actions[0]["path"] = str(target)
    expected["actions_json"] = json.dumps(actions, ensure_ascii=False)
    assert _queue_row(db_path, item_id) == expected
    assert result["file_repointed"] and result["anchor_refreshed"] is False
    with sqlite3.connect(db_path) as conn:
        for table, rows in evidence.items():
            assert conn.execute(f"SELECT * FROM {table} ORDER BY 1,2").fetchall() == rows
    assert [x.id for x in queue.list_items(file_path=str(target))] == [item_id]
    with pytest.raises(ReAnchorNeeded):
        queue.resolve(item_id, "accepted")
    assert _queue_row(db_path, item_id) == expected
    assert all(p.read_bytes() == b for p, b in payloads.items())


@pytest.mark.parametrize("variant", ["missing_source", "empty_source", "different_bytes", "empty_target",
                                    "symlink_target", "missing_target", "empty_argument",
                                    "no_argument", "blank_source_binding", "null_source_binding"])
def test_identical_repoint_missing_or_drifted_evidence_keeps_strict_guard(
        queue, db_path, tmp_path, variant):
    item_id, source, target, _ = _identical_repoint_case(queue, tmp_path)
    destination = str(target)
    if variant == "missing_source":
        source.unlink()
    elif variant == "empty_source":
        source.write_bytes(b"")
    elif variant == "different_bytes":
        target.write_bytes(target.read_bytes() + b"extra\n")
    elif variant == "empty_target":
        target.write_bytes(b"")
    elif variant == "symlink_target":
        link = tmp_path / "linked.md"
        link.symlink_to(target)
        destination = str(link)
    elif variant == "missing_target":
        destination = str(tmp_path / "missing.md")
    elif variant == "empty_argument":
        destination = ""
    elif variant == "no_argument":
        destination = None
    elif variant in {"blank_source_binding", "null_source_binding"}:
        with sqlite3.connect(db_path) as conn:
            conn.execute("UPDATE review_items SET file_path=? WHERE id=?",
                         ("" if variant == "blank_source_binding" else None, item_id))
    before = db_path.read_bytes()
    payloads = {p: p.read_bytes() for p in (source, target) if p.is_file()}
    with pytest.raises(ReviewQueueError):
        queue.reanchor(item_id, reanchor_to=destination)
    assert db_path.read_bytes() == before
    assert all(p.read_bytes() == b for p, b in payloads.items())


@pytest.mark.parametrize("changed_field", ["file_path", "status"])
def test_identical_repoint_rechecks_binding_before_write(queue, db_path, tmp_path, monkeypatch,
                                                       changed_field):
    item_id, source, target, _ = _identical_repoint_case(queue, tmp_path)
    other = tmp_path / "another source.md"
    other.write_bytes(source.read_bytes())
    get = queue.get
    def changed_get(identity):
        item = get(identity)
        with sqlite3.connect(db_path) as conn:
            if changed_field == "file_path":
                conn.execute("UPDATE review_items SET file_path=? WHERE id=?", (str(other), identity))
            else:
                conn.execute("UPDATE review_items SET status='kept_original' WHERE id=?", (identity,))
        return item
    monkeypatch.setattr(queue, "get", changed_get)
    with pytest.raises(ReviewQueueError, match="changed file or status"):
        queue.reanchor(item_id, reanchor_to=str(target))
    assert _queue_row(db_path, item_id)[changed_field] == (
        str(other) if changed_field == "file_path" else "kept_original")


def test_identical_repoint_rechecks_bytes_before_write(queue, db_path, tmp_path, monkeypatch):
    item_id, _, target, _ = _identical_repoint_case(queue, tmp_path)
    repoint = queue._repoint_identical_file
    def changed_repoint(*args):
        target.write_bytes(target.read_bytes() + b"concurrent change\n")
        return repoint(*args)
    monkeypatch.setattr(queue, "_repoint_identical_file", changed_repoint)
    before = db_path.read_bytes()
    with pytest.raises(ReviewQueueError, match="source or target changed"):
        queue.reanchor(item_id, reanchor_to=str(target))
    assert db_path.read_bytes() == before


def test_nonidentical_healthy_explicit_reanchor_still_repairs(queue, tmp_path):
    source = tmp_path / "old.md"
    target = tmp_path / "new.md"
    source.write_text("旧词只在这里。\n", encoding="utf-8")
    item_id = queue.enqueue([{"file": str(source), "line": 1, "original": "旧词",
                              "suggested": "新词", "context": "旧词只在这里。"}])["added"][0]
    target.write_text("新增标题\n旧词只在这里。\n", encoding="utf-8")
    result = queue.reanchor(item_id, reanchor_to=str(target))
    assert result["file_repointed"] and result["line_number"] == 2
    assert "anchor_refreshed" not in result


@pytest.fixture
def transcript(tmp_path: Path) -> Path:
    """A realistic transcript: CJK, speaker lines, trailing space, quotes."""
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    f = work / "meeting.md"
    f.write_text(
        "发言人甲 00:01:02 \n"
        "今天我们请到了王晓明老师来讲课。 \n"
        "\n"
        "发言人乙 00:01:30\n"
        '他说"这个方案不行"，要重新来。\n',
        encoding="utf-8",
    )
    return f


def _item(transcript: Path, **kw) -> dict:
    base = {
        "source": "native_pass",
        "domain": "testdom",
        "file": str(transcript),
        "line": 2,
        "original": "王晓明",
        "suggested": "汪晓明",
        "kind": "entity",
        "evidence": "roster shows sound-alike",
    }
    base.update(kw)
    return base


class TestReanchorOffsetCLI:
    @staticmethod
    def _run(monkeypatch, queue, argv):
        import cli.commands as commands
        import fix_transcription

        monkeypatch.setattr(commands, "_get_review_queue", lambda: queue)
        monkeypatch.setattr(sys, "argv", ["fix_transcription.py", *argv, "--json"])
        fix_transcription.main()

    @staticmethod
    def _snapshot(queue, db_path, target, item_id):
        return (queue.get(item_id).to_dict(), target.read_bytes(), db_path.read_bytes())

    @pytest.mark.parametrize("second", [False, True])
    def test_parser_dispatch_repairs_one_legacy_occurrence(self, queue, tmp_path,
                                                          monkeypatch, capsys, second):
        target = tmp_path / "legacy-cli.md"
        text = "actor 是开头，另一个 actor 是结尾。"
        # Compute the second Unicode index from the source, not its byte offset.
        selected = text.rindex("actor") if second else 0
        target.write_text(text, encoding="utf-8")
        item_id = queue.enqueue([{"file": str(target), "line": 1, "original": "actor",
                                  "suggested": "agentic", "context": text}])["added"][0]
        with pytest.raises(SystemExit) as refused:
            self._run(monkeypatch, queue, ["--reanchor-review", str(item_id)])
        assert refused.value.code == 2
        assert json.loads(capsys.readouterr().out)["error"] == "reanchor_failed"
        self._run(monkeypatch, queue, ["--reanchor-review", str(item_id),
                                      "--reanchor-context-offset", str(selected)])
        result = json.loads(capsys.readouterr().out)
        assert [r["id"] for r in result["reanchored"]] == [item_id]
        assert queue.get(item_id).context_offset == selected
        assert queue.get(item_id).status == "pending"
        assert target.read_text(encoding="utf-8") == text
        queue.resolve(item_id, "accepted")
        assert target.read_text(encoding="utf-8") == text[:selected] + "agentic" + text[selected + 5:]

    def test_batch_receipt_distinguishes_partial_failure_from_complete_success(
            self, queue, tmp_path, monkeypatch, capsys):
        good_file = tmp_path / "healthy.md"
        good_file.write_text("唯一 actor 锚点。\n", encoding="utf-8")
        good = queue.enqueue([{"file": str(good_file), "line": 1,
                               "original": "actor", "suggested": "agent"}])["added"][0]
        bad_file = tmp_path / "drifted.md"
        bad_file.write_text("原来的 actor 已改写。\n", encoding="utf-8")
        bad = queue.enqueue([{"file": str(bad_file), "line": 1,
                              "original": "actor", "suggested": "agent"}])["added"][0]
        bad_file.write_text("原锚点已经消失。\n", encoding="utf-8")

        # Compatibility: a partial batch still exits 0, but its JSON must not
        # look like complete success to a machine caller.
        self._run(monkeypatch, queue,
                  ["--reanchor-review", str(good), str(bad)])
        partial = json.loads(capsys.readouterr().out)
        assert partial["complete"] is False
        assert partial["requested_ids"] == [good, bad]
        assert partial["error"] == "reanchor_failed"
        assert [row["id"] for row in partial["reanchored"]] == [good]
        assert [row["id"] for row in partial["failed"]] == [bad]
        assert {row["id"] for key in ("reanchored", "failed")
                for row in partial[key]} == set(partial["requested_ids"])

        self._run(monkeypatch, queue, ["--reanchor-review", str(good)])
        healthy = json.loads(capsys.readouterr().out)
        assert healthy["complete"] is True
        assert healthy["requested_ids"] == [good]
        assert healthy["failed"] == []
        assert "error" not in healthy

    @pytest.mark.parametrize("argv", [
        ["--reanchor-context-offset", "0"],
        ["--reanchor-review", "1", "2", "--reanchor-context-offset", "0"],
        ["--reanchor-review", "1", "--reanchor-context-offset", "-1"],
        ["--reanchor-review", "1", "--reanchor-context-offset", "not-int"],
        ["--reanchor-review", "1", "--reanchor-context-offset", "1.5"],
        ["--list-review", "--reanchor-review", "1", "--reanchor-context-offset", "0"],
    ])
    def test_invalid_option_combinations_fail_before_queue_access(self, monkeypatch, argv):
        import cli.commands as commands
        import fix_transcription

        def unexpected_queue_access():
            pytest.fail("invalid offset options reached the queue")

        monkeypatch.setattr(commands, "_get_review_queue", unexpected_queue_access)
        monkeypatch.setattr(sys, "argv", ["fix_transcription.py", *argv])
        with pytest.raises(SystemExit) as refused:
            fix_transcription.main()
        assert refused.value.code == 2

    @pytest.mark.parametrize("failure", ["wrong_slice", "out_of_range", "drift", "no_context", "decided"])
    def test_refused_repair_preserves_file_row_and_database(self, queue, db_path, tmp_path,
                                                           monkeypatch, capsys, failure):
        target = tmp_path / "refused-cli.md"
        text = "先读 actor，再校对 actor。"
        target.write_bytes((text + "\r\n").encode("utf-8"))
        item = {"file": str(target), "line": 1, "original": "actor", "suggested": "agent"}
        if failure != "no_context":
            item["context"] = text
        item_id = queue.enqueue([item])["added"][0]
        selected = text.rindex("actor")
        if failure == "wrong_slice":
            selected = 0
        elif failure == "out_of_range":
            selected = 999
        elif failure == "drift":
            target.write_text("先读 actor，原来的结尾已重写。", encoding="utf-8")
        elif failure == "decided":
            queue.resolve(item_id, "kept_original", note="preserve this decision")
        before = self._snapshot(queue, db_path, target, item_id)
        with pytest.raises(SystemExit) as refused:
            self._run(monkeypatch, queue, ["--reanchor-review", str(item_id),
                                          "--reanchor-context-offset", str(selected)])
        assert refused.value.code == 2
        result = json.loads(capsys.readouterr().out)
        assert result["reanchored"] == []
        assert result["failed"][0]["id"] == item_id
        assert self._snapshot(queue, db_path, target, item_id) == before


# ==================== enqueue ====================


class TestEnqueue:
    def test_priority_by_kind_orders_queue(self, queue, transcript):
        queue.enqueue([
            _item(transcript, original="要重新来", suggested="要重新录",
                  kind="homophone", line=5),
            _item(transcript),  # entity
            _item(transcript, original="重新来", suggested=None, kind="unknown", line=5),
        ])
        kinds = [i.kind for i in queue.list_items(status="pending")]
        assert kinds == ["entity", "unknown", "homophone"]

    def test_dedupe_same_payload_any_status(self, queue, transcript):
        first = queue.enqueue([_item(transcript)])
        assert len(first["added"]) == 1
        # resolve it, then re-enqueue the identical payload: still skipped —
        # an answered question is never re-asked
        queue.resolve(first["added"][0], "kept_original")
        again = queue.enqueue([_item(transcript)])
        assert again["added"] == []
        assert again["skipped_duplicates"] == 1

    def test_exact_file_filter_and_stats_do_not_leak_global_queue(self, queue, transcript):
        other = transcript.parent / "other-meeting.md"
        other.write_text(transcript.read_text(encoding="utf-8"), encoding="utf-8")
        first = queue.enqueue([_item(transcript)])["added"][0]
        queue.enqueue([_item(other)])

        scoped = queue.list_items(status="pending", file_path=str(transcript))
        assert [item.id for item in scoped] == [first]
        assert scoped[0].file_path == str(transcript.resolve())

        queue.resolve(first, "kept_original")
        assert queue.stats(file_path=str(transcript))["by_status"] == {
            "kept_original": 1,
        }
        assert queue.stats(file_path=str(transcript))["pending_total"] == 0
        assert queue.stats(file_path=str(other))["pending_total"] == 1

    def test_temp_dir_anchor_skipped(self, queue, fake_tempdir):
        staged = fake_tempdir / "staged-copy.md"
        staged.write_text("临时目录里的待改词。\n", encoding="utf-8")
        result = queue.enqueue([{
            "source": "stage1_deferred", "domain": "testdom",
            "file": str(staged), "original": "待改词", "suggested": "已改词",
            "kind": "homophone",
        }])
        assert result["added"] == []
        assert result["skipped_temp"] == 1

    def test_missing_original_rejected(self, queue):
        with pytest.raises(ReviewQueueError, match="original"):
            queue.enqueue([{"source": "manual", "suggested": "x"}])

    def test_malformed_action_rejected_at_enqueue(self, queue, transcript):
        with pytest.raises(ReviewQueueError, match="missing keys"):
            queue.enqueue([_item(transcript, actions=[{"type": "dict_add", "from": "a"}])])

    def test_unknown_action_type_rejected(self):
        with pytest.raises(ReviewQueueError, match="unknown type"):
            validate_actions([{"type": "shell_exec", "cmd": "true"}])

    def test_is_temp_path_boundaries(self, tmp_path, fake_tempdir):
        assert is_temp_path(fake_tempdir / "x.md") is True
        assert is_temp_path(tmp_path / "work" / "x.md") is False
        assert is_temp_path(Path.home() / "not-a-temp-file.md") is False


# ==================== resolve: accept ====================


class TestAccept:
    def test_explicit_pack_edits_file_and_adds_dict_rule(
        self, queue, transcript, dict_calls
    ):
        ids = queue.enqueue([_item(transcript, actions=[
            {"type": "file_edit", "path": str(transcript),
             "old": "王晓明", "new": "汪晓明"},
            {"type": "dict_add", "from": "王晓明", "to": "汪晓明", "domain": "testdom"},
        ])])["added"]
        result = queue.resolve(ids[0], "accepted", by="tester")
        content = transcript.read_text(encoding="utf-8")
        assert "汪晓明" in content and "王晓明" not in content
        assert dict_calls == [
            ("王晓明", "汪晓明", "testdom", f"confirmed via review queue item #{ids[0]}"),
        ]
        item = result["item"]
        assert item["status"] == "accepted"
        assert item["resolved_text"] == "汪晓明"
        assert all(e["ok"] for e in item["apply_log"])

    def test_convenience_default_file_edit(self, queue, transcript, dict_calls):
        """No explicit action pack + file anchor => default single file_edit."""
        ids = queue.enqueue([_item(transcript, original="要重新来",
                                   suggested="要重新录", kind="homophone", line=5)])["added"]
        queue.resolve(ids[0], "accepted")
        assert "要重新录" in transcript.read_text(encoding="utf-8")
        assert dict_calls == []  # nothing beyond the file edit

    def test_accept_without_suggestion_refused(self, queue, transcript):
        ids = queue.enqueue([_item(transcript, original="重新来", suggested=None,
                                   kind="unknown", line=5)])["added"]
        with pytest.raises(ReviewQueueError, match="no suggestion"):
            queue.resolve(ids[0], "accepted")

    def test_realistic_payload_quotes_and_trailing_space(self, queue, tmp_path):
        f = tmp_path / "quotes.md"
        f.write_text('他说 "cloud code" 很好用 \n', encoding="utf-8")
        ids = queue.enqueue([{
            "source": "native_pass", "domain": "testdom", "file": str(f), "line": 1,
            "original": '"cloud code" 很好用 ', "suggested": '"Claude Code" 很好用',
            "kind": "entity",
        }])["added"]
        queue.resolve(ids[0], "accepted")
        assert '"Claude Code" 很好用' in f.read_text(encoding="utf-8")


# ==================== resolve: override / keep / skip ====================


class TestOverrideKeepSkip:
    def test_override_retargets_file_edit_and_skips_dict_add(
        self, queue, transcript, dict_calls
    ):
        ids = queue.enqueue([_item(transcript, actions=[
            {"type": "file_edit", "path": str(transcript),
             "old": "王晓明", "new": "汪晓明"},
            {"type": "dict_add", "from": "王晓明", "to": "汪晓明", "domain": "testdom"},
        ])])["added"]
        queue.resolve(ids[0], "overridden", override_to="王笑明")
        assert "王笑明" in transcript.read_text(encoding="utf-8")
        # dict_add was planned for the SUGGESTION; a human override needs a
        # fresh plan, so it must not fire with stale text
        assert dict_calls == []

    def test_override_skips_dict_add_when_item_has_no_file_anchor(
        self, queue, dict_calls
    ):
        # Regression: the retarget/drop block used to be gated on
        # item.file_path, so an anchor-less item (file is optional in the
        # enqueue schema) skipped it entirely and executed dict_add with the
        # REJECTED suggestion — writing the answer the human just refused into
        # a dictionary that then auto-applies it to every future transcript.
        ids = queue.enqueue([{
            "original_text": "GARBLED",
            "suggested_text": "WrongGuess",
            "kind": "entity",
            "domain": "testdom",
            "actions": [
                {"type": "dict_add", "from": "GARBLED",
                 "to": "WrongGuess", "domain": "testdom"},
            ],
        }])["added"]
        queue.resolve(ids[0], "overridden", override_to="HumanTruth")
        assert dict_calls == []
        assert queue.get(ids[0]).resolved_text == "HumanTruth"

    def test_override_retargets_file_edit_when_item_has_no_file_anchor(
        self, queue, tmp_path
    ):
        # Sibling of the dict_add case above, and the worse symptom: the same
        # file_path gate meant an anchor-less item carrying an explicit
        # file_edit wrote the REJECTED suggestion into the transcript.
        target = tmp_path / "anchorless.md"
        target.write_text("A 00:00:01.000\nGARBLED spoke\n", encoding="utf-8")
        ids = queue.enqueue([{
            "original_text": "GARBLED",
            "suggested_text": "WrongGuess",
            "kind": "entity",
            "domain": "testdom",
            "actions": [
                {"type": "file_edit", "path": str(target),
                 "old": "GARBLED", "new": "WrongGuess"},
            ],
        }])["added"]
        queue.resolve(ids[0], "overridden", override_to="HumanTruth")
        text = target.read_text(encoding="utf-8")
        assert "HumanTruth" in text
        assert "WrongGuess" not in text

    def test_override_requires_text(self, queue, transcript):
        ids = queue.enqueue([_item(transcript)])["added"]
        with pytest.raises(ReviewQueueError, match="override-to"):
            queue.resolve(ids[0], "overridden")

    def test_keep_and_skip_touch_nothing(self, queue, transcript):
        before = transcript.read_text(encoding="utf-8")
        ids = queue.enqueue([
            _item(transcript),
            _item(transcript, original="要重新来", suggested="要重新录",
                  kind="homophone", line=5),
        ])["added"]
        queue.resolve(ids[0], "kept_original", note="原文正确")
        queue.resolve(ids[1], "skipped")
        assert transcript.read_text(encoding="utf-8") == before

    def test_double_resolve_refused(self, queue, transcript):
        ids = queue.enqueue([_item(transcript)])["added"]
        queue.resolve(ids[0], "kept_original")
        with pytest.raises(ReviewQueueError, match="not pending"):
            queue.resolve(ids[0], "kept_original")

    def test_invalid_decision_rejected(self, queue, transcript):
        ids = queue.enqueue([_item(transcript)])["added"]
        with pytest.raises(ReviewQueueError, match="invalid decision"):
            queue.resolve(ids[0], "approved")


# ==================== fail-closed anchoring ====================


class TestFailClosed:
    def test_anchor_drift_raises_and_records_nothing(self, queue, transcript):
        ids = queue.enqueue([_item(transcript)])["added"]
        transcript.write_text("内容被外部会话整个重写了。\n", encoding="utf-8")
        with pytest.raises(ReAnchorNeeded, match="not found"):
            queue.resolve(ids[0], "accepted")
        item = queue.get(ids[0])
        assert item.status == "pending"
        assert item.apply_log is None

    def test_file_gone_raises(self, queue, transcript):
        ids = queue.enqueue([_item(transcript)])["added"]
        transcript.unlink()
        with pytest.raises(ReAnchorNeeded, match="file gone"):
            queue.resolve(ids[0], "accepted")

    def test_ambiguous_anchor_without_line_hint_refused(self, queue, tmp_path):
        f = tmp_path / "ambiguous.md"
        f.write_text("A 行:模糊词在此。\nB 行:模糊词在此。\n", encoding="utf-8")
        ids = queue.enqueue([{
            "source": "native_pass", "domain": "testdom", "file": str(f),
            "original": "模糊词", "suggested": "清晰词", "kind": "homophone",
        }])["added"]
        with pytest.raises(ReAnchorNeeded, match="no line"):
            queue.resolve(ids[0], "accepted")
        assert f.read_text(encoding="utf-8").count("模糊词") == 2

    def test_validate_all_first_one_bad_action_vetoes_pack(self, queue, tmp_path):
        """Atomicity: a broken append_note anchor must veto the valid file_edit."""
        body = tmp_path / "body.md"
        body.write_text("正文里有待改词。\n", encoding="utf-8")
        ctx = tmp_path / "ctx.md"
        ctx.write_text("# 语境\n## Homophone traps\n- 已有条目\n", encoding="utf-8")
        ids = queue.enqueue([{
            "source": "native_pass", "domain": "testdom", "file": str(body), "line": 1,
            "original": "待改词", "suggested": "已改词", "kind": "homophone",
            "actions": [
                {"type": "file_edit", "path": str(body), "old": "待改词", "new": "已改词"},
                {"type": "append_note", "path": str(ctx),
                 "anchor": "## 不存在的节", "text": "- 新条目"},
            ],
        }])["added"]
        with pytest.raises(ReAnchorNeeded, match="不存在的节"):
            queue.resolve(ids[0], "accepted")
        assert "待改词" in body.read_text(encoding="utf-8")  # file_edit did NOT run
        assert queue.get(ids[0]).status == "pending"

    def test_multiple_matches_inside_window_must_not_edit_wrong_line(
        self, queue, tmp_path
    ):
        f = tmp_path / "window.md"
        f.write_text("A 行:模糊词在此。\nB 行:模糊词在此。\nC 行:结尾。\n", encoding="utf-8")
        ids = queue.enqueue([{
            "source": "native_pass", "domain": "testdom", "file": str(f), "line": 2,
            "original": "模糊词", "suggested": "明确词", "kind": "homophone",
        }])["added"]
        try:
            queue.resolve(ids[0], "accepted")
        except ReAnchorNeeded:
            pass  # failing closed would also be acceptable behavior
        else:
            lines = f.read_text(encoding="utf-8").splitlines()
            assert "明确词" in lines[1], "line hint said line 2, but another line was edited"
            assert "模糊词" in lines[0], "line 1 must be untouched"


# ==================== reopen ====================


class TestReopen:
    def test_reopen_reverts_file_edit_but_not_dict_add(
        self, queue, transcript, dict_calls
    ):
        ids = queue.enqueue([_item(transcript, actions=[
            {"type": "file_edit", "path": str(transcript),
             "old": "王晓明", "new": "汪晓明"},
            {"type": "dict_add", "from": "王晓明", "to": "汪晓明", "domain": "testdom"},
        ])])["added"]
        queue.resolve(ids[0], "accepted")
        result = queue.resolve(ids[0], "reopen", note="改判")
        assert "王晓明" in transcript.read_text(encoding="utf-8")
        item = queue.get(ids[0])
        assert item.status == "pending"
        # dict_add is a human-owned asset: never auto-deleted, the log says so
        dict_reverts = [e for e in result["revert_log"]
                        if e["action"]["type"] == "dict_add"]
        assert dict_reverts and not dict_reverts[0]["ok"]
        assert "manually" in dict_reverts[0]["msg"]

    def test_reopen_pending_refused(self, queue, transcript):
        ids = queue.enqueue([_item(transcript)])["added"]
        with pytest.raises(ReviewQueueError, match="already pending"):
            queue.resolve(ids[0], "reopen")


# ==================== audit trail ====================


class TestAudit:
    def test_enqueue_and_resolve_write_audit_rows(self, queue, db_path, transcript):
        ids = queue.enqueue([_item(transcript)])["added"]
        queue.resolve(ids[0], "kept_original", by="tester")
        conn = sqlite3.connect(db_path)
        rows = conn.execute(
            "SELECT action, entity_id, user FROM audit_log "
            "WHERE entity_type='review_item' ORDER BY id"
        ).fetchall()
        conn.close()
        assert ("review_enqueue", ids[0], None) in rows
        assert ("review_resolve", ids[0], "tester") in rows


# ==================== anchor validation + reanchor (2026-08-03) ====================


class TestAnchorValidation:
    """Enqueue verbatim-anchor validation: authoring errors die at enqueue."""

    def test_reject_paraphrased_context(self, queue, transcript):
        result = queue.enqueue([_item(transcript, context="我写的转述不是原文")])
        assert result["added"] == []
        assert len(result["rejected_unanchored"]) == 1
        assert "逐字" in result["rejected_unanchored"][0]["reason"]

    def test_reject_original_not_in_file(self, queue, transcript):
        result = queue.enqueue([_item(transcript, original="不存在的词")])
        assert result["added"] == []
        assert len(result["rejected_unanchored"]) == 1

    def test_stage1_deferred_exempt(self, queue, transcript):
        """Engine-evolved from_text legitimately absent from the input file."""
        result = queue.enqueue([_item(transcript, original="演化后的文本",
                                      source="stage1_deferred")])
        assert len(result["added"]) == 1
        assert result["rejected_unanchored"] == []

    def test_hint_within_window_kept(self, queue, transcript):
        """A hint inside the ±3 resolve window is functional — never rewrite it."""
        result = queue.enqueue([_item(transcript, line=1)])  # original on line 2
        assert result["repaired_hints"] == []

    def test_hint_outside_window_repaired_and_reported(self, queue, transcript):
        result = queue.enqueue([_item(transcript, line=100)])  # original on line 2
        assert result["repaired_hints"] == [
            {"original": "王晓明", "from": 100, "to": 2}]
        item = queue.get(result["added"][0])
        assert item.line_number == 2


class TestReanchor:
    """--reanchor-review: repair drifted/moved anchors, fail closed on ambiguity."""

    def _drift_file(self, path: Path, old: str, new: str) -> None:
        path.write_text(path.read_text(encoding="utf-8").replace(old, new),
                        encoding="utf-8")

    def test_in_place_drift_prefers_recorded_context(self, queue, transcript, tmp_path):
        """Multi-occurrence + drifted line: recorded context must pick the line."""
        f = tmp_path / "work" / "multi.md"
        f.write_text(
            "甲说：重复词。\n乙说：重复词，继续。\n丙说：重复词。\n", encoding="utf-8")
        ids = queue.enqueue([_item(f, original="重复词", line=2,
                                   context="乙说：重复词，继续。")])["added"]
        self._drift_file(f, "乙说：重复词，继续。", "乙说：重复词，改口。")
        r = queue.reanchor(ids[0])
        assert r["line_number"] == 2
        assert "改口" in r["context_snippet"]
        queue.resolve(ids[0], "accepted")
        body = f.read_text(encoding="utf-8")
        assert "乙说：汪晓明，改口。" in body  # resolved via default file_edit
        assert "甲说：重复词。" in body  # sibling occurrences untouched

    def test_file_gone_unique_search_repoints(self, queue, transcript, tmp_path):
        ids = queue.enqueue([_item(transcript, original="王晓明")])["added"]
        moved = tmp_path / "elsewhere" / "renamed.md"
        moved.parent.mkdir()
        transcript.rename(moved)
        r = queue.reanchor(ids[0], search_roots=[str(tmp_path)])
        assert r["file_repointed"] is True
        assert r["file_path"] == str(moved.resolve())

    def test_file_gone_ambiguous_then_explicit_to(self, queue, transcript, tmp_path):
        ids = queue.enqueue([_item(transcript, original="王晓明")])["added"]
        copy2 = tmp_path / "copy2.md"
        copy2.write_text(transcript.read_text(encoding="utf-8"), encoding="utf-8")
        copy3 = tmp_path / "copy3.md"
        copy3.write_text(transcript.read_text(encoding="utf-8"), encoding="utf-8")
        transcript.unlink()
        with pytest.raises(ReviewQueueError, match="ambiguous"):
            queue.reanchor(ids[0], search_roots=[str(tmp_path)])
        r = queue.reanchor(ids[0], reanchor_to=str(copy2))
        assert r["file_repointed"] is True
        nope = tmp_path / "nope.md"
        nope.write_text("完全没有那个词。\n", encoding="utf-8")
        with pytest.raises(ReviewQueueError, match="not in explicit target"):
            queue.reanchor(ids[0], reanchor_to=str(nope))

    def test_overlapping_roots_not_double_counted(self, queue, transcript, tmp_path):
        """recorded parent ⊆ search root: same file must not count twice (F3)."""
        sub = tmp_path / "root" / "sub"
        sub.mkdir(parents=True)
        f = sub / "old.md"
        f.write_text(transcript.read_text(encoding="utf-8"), encoding="utf-8")
        ids = queue.enqueue([_item(f, original="王晓明")])["added"]
        new = sub / "new.md"
        f.rename(new)
        r = queue.reanchor(ids[0], search_roots=[str(tmp_path / "root")])
        assert r["file_repointed"] is True
        assert r["file_path"] == str(new.resolve())

    def test_reanchor_refuses_dedup_collision(self, queue, transcript, tmp_path):
        copy2 = tmp_path / "copy2.md"
        copy2.write_text(transcript.read_text(encoding="utf-8"), encoding="utf-8")
        ids_a = queue.enqueue([_item(transcript, original="王晓明")])["added"]
        queue.enqueue([_item(copy2, original="王晓明")])["added"]
        transcript.unlink()
        with pytest.raises(ReviewQueueError, match="collide"):
            queue.reanchor(ids_a[0], reanchor_to=str(copy2))

    def test_reanchor_rewrites_action_pack_paths(self, queue, transcript, tmp_path):
        ids = queue.enqueue([_item(
            transcript, original="王晓明",
            actions=[{"type": "file_edit", "path": str(transcript),
                      "old": "王晓明", "new": "汪晓明"}])])["added"]
        moved = tmp_path / "moved.md"
        transcript.rename(moved)
        queue.reanchor(ids[0], reanchor_to=str(moved))
        queue.resolve(ids[0], "accepted")
        assert "汪晓明" in moved.read_text(encoding="utf-8")

    def test_reanchor_rejects_non_pending(self, queue, transcript):
        ids = queue.enqueue([_item(transcript)])["added"]
        queue.resolve(ids[0], "kept_original")
        with pytest.raises(ReviewQueueError, match="pending"):
            queue.reanchor(ids[0])

    def test_line_shift_prefers_context_over_distance(self, queue, tmp_path):
        """Discriminating case: after inserting a line above, the recorded
        context still identifies the right occurrence — a distance-only pick
        would land on the wrong line (the review-round-2 'test was vacuous' fix)."""
        f = tmp_path / "work" / "multi.md"
        f.parent.mkdir(exist_ok=True)
        f.write_text("甲说：重复词。\n乙说：重复词，继续。\n丙说：重复词。\n",
                     encoding="utf-8")
        ids = queue.enqueue([_item(f, original="重复词", line=2,
                                   context="乙说：重复词，继续。")])["added"]
        f.write_text("插入一行在最顶上。\n" + f.read_text(encoding="utf-8"),
                     encoding="utf-8")  # target shifts 2→3; distance-0 line 2 is 甲
        r = queue.reanchor(ids[0])
        assert r["line_number"] == 3
        queue.resolve(ids[0], "accepted")
        body = f.read_text(encoding="utf-8")
        assert "乙说：汪晓明，继续。" in body
        assert "甲说：重复词。" in body

    def test_short_repeated_anchor_with_metadata_shift_refuses_wrong_retarget(self, queue, tmp_path):
        """A context that only repeats `250。` cannot identify either utterance.

        Adding frontmatter shifts the intended second occurrence away from its
        old line hint and puts the sibling on that hint. Distance-only fallback
        would silently bind the sibling and fabricate a fresh context for it.
        """
        f = tmp_path / "work" / "short-numeric-anchor.md"
        f.parent.mkdir(exist_ok=True)
        original = ("---\ntitle: 示例\n---\n"
                    "别处也是 250。\n目标原句 250。\n")
        f.write_text(original, encoding="utf-8")
        item_id = queue.enqueue([_item(
            f, original="250。", suggested="二百五十。", line=5,
            context="250。")])["added"][0]
        f.write_text(original.replace("title: 示例", "title: 示例\nsource: metadata"),
                     encoding="utf-8")
        before_row = queue.get(item_id).to_dict()
        before_bytes = f.read_bytes()
        with pytest.raises(ReviewQueueError, match="discriminating context"):
            queue.reanchor(item_id)
        assert queue.get(item_id).to_dict() == before_row
        assert f.read_bytes() == before_bytes

    def test_short_repeated_anchor_with_unique_full_context_survives_metadata_shift(
            self, queue, tmp_path):
        f = tmp_path / "work" / "short-numeric-healthy.md"
        f.parent.mkdir(exist_ok=True)
        original = ("---\ntitle: 示例\n---\n"
                    "别处也是 250。\n目标原句 250。\n")
        f.write_text(original, encoding="utf-8")
        item_id = queue.enqueue([_item(
            f, original="250。", suggested="二百五十。", line=5,
            context="目标原句 250。")])["added"][0]
        f.write_text(original.replace("title: 示例", "title: 示例\nsource: metadata"),
                     encoding="utf-8")
        result = queue.reanchor(item_id)
        assert result["line_number"] == 6
        assert result["context_snippet"] == "目标原句 250。"
        queue.resolve(item_id, "accepted")
        assert f.read_text(encoding="utf-8").endswith(
            "别处也是 250。\n目标原句 二百五十。\n")

    def test_unique_short_anchor_still_survives_metadata_shift(self, queue, tmp_path):
        f = tmp_path / "work" / "unique-short-anchor.md"
        f.parent.mkdir(exist_ok=True)
        original = "---\ntitle: 示例\n---\n唯一原句 250。\n"
        f.write_text(original, encoding="utf-8")
        item_id = queue.enqueue([_item(
            f, original="250。", suggested="二百五十。", line=4,
            context="250。")])["added"][0]
        f.write_text(original.replace("title: 示例", "title: 示例\nsource: metadata"),
                     encoding="utf-8")
        assert queue.reanchor(item_id)["line_number"] == 5

    def test_equidistant_tie_refused(self, queue, tmp_path):
        """No context discrimination + equidistant tie = fail closed (same
        standard as resolve), never a fabricated context."""
        f = tmp_path / "work" / "tie.md"
        f.parent.mkdir(exist_ok=True)
        f.write_text("重复词 出现在这。\n中间隔一行。\n重复词 又出现。\n",
                     encoding="utf-8")
        ids = queue.enqueue([_item(f, original="重复词", line=2,
                                   context="中间隔一行。")])["added"]
        # Drift the recorded context line so it no longer discriminates,
        # leaving two equidistant occurrences.
        f.write_text(f.read_text(encoding="utf-8").replace("中间隔一行。", "整行全换了。"),
                     encoding="utf-8")
        with pytest.raises(ReviewQueueError, match="equally near"):
            queue.reanchor(ids[0])

    def test_in_place_reanchor_refreshes_expect_line(self, queue, tmp_path):
        """Ping-pong regression: stale pack expect_line outranks the item's
        refreshed line at resolve — it must follow any in-place line move."""
        f = tmp_path / "work" / "pack.md"
        f.parent.mkdir(exist_ok=True)
        f.write_text("别的内容一。\n锚词在这里。\n别的内容二。\n", encoding="utf-8")
        ids = queue.enqueue([_item(
            f, original="锚词", line=2,
            actions=[{"type": "file_edit", "path": str(f),
                      "old": "锚词", "new": "定词", "expect_line": 2}])])["added"]
        pad = "\n".join(f"上方插入第{i}行。" for i in range(10)) + "\n"
        f.write_text(pad + f.read_text(encoding="utf-8"),
                     encoding="utf-8")  # target drifts 2→12
        queue.reanchor(ids[0])
        queue.resolve(ids[0], "accepted")  # must NOT bounce on stale expect_line=2
        assert "定词在这里。" in f.read_text(encoding="utf-8")


# ==================== ledger (asr_note) protection on the accept path ====================


class TestLedgerFrontmatterIsNotRewritten:
    """`asr_note` cites old forms on purpose; accepting an item must not edit it.

    Stage 1 (dictionary_processor._mask_ledger_spans) and trap-scan both mask
    the ledger. The accept path did not — and dictionary_processor's own
    comment predicted the consequence: a phantom item "whose accept would
    corrupt the ledger". Real occurrence 2026-09-01: an agent applied a name
    fix by hand, then resolved the matching queue item; the anchored line no
    longer held the old form, the ledger's citation was the only occurrence
    left, `count == 1` took the unvalidated fast path, and the provenance
    record was rewritten into a self-contradiction (`<正名>→<正名>`).
    """

    @pytest.fixture
    def ledger_transcript(self, tmp_path: Path) -> Path:
        work = tmp_path / "work"
        work.mkdir(exist_ok=True)
        f = work / "ledger-meeting.md"
        f.write_text(
            "---\n"
            "participants: [陈一, 周明轩, 李二]\n"
            "asr_note: 2026-09-01 修正含：周明轩→邹明轩、孙立成→孙丽成\n"
            "---\n"
            "\n"
            "周明轩 00:01:22\n"
            "这个链接得从浏览器复制。\n",
            encoding="utf-8",
        )
        return f

    def test_ledger_citation_is_never_the_edit_target(self, queue, ledger_transcript):
        """The anchored line is edited; the ledger's identical citation is not."""
        added = queue.enqueue([{
            "source": "stage1_deferred", "domain": "embodied_ai",
            "file": str(ledger_transcript), "line": 2,
            "original": "周明轩", "suggested": "邹明轩", "kind": "homophone",
            "context": "participants: [陈一, 周明轩, 李二]",
            "evidence": "roster: 邹明轩 is canonical",
        }])["added"]
        queue.resolve(added[0], "accepted", by="test")
        text = ledger_transcript.read_text(encoding="utf-8")
        assert "participants: [陈一, 邹明轩, 李二]" in text
        assert "asr_note: 2026-09-01 修正含：周明轩→邹明轩、孙立成→孙丽成" in text

    def _hand_applied(self, queue, ledger_transcript, replacement="邹明轩"):
        added = queue.enqueue([{
            "source": "stage1_deferred", "domain": "embodied_ai",
            "file": str(ledger_transcript), "line": 2,
            "original": "周明轩", "suggested": "邹明轩", "kind": "homophone",
            "context": "participants: [陈一, 周明轩, 李二]",
            "evidence": "roster: 邹明轩 is canonical",
        }])["added"]
        # the agent applies the frontmatter + body fix by hand first
        text = ledger_transcript.read_text(encoding="utf-8")
        ledger_transcript.write_text(
            text.replace("participants: [陈一, 周明轩, 李二]",
                         f"participants: [陈一, {replacement}, 李二]")
                .replace("周明轩 00:01:22", f"{replacement} 00:01:22"),
            encoding="utf-8",
        )
        return added[0], ledger_transcript.read_text(encoding="utf-8")

    def test_hand_applied_fix_is_recorded_without_touching_the_ledger(
        self, queue, ledger_transcript
    ):
        """Anchored line already fixed by hand -> the verdict is still
        `accepted`; nothing is written, and the ledger citation is never
        reached (the 2026-09-01 corruption). Before this shape was
        recognised the only exit was `kept_original`, which describes a
        transcript that was right as spoken — the opposite of what happened."""
        item_id, before = self._hand_applied(queue, ledger_transcript)
        result = queue.resolve(item_id, "accepted", by="test")
        assert result["item"]["status"] == "accepted"
        (entry,) = result["apply_log"]
        assert entry["ok"] and entry["skipped"]
        assert "already in place" in entry["msg"]
        assert ledger_transcript.read_text(encoding="utf-8") == before
        assert "asr_note: 2026-09-01 修正含：周明轩→邹明轩、孙立成→孙丽成" in before

    def test_hand_applied_then_reopen_reverts_nothing(self, queue, ledger_transcript):
        item_id, before = self._hand_applied(queue, ledger_transcript)
        queue.resolve(item_id, "accepted", by="test")
        queue.resolve(item_id, "reopen", by="test")
        assert queue.get(item_id).status == "pending"
        assert ledger_transcript.read_text(encoding="utf-8") == before

    def test_hand_edit_to_a_different_word_still_fails_closed(
        self, queue, ledger_transcript
    ):
        """The anchor is gone but the suggestion is NOT what replaced it:
        that is drift, not a hand-applied fix — refuse as before."""
        item_id, before = self._hand_applied(queue, ledger_transcript, replacement="周明")
        with pytest.raises(ReAnchorNeeded):
            queue.resolve(item_id, "accepted", by="test")
        assert ledger_transcript.read_text(encoding="utf-8") == before
        assert queue.get(item_id).status == "pending"

    def test_already_applied_needs_context(self):
        """Without a recorded context there is nothing to compare the new
        text against — fail closed, do not guess. A line hint is not needed:
        the whole file is searched, so a hint that drifted past the resolve
        window cannot strand a fix that is in place."""
        from core.review_queue import ReviewQueue
        content = "今天我们请到了汪晓明老师来讲课。\n"
        snippet = "今天我们请到了王晓明老师来讲课。"
        assert ReviewQueue._already_applied(content, "王晓明", "汪晓明", None) is False
        assert ReviewQueue._already_applied(content, "王晓明", "汪晓明", "   ") is False
        assert ReviewQueue._already_applied(content, "王晓明", "汪晓明", snippet) is True
        # A snippet that is the bare token carries no neighbours to verify.
        assert ReviewQueue._already_applied("汪晓明\n", "王晓明", "汪晓明", "王晓明") is False
        # A one-sided neighbourhood shorter than three characters is not
        # enough to stand in for the missing side.
        assert ReviewQueue._already_applied("汪晓明老\n", "王晓明", "汪晓明", "王晓明老") is False

    def test_already_applied_survives_an_adjacent_edit_on_the_same_line(self):
        """Two corrections side by side: the neighbour of this anchor was
        itself corrected, so the widest neighbourhood no longer matches and
        the check must fall back to a narrower one. An edit touching the slot
        leaves no recorded neighbour on that side — fail closed."""
        from core.review_queue import ReviewQueue
        snippet = "先看巨神模型 voa 这条路线再说"
        content = "先看具身模型 VLA 这条路线再说\n"
        assert ReviewQueue._already_applied(content, "巨神", "具身", snippet) is True
        assert ReviewQueue._already_applied(
            "先看具身VLA这条路线再说\n", "巨神", "具身", "先看巨神voa这条路线再说") is False

    def test_already_applied_survives_drift_past_the_resolve_window(self):
        """Frontmatter grew by more lines than the ±3 resolve window after
        enqueue; the fix is in place on the shifted line. The original is gone,
        so --reanchor-review has nothing to re-locate — this check is the only
        exit that records what happened."""
        from core.review_queue import ReviewQueue
        content = "---\n" + "k: v\n" * 6 + "---\n今天我们请到了汪晓明老师来讲课。\n"
        assert ReviewQueue._already_applied(
            content, "王晓明", "汪晓明", "今天我们请到了王晓明老师来讲课。") is True

    def test_already_applied_refuses_when_a_sibling_carries_a_third_form(self):
        """The recorded neighbourhood appears twice: once with the suggestion,
        once with a third form (the anchored utterance hand-edited to something
        else, or a look-alike). Which one the row meant is ambiguous — fail
        closed rather than close the row over the wrong text."""
        from core.review_queue import ReviewQueue
        snippet = "我们请到了王晓明老师来讲课。"
        content = "我们请到了汪晓明老师来讲课。\n我们请到了王小明老师来讲课。\n"
        assert ReviewQueue._already_applied(content, "王晓明", "汪晓明", snippet) is False
        # Same neighbourhood used as a sentence template with other names:
        # the guard cannot tell a template from a mis-edit, so it also refuses.
        template = "我们请到了汪晓明老师来讲课。\n我们请到了李四老师来讲课。\n"
        assert ReviewQueue._already_applied(template, "王晓明", "汪晓明", snippet) is False
        # One-sided neighbourhoods get the same guard.
        assert ReviewQueue._already_applied(
            "汪晓明老师来讲课。\n王小明老师来讲课。\n", "王晓明", "汪晓明",
            "王晓明老师来讲课。") is False
        assert ReviewQueue._already_applied(
            "请到了汪晓明\n请到了王小明\n", "王晓明", "汪晓明", "请到了王晓明") is False

    def test_already_applied_cannot_see_a_deleted_anchor_behind_a_twin(self):
        """Documented boundary, not a target: the anchored utterance deleted
        outright while an identical neighbourhood elsewhere already reads with
        the suggestion is indistinguishable from drift. Nothing is written
        either way and `reopen` re-pends the row."""
        from core.review_queue import ReviewQueue
        assert ReviewQueue._already_applied(
            "我们请到了汪晓明老师来讲课。\n别的话。\n", "王晓明", "汪晓明",
            "我们请到了王晓明老师来讲课。") is True


    # ---- 2026-09-05 second-round review (rows numbered as in that table) ----

    def _enqueue(self, queue, f, line, original, suggested, context):
        return queue.enqueue([{
            "source": "stage1_deferred", "domain": "general",
            "file": str(f), "line": line,
            "original": original, "suggested": suggested, "kind": "homophone",
            "context": context, "evidence": "roster",
        }])["added"][0]

    def test_surviving_original_in_another_utterance_is_not_this_rows_edit(
        self, queue, tmp_path
    ):
        """Row 1: the anchored line is hand-fixed and the same garble survives
        in a different sentence two lines down. Neither accept nor
        --reanchor-review may land on that other sentence."""
        f = tmp_path / "survivor.md"
        f.write_text("今天我们请到了王晓明老师来讲课。\n王晓明老师说了很多。\n", encoding="utf-8")
        item_id = self._enqueue(queue, f, 1, "王晓明", "汪晓明", "今天我们请到了王晓明老师来讲课。")
        f.write_text("今天我们请到了汪晓明老师来讲课。\n王晓明老师说了很多。\n", encoding="utf-8")
        before = f.read_text(encoding="utf-8")
        with pytest.raises(ReAnchorNeeded, match="do not --reanchor-review"):
            queue.resolve(item_id, "accepted", by="test")
        assert f.read_text(encoding="utf-8") == before
        with pytest.raises(ReviewQueueError, match="already reads with"):
            queue.reanchor(item_id)
        item = queue.get(item_id)
        assert item.status == "pending" and item.line_number == 1
        assert item.context_snippet == "今天我们请到了王晓明老师来讲课。"
        # Once the other utterance is settled (here: by hand), this row closes.
        f.write_text("今天我们请到了汪晓明老师来讲课。\n汪晓明老师说了很多。\n", encoding="utf-8")
        result = queue.resolve(item_id, "accepted", by="test")
        assert result["item"]["status"] == "accepted"
        assert result["apply_log"][0]["skipped"] is True

    def test_suggestion_containing_the_original_is_not_applied_twice(self, queue, tmp_path):
        """Row 2: 阿里→阿里云 leaves the original inside the fix forever; a
        hand-applied fix must be recognised, not re-replaced into 阿里云云."""
        f = tmp_path / "contains.md"
        f.write_text("我们用阿里的服务。\n", encoding="utf-8")
        item_id = self._enqueue(queue, f, 1, "阿里", "阿里云", "我们用阿里的服务。")
        f.write_text("我们用阿里云的服务。\n", encoding="utf-8")
        result = queue.resolve(item_id, "accepted", by="test")
        assert result["item"]["status"] == "accepted"
        assert result["apply_log"][0]["skipped"] is True
        assert f.read_text(encoding="utf-8") == "我们用阿里云的服务。\n"
        # The unfixed shape still takes the normal edit path.
        g = tmp_path / "contains-unfixed.md"
        g.write_text("我们用阿里的服务。\n", encoding="utf-8")
        item_id = self._enqueue(queue, g, 1, "阿里", "阿里云", "我们用阿里的服务。")
        queue.resolve(item_id, "accepted", by="test")
        assert g.read_text(encoding="utf-8") == "我们用阿里云的服务。\n"

    def test_third_form_of_any_length_is_seen(self):
        """Row 3: the ambiguity guard is not bounded by the token length."""
        from core.review_queue import ReviewQueue
        snippet = "我们请到了王晓明老师来讲课。"
        assert ReviewQueue._already_applied(
            "我们请到了汪晓明老师来讲课。\n我们请到了王小明（待核实）老师来讲课。\n",
            "王晓明", "汪晓明", snippet) is False
        assert ReviewQueue._already_applied(
            "先看具身模型这条路线再说\n先看Embodied模型这条路线再说\n",
            "巨神", "具身", "先看巨神模型这条路线再说") is False

    def test_coedited_third_form_near_the_hint_is_seen(self):
        """Row 4: the anchored line was hand-edited to a third form AND had an
        adjacent co-edit; within the hint window the guard tries every
        neighbour width, so two surviving characters a side are enough."""
        from core.review_queue import ReviewQueue
        snippet = "我们请到了王晓明老师来讲课。"
        fixed = "我们请到了汪晓明老师来讲课。\n"
        for anchored in (
            "我们请到了王小明老师来讲课，\n",
            "我们请到了王小明老师来上课。\n",
            "我们请到了王小明老师也来讲课。\n",
        ):
            assert ReviewQueue._already_applied(
                fixed + anchored, "王晓明", "汪晓明", snippet, line_no=2) is False, anchored
        # Documented boundary: both recorded neighbours on one side gone.
        assert ReviewQueue._already_applied(
            fixed + "我们请到了王小明来讲课。\n", "王晓明", "汪晓明", snippet, line_no=2) is True

    def test_third_form_at_queue_level_with_a_coedit_stays_pending(self, queue, tmp_path):
        f = tmp_path / "coedit.md"
        f.write_text("我们请到了汪晓明老师来讲课。\n我们请到了王晓明老师来讲课。\n", encoding="utf-8")
        item_id = self._enqueue(queue, f, 2, "王晓明", "汪晓明", "我们请到了王晓明老师来讲课。")
        f.write_text("我们请到了汪晓明老师来讲课。\n我们请到了王小明老师来讲课，\n", encoding="utf-8")
        before = f.read_text(encoding="utf-8")
        with pytest.raises(ReAnchorNeeded, match="different form"):
            queue.resolve(item_id, "accepted", by="test")
        assert f.read_text(encoding="utf-8") == before
        assert queue.get(item_id).status == "pending"

    def test_overlapping_neighbourhoods_are_all_examined(self):
        """Row 5: left and right neighbour are the same string."""
        from core.review_queue import ReviewQueue
        assert ReviewQueue._already_applied(
            "老师汪晓明老师王小明老师\n", "王晓明", "汪晓明", "老师王晓明老师") is False

    def test_reanchor_refuses_a_row_whose_context_already_reads_fixed(self, queue, tmp_path):
        """Row 1 (reanchor half): --reanchor-review must not silently re-point
        a hand-applied row at a surviving occurrence of the original."""
        f = tmp_path / "repoint.md"
        f.write_text("今天我们请到了王晓明老师来讲课。\n王晓明老师说了很多。\n", encoding="utf-8")
        item_id = self._enqueue(queue, f, 1, "王晓明", "汪晓明", "今天我们请到了王晓明老师来讲课。")
        f.write_text("今天我们请到了汪晓明老师来讲课。\n王晓明老师说了很多。\n", encoding="utf-8")
        with pytest.raises(ReviewQueueError, match="nothing to re-anchor"):
            queue.reanchor(item_id)
        assert queue.get(item_id).line_number == 1

    def test_sibling_with_a_third_form_fails_closed_at_queue_level(self, queue, tmp_path):
        """Row 12 of the 2026-09-05 review: line 2 hand-edited to a third form
        while line 1 already carried the corrected phrase closed the row
        `accepted` with the wrong text still on line 2."""
        f = tmp_path / "sibling.md"
        f.write_text("我们请到了汪晓明老师来讲课。\n我们请到了王晓明老师来讲课。\n", encoding="utf-8")
        item_id = queue.enqueue([{
            "source": "stage1_deferred", "domain": "general",
            "file": str(f), "line": 2,
            "original": "王晓明", "suggested": "汪晓明", "kind": "homophone",
            "context": "我们请到了王晓明老师来讲课。", "evidence": "roster",
        }])["added"][0]
        f.write_text("我们请到了汪晓明老师来讲课。\n我们请到了王小明老师来讲课。\n", encoding="utf-8")
        before = f.read_text(encoding="utf-8")
        with pytest.raises(ReAnchorNeeded, match="carry a different form"):
            queue.resolve(item_id, "accepted", by="test")
        assert f.read_text(encoding="utf-8") == before
        assert queue.get(item_id).status == "pending"

    def test_hand_applied_fix_past_the_resolve_window_is_recorded(self, queue, tmp_path):
        """Row 1 of the 2026-09-05 review: hand-applied fix plus five lines of
        frontmatter growth. accept must record it; before, accept raised
        ReAnchorNeeded and --reanchor-review refused (original gone)."""
        f = tmp_path / "drift.md"
        f.write_text("今天我们请到了王晓明老师来讲课。\n", encoding="utf-8")
        item_id = queue.enqueue([{
            "source": "stage1_deferred", "domain": "general",
            "file": str(f), "line": 1,
            "original": "王晓明", "suggested": "汪晓明", "kind": "homophone",
            "context": "今天我们请到了王晓明老师来讲课。", "evidence": "roster",
        }])["added"][0]
        f.write_text("---\n" + "k: v\n" * 5 + "---\n今天我们请到了汪晓明老师来讲课。\n",
                     encoding="utf-8")
        before = f.read_text(encoding="utf-8")
        result = queue.resolve(item_id, "accepted", by="test")
        assert result["item"]["status"] == "accepted"
        (entry,) = result["apply_log"]
        assert entry["ok"] and entry["skipped"]
        assert f.read_text(encoding="utf-8") == before

    def test_override_text_already_in_place_is_recorded_without_writing(
        self, queue, ledger_transcript
    ):
        """`overridden` takes the same path for its override text."""
        item_id, before = self._hand_applied(queue, ledger_transcript, replacement="周铭轩")
        result = queue.resolve(item_id, "overridden", override_to="周铭轩", by="test")
        assert result["item"]["status"] == "overridden"
        (entry,) = result["apply_log"]
        assert entry["ok"] and entry["skipped"]
        assert ledger_transcript.read_text(encoding="utf-8") == before


class TestLedgerSafeRevertAndReanchor:
    """Mask ledger citations during rollback and reanchoring. Reopening a
    correction must not undo the ledger's copy of the new spelling. Reanchoring
    must not select a citation when the original is gone from the body."""

    BODY = "正文里说的是旧词的事情。\n"

    def _doc(self, ledger="", body=None):
        return ("---\n" + ledger + "---\n\n" + (body or self.BODY))

    def test_reopen_revert_skips_ledger_only_survivor(self, queue, tmp_path):
        # 新形只活在台账里（正文从没落改）时，reopen 不许动台账、还原正文。
        p = tmp_path / "ledgered.md"
        p.write_text(self._doc(
            ledger='asr_note: "合成示例 修正含：旧词->新词"\n'), encoding="utf-8")
        ids = queue.enqueue([_item(p, original="旧词", suggested="新词", actions=[
            {"type": "file_edit", "path": str(p), "old": "旧词", "new": "新词"},
        ])])["added"]
        queue.resolve(ids[0], "accepted")
        # 手工把正文也改掉，再撤回正文那处，让台账成为唯一幸存
        p.write_text(self._doc(
            ledger='asr_note: "合成示例 修正含：旧词->新词"\n',
            body="正文里说的是新词的事情。\n"), encoding="utf-8")
        result = queue.resolve(ids[0], "reopen", note="误裁回退")
        text = p.read_text(encoding="utf-8")
        assert "旧词->新词" in text, "台账行被 revert 误伤"
        assert "正文里说的是旧词的事情。" in text, "正文应当被还原"
        assert any(e["ok"] for e in result["revert_log"]), "正文那一处应当成功还原"

    def test_reopen_revert_refuses_when_only_ledger_has_it(self, queue, tmp_path):
        # 极端形状：新形全文只出现在台账行——什么都不写，并说明原因。
        p = tmp_path / "ledgered.md"
        before = self._doc(ledger='asr_note: "合成示例 修正含：旧词->新词"\n')
        p.write_text(before, encoding="utf-8")
        ids = queue.enqueue([_item(p, original="旧词", suggested="新词", actions=[
            {"type": "file_edit", "path": str(p), "old": "旧词", "new": "新词"},
        ])])["added"]
        queue.resolve(ids[0], "accepted")
        p.write_text(before, encoding="utf-8")  # 正文从未落改
        result = queue.resolve(ids[0], "reopen", note="误裁回退")
        text = p.read_text(encoding="utf-8")
        assert text == before, "文件必须一字不动"
        assert any("ledger" in (e.get("msg") or "") for e in result["revert_log"])

    def test_reanchor_ignores_ledger_occurrence(self, queue, tmp_path):
        # 旧形从正文消失、只在台账行幸存时，reanchor 必须报「不在文件里」，
        # 而不是把行重锚到 asr_note 自己那一行。
        p = tmp_path / "ledgered.md"
        p.write_text(self._doc(
            ledger='asr_note: "合成示例 修正含：旧词->新词"\n'), encoding="utf-8")
        ids = queue.enqueue([_item(p, line=6, original="旧词",
                                   suggested="新词")])["added"]
        # 入队后正文那处被删掉，台账仍引用旧词
        p.write_text(self._doc(
            ledger='asr_note: "合成示例 修正含：旧词->新词"\n',
            body="正文说的是别的事情。\n"), encoding="utf-8")
        with pytest.raises(ReviewQueueError, match="no longer in"):
            queue.reanchor(ids[0])


class TestRevertCountsOccurrencesNotLines:
    """同行双现：hits 数的是**行**，`replace(..., 1)` 只换该行**第一处**。

    同一行出现两次新词时，`len(hits) == 1` 让 reopen 返回 `{"ok": True,
    "msg": "reverted"}`，而文件里还剩一处未撤回——reopen 是 undo 路径，调用方
    （含 `_reopen` 里 `(N/M reverted)` 的并发回滚文案）据此认为改动已撤销。
    更糟的是被换掉的往往是**另一处**：accept 落在第二处，撤回改的是第一处，
    于是一处本来正确的文本被改写、已接受的改动却留在文件里。origin/main 在
    这个形状上是**拒绝**的（`appears 3 times (need exactly 1)`），所以这是
    本次 PR 引入的能力退化，不是修了个老 bug。

    形状里同时带 asr_note 台账：台账行本身也含新形，行级计数必须把它排除在
    hits 外、又必须看清命中行内的次数——两个维度都要数。"""

    BODY = "新词在先，旧词在后。\n"

    def _doc(self, ledger="", body=None):
        return ("---\n" + ledger + "---\n\n" + (body or self.BODY))

    def _prepare(self, queue, p):
        p.write_text(self._doc(
            ledger='asr_note: "合成示例 修正含：旧词->新词"\n'), encoding="utf-8")
        ids = queue.enqueue([_item(p, line=5, original="旧词", suggested="新词",
                                   context="旧词在后。", actions=[
            {"type": "file_edit", "path": str(p), "old": "旧词", "new": "新词"},
        ])])["added"]
        queue.resolve(ids[0], "accepted")
        assert p.read_text(encoding="utf-8") == self._doc(
            ledger='asr_note: "合成示例 修正含：旧词->新词"\n',
            body="新词在先，新词在后。\n")
        return ids[0]

    def test_same_line_twice_refused_and_nothing_written(self, queue, tmp_path):
        p = tmp_path / "twice.md"
        item_id = self._prepare(queue, p)
        before = p.read_text(encoding="utf-8")
        result = queue.resolve(item_id, "reopen", note="误裁回退")
        (entry,) = result["revert_log"]
        assert entry["ok"] is False, "一行两次出现不许报 reverted"
        assert "2 times on line 5" in entry["msg"]
        assert "need exactly 1" in entry["msg"]
        assert p.read_text(encoding="utf-8") == before, "一个字节都不能动"

    def test_single_occurrence_still_reverts(self, queue, tmp_path):
        # 收窄判据不能把正常的单处还原一起拦掉
        p = tmp_path / "once.md"
        p.write_text(self._doc(
            ledger='asr_note: "合成示例 修正含：旧词->新词"\n',
            body="正文里说的是旧词的事情。\n"), encoding="utf-8")
        ids = queue.enqueue([_item(p, line=5, original="旧词", suggested="新词",
                                   context="正文里说的是旧词的事情。", actions=[
            {"type": "file_edit", "path": str(p), "old": "旧词", "new": "新词"},
        ])])["added"]
        queue.resolve(ids[0], "accepted")
        assert "正文里说的是新词的事情。" in p.read_text(encoding="utf-8")
        result = queue.resolve(ids[0], "reopen", note="误裁回退")
        (entry,) = result["revert_log"]
        assert entry["ok"] is True
        assert p.read_text(encoding="utf-8") == self._doc(
            ledger='asr_note: "合成示例 修正含：旧词->新词"\n',
            body="正文里说的是旧词的事情。\n")


class TestRevertLedgerIsTheAsrNoteKeyNotTheWholeFrontmatter:
    """`_ledger_line_flags` 曾把**整个 frontmatter 块**标成台账。

    后果是「写得进、撤不回」：accept 路径的台账定义是
    `dictionary_processor._mask_ledger_spans`，它只屏蔽审计字段的值，
    于是 `title: 旧词相关会议` 能被 accept 改成 `新词相关会议`，reopen 却因整块
    被标成台账而拒绝还原——并且返回的理由是 "the replacement text survives
    only in the asr_note ledger"，把操作者引向一个根本不存在的排查方向。
    函数自己的 docstring 写的也是「or an `asr_note:` line anywhere」，作者本意
    从来不是「整个 frontmatter 都是台账」。"""

    def _doc(self, title="旧词相关会议", body="正文说的是别的事情。\n"):
        return (f"---\ntitle: {title}\n"
                'asr_note: "合成示例 修正含：别的->新词"\n'
                f"---\n\n{body}")

    def test_non_ledger_frontmatter_key_reverted_on_reopen(self, queue, tmp_path):
        p = tmp_path / "fm.md"
        before = self._doc()
        p.write_text(before, encoding="utf-8")
        ids = queue.enqueue([_item(p, line=2, original="旧词", suggested="新词",
                                   context="title: 旧词相关会议", actions=[
            {"type": "file_edit", "path": str(p), "old": "旧词", "new": "新词"},
        ])])["added"]
        accepted = queue.resolve(ids[0], "accepted")
        assert accepted["item"]["status"] == "accepted"
        assert "title: 新词相关会议" in p.read_text(encoding="utf-8"), \
            "accept 能改非台账 frontmatter 键——这是这个缺陷的另一半"
        result = queue.resolve(ids[0], "reopen", note="误裁回退")
        (entry,) = result["revert_log"]
        assert entry["ok"] is True, "reopen 必须能还原它写进过的键"
        assert p.read_text(encoding="utf-8") == before

    def test_asr_note_line_still_protected_from_revert(self, queue, tmp_path):
        # 收窄台账定义不能把 asr_note 的保护一起收窄：新形只活在台账里时，
        # reopen 仍必须一字不动，并且报出真实原因。
        p = tmp_path / "ledger-only.md"
        before = self._doc()
        p.write_text(before, encoding="utf-8")
        ids = queue.enqueue([_item(p, line=6, original="旧词", suggested="新词",
                                   actions=[
            {"type": "file_edit", "path": str(p), "old": "旧词", "new": "新词"},
        ])])["added"]
        queue.resolve(ids[0], "accepted")
        p.write_text(before, encoding="utf-8")   # 正文从未落改
        result = queue.resolve(ids[0], "reopen", note="误裁回退")
        assert p.read_text(encoding="utf-8") == before, "文件必须一字不动"
        (entry,) = result["revert_log"]
        assert entry["ok"] is False
        assert "asr_note ledger" in entry["msg"]
        assert "title" not in entry["msg"], "不许把操作者引向无关的 frontmatter 键"


@pytest.mark.parametrize("pending", [
    "asr_pending: [新词]",
    "asr_pending:\n  - candidate: 新词",
    'asr_pending: [\n"新词"\n]',
])
def test_reversal_preserves_pending_audit_but_can_revert_body(pending):
    from core.review_queue import _revert_one_body_occurrence
    audit_only = f"---\n{pending}\n---\n正文。\n"
    reverted, message = _revert_one_body_occurrence(audit_only, "新词", "旧词")
    assert reverted is None
    assert "audit metadata" in message
    with_body = audit_only + "正文出现新词。\n"
    reverted, message = _revert_one_body_occurrence(with_body, "新词", "旧词")
    assert reverted == audit_only + "正文出现旧词。\n"
    assert message == "reverted"


def test_body_and_ledger_validate_before_any_write(queue, tmp_path):
    file = tmp_path / "ledger.md"
    file.write_text('---\nasr_note: |\n  raw\n---\n原稿是旧词。\n')
    item_id = queue.enqueue([{"file": str(file), "original": "旧词", "suggested": "新词",
                              "context": "原稿是旧词。", "line": 5}])["added"][0]
    before = file.read_bytes()
    with pytest.raises(ReviewQueueError, match="multi-line"):
        queue.resolve(item_id, "accepted", authority="用户裁定：新词", ledger_entry="旧词→新词")
    assert file.read_bytes() == before
    assert queue.get(item_id).evidence is None
    assert queue.get(item_id).status == "pending"


def test_body_ledger_and_authority_readback_then_reopen(queue, tmp_path):
    file = tmp_path / "ledger.md"
    before = '---\r\nasr_note: "raw"\r\n---\r\n原稿是旧词。\r\n'.encode()
    file.write_bytes(before)
    item_id = queue.enqueue([{"file": str(file), "original": "旧词", "suggested": "新词",
                              "context": "原稿是旧词。", "line": 4}])["added"][0]
    queue.resolve(item_id, "accepted", authority="用户裁定：新词", ledger_entry="旧词→新词")
    assert '原稿是新词。\r\n'.encode() in file.read_bytes()
    assert '旧词→新词'.encode() in file.read_bytes()
    assert queue.get(item_id).status == "accepted"
    assert "用户裁定：新词" in queue.get(item_id).evidence
    result = queue.resolve(item_id, "reopen")
    assert all(entry["ok"] for entry in result["revert_log"])
    assert file.read_bytes() == before


def test_database_error_rolls_back_file_and_leaves_evidence_pending(queue, tmp_path, monkeypatch):
    file = tmp_path / "ledger.md"
    file.write_text('---\nasr_note: "raw"\n---\n原稿是旧词。\n')
    item_id = queue.enqueue([{"file": str(file), "original": "旧词", "suggested": "新词",
                              "context": "原稿是旧词。", "line": 4}])["added"][0]
    before = file.read_bytes()
    audit = queue._audit
    def fail_resolve(conn, action, *args):
        if action == "review_resolve":
            raise sqlite3.OperationalError("synthetic commit failure")
        return audit(conn, action, *args)
    monkeypatch.setattr(queue, "_audit", fail_resolve)
    with pytest.raises(ReviewQueueError, match="rollback incomplete=False"):
        queue.resolve(item_id, "accepted", authority="用户裁定：新词", ledger_entry="旧词→新词")
    assert file.read_bytes() == before
    assert queue.get(item_id).status == "pending"
    assert queue.get(item_id).evidence is None


def test_abrupt_exit_after_file_replace_is_recoverable_by_same_resolve(queue, tmp_path):
    import multiprocessing
    import os
    file = tmp_path / "ledger.md"
    file.write_text('---\nasr_note: "raw"\n---\n原稿是旧词。\n')
    item_id = queue.enqueue([{"file": str(file), "original": "旧词", "suggested": "新词",
                              "context": "原稿是旧词。", "line": 4}])["added"][0]
    def crash_after_write():
        original_write = queue._write_file
        def crash(path, content):
            original_write(path, content)
            os._exit(77)
        queue._write_file = crash
        queue.resolve(item_id, "accepted", authority="用户裁定：新词", ledger_entry="旧词→新词")
    process = multiprocessing.get_context("fork").Process(target=crash_after_write)
    process.start()
    process.join(10)
    assert process.exitcode == 77
    assert queue.get(item_id).status == "pending"
    assert queue.get(item_id).evidence is None
    assert "原稿是新词。" in file.read_text()
    assert "旧词→新词" in file.read_text()
    result = queue.resolve(item_id, "accepted", authority="用户裁定：新词", ledger_entry="旧词→新词")
    assert result["item"]["status"] == "accepted"
    assert file.read_text().count("旧词→新词") == 1
    assert "用户裁定：新词" in queue.get(item_id).evidence


def test_ledger_cannot_claim_a_different_correction(queue, tmp_path):
    file = tmp_path / "ledger.md"
    file.write_text('---\nasr_note: "raw"\n---\n原稿是旧词。\n')
    item_id = queue.enqueue([{"file": str(file), "original": "旧词", "suggested": "新词",
                              "context": "原稿是旧词。", "line": 4}])["added"][0]
    before = file.read_bytes()
    with pytest.raises(ReviewQueueError, match="actual resolved pair"):
        queue.resolve(item_id, "accepted", authority="用户裁定：新词", ledger_entry="旧词→另一词")
    assert file.read_bytes() == before
    assert queue.get(item_id).status == "pending"
    assert queue.get(item_id).evidence is None


@pytest.fixture
def stage1_deferral_queue(tmp_path, monkeypatch):
    from core.review_queue import ReviewQueue
    import core.review_queue as queue_module

    database = tmp_path / "synthetic.db"
    with sqlite3.connect(database) as connection:
        connection.executescript((Path(__file__).parent.parent / "core/schema.sql").read_text())
    fake_temp = tmp_path / "temp-staging"
    fake_temp.mkdir()
    monkeypatch.setattr(queue_module.tempfile, "gettempdir", lambda: str(fake_temp))
    queue = ReviewQueue(database)
    monkeypatch.setattr(commands_module, "_get_review_queue", lambda: queue)
    return queue


def _run_synthetic_stage1(path, corrections, monkeypatch, context_rules=None):
    """Exercise the real parser, Stage 1 engine and enqueue caller together."""
    import utils.config as config_module
    from cli.argument_parser import create_argument_parser

    service = SimpleNamespace(
        get_corrections_with_metadata=lambda domains: (
            corrections, {key: {"confidence": 0.5 if key != "garbledprefix" else 1.0}
                          for key in corrections}),
        load_context_rules=lambda domains: context_rules or [],
        get_domain_stats=lambda: {"synthetic": len(corrections)},
    )
    config = SimpleNamespace(
        paths=SimpleNamespace(people_roster_path=None),
        resources=SimpleNamespace(max_file_size=1_000_000, max_text_length=1_000_000),
    )
    monkeypatch.delenv("TRANSCRIPT_FIXER_PEOPLE_ROSTER", raising=False)
    monkeypatch.setattr(commands_module, "_get_service", lambda: service)
    monkeypatch.setattr(commands_module, "_load_trap_demotion_sets", lambda domains: (set(), set()))
    monkeypatch.setattr(config_module, "get_config", lambda: config)
    args = create_argument_parser().parse_args([
        "--input", str(path), "--stage", "1", "--domain", "synthetic",
    ])
    return commands_module.cmd_run_correction(args)


@pytest.mark.parametrize("reverse", [False, True])
def test_stage1_caller_preserves_each_raw_occurrence(stage1_deferral_queue, tmp_path,
                                                    monkeypatch, reverse):
    path = tmp_path / "repeats.md"
    text = "  先读 actor，再校对 actor，最后介绍 actor。  \n"
    path.write_bytes(text.encode("utf-8"))
    queue = stage1_deferral_queue
    status = _run_synthetic_stage1(path, {"actor": "agentic"}, monkeypatch)
    assert status["deferred"] == 3
    assert status["review_enqueued"] == 3
    rows = sorted(queue.list_items(), key=lambda item: item.context_offset)
    positions = [text.index("actor"), text.index("actor", text.index("actor") + 5), text.rindex("actor")]
    assert [item.context_offset for item in rows] == positions
    assert all(item.context_snippet == text.rstrip("\n") for item in rows)
    assert _run_synthetic_stage1(path, {"actor": "agentic"}, monkeypatch)["review_enqueued"] == 0
    assert path.read_bytes() == text.encode("utf-8")
    expected = text
    order = rows[::-1] if reverse else rows
    for index, row in enumerate(order):
        queue.resolve(row.id, "accepted")
        selected = positions[rows.index(row)]
        shift = sum(len("agentic") - len("actor") for prior in order[:index]
                    if prior.context_offset < selected)
        selected += shift
        expected = expected[:selected] + "agentic" + expected[selected + 5:]
        assert path.read_bytes() == expected.encode("utf-8")
        assert sum(item.status == "pending" for item in queue.list_items(status=None)) == 2 - index


def test_stage1_late_token_keeps_full_raw_line(stage1_deferral_queue, tmp_path, monkeypatch):
    path = tmp_path / "long-line.md"
    text = "  " + "说明；" * 100 + "请校对 actor。  \n"
    path.write_text(text, encoding="utf-8")
    assert _run_synthetic_stage1(path, {"actor": "agentic"}, monkeypatch)["review_enqueued"] == 1
    row = stage1_deferral_queue.list_items()[0]
    assert row.context_snippet == text.rstrip("\n")
    assert row.context_offset == text.index("actor") > 200
    stage1_deferral_queue.resolve(row.id, "accepted")
    assert path.read_text(encoding="utf-8") == text.replace("actor", "agentic")


@pytest.mark.parametrize("newline", ["\r\n", "\r"])
def test_stage1_normalized_newlines_do_not_claim_raw_offsets(stage1_deferral_queue, tmp_path,
                                                           monkeypatch, newline):
    path = tmp_path / "newlines.md"
    raw = ("先读 actor，再校对 actor。" + newline).encode("utf-8")
    path.write_bytes(raw)
    _run_synthetic_stage1(path, {"actor": "agentic"}, monkeypatch)
    rows = stage1_deferral_queue.list_items()
    assert len(rows) == 1
    assert rows[0].context_offset is None
    assert path.read_bytes() == raw


@pytest.mark.parametrize("replacement", ["short", "title\nsubtitle"])
def test_stage1_applied_context_change_never_supplies_evolving_offsets(stage1_deferral_queue,
                                                                     tmp_path, monkeypatch,
                                                                     replacement):
    path = tmp_path / "mixed.md"
    text = "garbledprefix 先读 actor，再校对 actor。\n"
    path.write_text(text, encoding="utf-8")
    _run_synthetic_stage1(path, {"actor": "agentic"}, monkeypatch, context_rules=[{
        "pattern": "garbledprefix", "replacement": replacement,
    }])
    rows = stage1_deferral_queue.list_items()
    assert rows
    assert all(row.context_offset is None for row in rows)
    assert path.read_text(encoding="utf-8") == text


def test_stage1_raw_count_mismatch_does_not_guess_occurrence(stage1_deferral_queue, tmp_path):
    from core.dictionary_processor import Change
    from core.review_queue import ReAnchorNeeded

    path = tmp_path / "mismatch.md"
    text = "先读 actor，再校对 actor。\n"
    path.write_text(text, encoding="utf-8")
    change = Change(1, "actor", "agentic", "dictionary", "synthetic", "high")
    commands_module._enqueue_deferrals([change], path, text, "synthetic",
                                      original_bytes=text.encode(), stage1_text=text)
    row = stage1_deferral_queue.list_items()[0]
    assert row.context_offset is None
    with pytest.raises(ReAnchorNeeded):
        stage1_deferral_queue.resolve(row.id, "accepted")
    assert path.read_text(encoding="utf-8") == text
    assert stage1_deferral_queue.get(row.id).status == "pending"


def test_stage1_cancelled_applied_changes_still_keep_null_offsets(stage1_deferral_queue,
                                                                tmp_path, monkeypatch):
    path = tmp_path / "cancelled-mixed.md"
    text = "garbledprefix 先读 actor，再校对 actor。\n"
    path.write_text(text, encoding="utf-8")
    status = _run_synthetic_stage1(path, {"actor": "agentic"}, monkeypatch, context_rules=[
        {"pattern": "garbledprefix", "replacement": "differentprefix"},
        {"pattern": "differentprefix", "replacement": "garbledprefix"},
    ])
    assert status["applied"] == 2
    assert (tmp_path / "cancelled-mixed_stage1.md").read_text(encoding="utf-8") == text
    assert all(row.context_offset is None for row in stage1_deferral_queue.list_items())


@pytest.mark.parametrize("overlap", [True, False])
def test_stage1_prefix_overlap_preserves_independent_candidates(stage1_deferral_queue, tmp_path, overlap):
    from core.dictionary_processor import DictionaryProcessor

    path = tmp_path / "prefixes.md"
    if overlap:
        # The longest variant owns its span. The short rule has two raw
        # matches but only one deferral, so its offset must not be guessed.
        text = "先读 actorish，再读 actor。\n"
        expected = {(1, "actorish", text.index("actorish")), (1, "actor", None)}
    else:
        second = "Then actor, torish, and actor."
        text = f"Read actorish.\n{second}\n"
        expected = {(1, "actorish", text.index("actorish")), (2, "actor", second.index("actor")),
                    (2, "actor", second.rindex("actor")), (2, "torish", second.index("torish"))}
    path.write_text(text, encoding="utf-8")
    pairs = {"actorish": "agentic", "actor": "agent", "torish": "tail"}
    processor = DictionaryProcessor(pairs, [], {key: {"confidence": 0.5} for key in pairs})
    output, changes = processor.process(text, review_mode=True, boundary_check=False)
    assert output == text
    assert len(changes) == len(expected)
    assert commands_module._enqueue_deferrals(changes, path, text, "synthetic",
                                             original_bytes=text.encode(), stage1_text=output) == len(expected)
    rows = stage1_deferral_queue.list_items()
    assert {(row.line_number, row.original_text, row.context_offset) for row in rows} == expected
    if overlap:
        short = next(row for row in rows if row.original_text == "actor")
        with pytest.raises(ReAnchorNeeded):
            stage1_deferral_queue.resolve(short.id, "accepted")
        assert stage1_deferral_queue.get(short.id).status == "pending"
    assert path.read_text(encoding="utf-8") == text
