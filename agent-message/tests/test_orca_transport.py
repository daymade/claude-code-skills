#!/usr/bin/env python3
"""Isolated unit tests for the Orca orchestration transport in agent-message."""

from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest


SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import orca_transport  # noqa: E402
import peer  # noqa: E402


FAKE_ORCA_SCRIPT = """#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path

state_path = Path(os.environ["FAKE_ORCA_STATE"])
state = json.loads(state_path.read_text(encoding="utf-8"))
argv = sys.argv[1:]

if state.get("mode") == "runtime_unavailable":
    print(json.dumps({"ok": False, "error": {"code": "runtime_unavailable", "message": "Orca app is not running"}}))
    sys.exit(1)
if state.get("mode") == "bad_json":
    print("not json")
    sys.exit(0)
if state.get("mode") == "unknown_error":
    print(json.dumps({"ok": False, "error": {"code": "internal_failure", "message": "transport dropped"}}))
    sys.exit(1)

if argv[:2] == ["bot", "list"]:
    print(json.dumps({"ok": True, "result": {"bots": state.get("bots", [])}}))
    sys.exit(0)

if argv[:2] == ["bot", "chats"]:
    bot_name = argv[argv.index("--bot") + 1]
    chats = state.get("chats", {}).get(bot_name, [])
    print(json.dumps({"ok": True, "result": {"bot": bot_name, "chats": chats}}))
    sys.exit(0)

if argv[:2] == ["orchestration", "send"]:
    body = sys.stdin.read()
    to_val = argv[argv.index("--to") + 1]
    msg_type = argv[argv.index("--type") + 1]
    priority = argv[argv.index("--priority") + 1]
    subject = argv[argv.index("--subject") + 1]
    chat = argv[argv.index("--chat") + 1] if "--chat" in argv else None
    sender = argv[argv.index("--from") + 1] if "--from" in argv else None
    on_srv = argv[argv.index("--on") + 1] if "--on" in argv else None
    on_cli = argv[argv.index("--on-client") + 1] if "--on-client" in argv else None
    run_id = argv[argv.index("--run") + 1] if "--run" in argv else None
    thread_id = argv[argv.index("--thread-id") + 1] if "--thread-id" in argv else None

    if state.get("mode") == "invalid_argument":
        print(json.dumps({"ok": False, "error": {"code": "invalid_argument", "message": "bad argument"}}))
        sys.exit(1)

    seq = len(state.get("messages", [])) + 1
    msg_id = f"msg_fake_{seq:04d}"
    to_handle = f"orca_session_id:{chat}" if chat else to_val
    record = {
        "id": msg_id,
        "from_handle": sender,
        "to_handle": to_handle,
        "subject": subject,
        "body": body,
        "type": msg_type,
        "priority": priority,
        "thread_id": thread_id,
        "read": 0,
        "delivered_at": "2026-01-01T00:00:01Z",
        "created_at": "2026-01-01T00:00:00Z",
        "on_server": on_srv,
        "on_client": on_cli,
        "run_id": run_id or "run_unbound",
    }
    state.setdefault("sent", []).append({"argv": argv, "record": record})
    state.setdefault("messages", []).insert(0, record)
    state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"ok": True, "result": {"messageId": msg_id, "next": "Delivered to Orca."}}))
    sys.exit(0)

if argv[:2] == ["orchestration", "inbox"]:
    if state.get("mode") == "inbox_unavailable":
        print(json.dumps({"ok": False, "error": {"code": "runtime_unavailable", "message": "inbox temporarily unavailable"}}))
        sys.exit(1)
    term = argv[argv.index("--terminal") + 1] if "--terminal" in argv else None
    state.setdefault("inbox_calls", []).append({"argv": argv, "terminal": term})
    state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    msgs = state.get("messages", [])
    if term is not None:
        msgs = [m for m in msgs if m.get("to_handle") == term]
    print(json.dumps({"ok": True, "result": {"messages": msgs}}))
    sys.exit(0)

print(json.dumps({"ok": False, "error": {"code": "invalid_argument", "message": f"unexpected argv: {argv}"}}))
sys.exit(1)
"""


class OrcaTransportTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.state_dir = self.root / "peer-state"
        self.orca_state_file = self.root / "fake-orca-state.json"
        self.orca_bin = self.root / "fake-orca"
        self.orca_bin.write_text(FAKE_ORCA_SCRIPT, encoding="utf-8")
        self.orca_bin.chmod(stat.S_IRWXU)
        self._write_orca_state({
            "bots": [
                {"id": "bot-1", "name": "Coordinator", "agent": "antigravity", "paused": False, "specialty": "Main ops"},
                {"id": "bot-2", "name": "OpsBot", "agent": "codex", "paused": True, "specialty": "Standby"},
            ],
            "chats": {
                "Coordinator": [
                    {"id": "chat-home-1", "title": "Home", "home": True, "closed": False, "lastActivityAt": 1700000002},
                    {"id": "chat-task-2", "title": "Release Sweep", "home": False, "closed": False, "lastActivityAt": 1700000001},
                    {"id": "chat-closed-3", "title": "Archived", "home": False, "closed": True, "lastActivityAt": 1700000000},
                ],
                "OpsBot": [],
            },
            "messages": [
                {
                    "id": "msg_existing_read",
                    "from_handle": "codex:11111111-1111-1111-1111-111111111111",
                    "to_handle": "orca_session_id:chat-task-2",
                    "subject": "Already read",
                    "body": "hello already read",
                    "type": "status",
                    "priority": "normal",
                    "thread_id": None,
                    "read": 1,
                    "delivered_at": "2026-01-01T00:00:01Z",
                    "created_at": "2026-01-01T00:00:00Z",
                },
                {
                    "id": "msg_reply_001",
                    "from_handle": "orca_session_id:chat-task-2",
                    "to_handle": "orca_session_id:chat-home-1",
                    "subject": "Re: check",
                    "body": "confirmed rebased cleanly",
                    "type": "status",
                    "priority": "normal",
                    "thread_id": "msg_parent_001",
                    "read": 0,
                    "delivered_at": "2026-01-01T00:02:00Z",
                    "created_at": "2026-01-01T00:02:00Z",
                },
            ],
            "sent": [],
        })
        self.common = [
            "--state-dir", str(self.state_dir),
            "--claude-home", str(self.root / "claude"),
            "--codex-home", str(self.root / "codex"),
            "--antigravity-home", str(self.root / "agy"),
            "--orca-bin", str(self.orca_bin),
        ]

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _write_orca_state(self, data: dict) -> None:
        self.orca_state_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def _read_orca_state(self) -> dict:
        return json.loads(self.orca_state_file.read_text(encoding="utf-8"))

    def _run(self, *args: str, expected_code: int = 0, env_extra: dict | None = None, use_common: bool = True) -> tuple[str, str]:
        old_env = os.environ.copy()
        try:
            for k in (
                "CODEX_THREAD_ID", "CODEX_SESSION_ID",
                "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_SESSION_NAME", "CLAUDE_CODE_MESSAGING_SOCKET",
                "ANTIGRAVITY_CONVERSATION_ID", "DSH_SESSION_ID", "GRU_DSH_SESSION_ID", "ORCA_CLI_COMMAND",
            ):
                os.environ.pop(k, None)
            os.environ["FAKE_ORCA_STATE"] = str(self.orca_state_file)
            if env_extra:
                os.environ.update(env_extra)
            out, err = io.StringIO(), io.StringIO()
            argv = ([*self.common, *args] if use_common else list(args))
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = peer.main(argv)
            self.assertEqual(code, expected_code, f"rc={code} != {expected_code}\nstdout={out.getvalue()}\nstderr={err.getvalue()}")
            return out.getvalue(), err.getvalue()
        finally:
            os.environ.clear()
            os.environ.update(old_env)

    def test_parse_orca_target_valid_and_invalid(self) -> None:
        p = orca_transport.parse_orca_target("orca:bot:Coordinator/chat-task-2")
        self.assertEqual(p["cli_to"], "bot:Coordinator")
        self.assertEqual(p["chat"], "chat-task-2")
        self.assertEqual(p["to_handle"], "orca_session_id:chat-task-2")

        p_unicode = orca_transport.parse_orca_target("orca:bot:中文助手/chat-1")
        self.assertEqual(p_unicode["bot"], "中文助手")

        self.assertEqual(orca_transport.parse_orca_target("orca:dispatch:d-42")["cli_to"], "dispatch:d-42")
        self.assertEqual(orca_transport.parse_orca_target("orca:run:r-9")["cli_to"], "run:r-9")
        self.assertEqual(orca_transport.parse_orca_target("orca:term:term_abc")["cli_to"], "term_abc")
        self.assertEqual(orca_transport.parse_orca_target("orca:session:s-1")["cli_to"], "orca_session_id:s-1")

        for bad in (
            "orca:",
            "orca:bot:",
            "orca:bot:-injected",
            "orca:bot:Name/-badchat",
            "orca:dispatch:../escape",
            "orca:unknown:123",
            "orca:term:bad\nline",
        ):
            with self.assertRaises(orca_transport.OrcaTargetError, msg=f"should reject {bad!r}"):
                orca_transport.parse_orca_target(bad)

    def test_list_provider_orca_and_all_and_unavailable(self) -> None:
        out, _ = self._run("list", "--provider", "orca", "--json")
        rows = json.loads(out)
        addresses = [r["address"] for r in rows]
        self.assertEqual(
            addresses,
            [
                "orca:bot:Coordinator",
                "orca:bot:Coordinator/chat-home-1",
                "orca:bot:Coordinator/chat-task-2",
                "orca:bot:OpsBot",
            ],
        )
        # Closed chat must be omitted
        self.assertNotIn("orca:bot:Coordinator/chat-closed-3", addresses)

        # --provider all includes Orca rows
        out_all, _ = self._run("list", "--provider", "all", "--json")
        self.assertTrue(any(r["provider"] == "orca" for r in json.loads(out_all)))

        # Runtime unavailable: strict fail on --provider orca, graceful skip on --provider all
        st = self._read_orca_state()
        st["mode"] = "runtime_unavailable"
        self._write_orca_state(st)
        self._run("list", "--provider", "orca", "--json", expected_code=peer.EXIT_TRANSPORT)
        out_all_down, _ = self._run("list", "--provider", "all", "--json")
        self.assertEqual([r for r in json.loads(out_all_down) if r["provider"] == "orca"], [])

    def test_send_verify_and_inbox_roundtrip(self) -> None:
        tricky_body = "Line 1 with 'single' & \"double\" quotes\nLine 2 with `backticks` and $(echo nope) and 中文"
        out, _ = self._run(
            "send", "orca:bot:Coordinator/chat-task-2",
            "--message", tricky_body,
            "--orca-priority", "urgent",
            "--orca-subject", "Rebase alert",
            "--orca-on", "remote-mac",
            "--wait", "1",
            "--json",
        )
        receipt = json.loads(out)
        self.assertEqual(receipt["provider"], "orca")
        self.assertEqual(receipt["transport_status"], "accepted")
        self.assertEqual(receipt["delivery_status"], "verified_delivered")
        self.assertEqual(receipt["orca_message_id"], "msg_fake_0003")
        # Blocking #2 regression: peer.py UUID must NOT be clobbered by orca_message_id
        self.assertNotEqual(receipt["message_id"], receipt["orca_message_id"])
        self.assertEqual(receipt["orca_type"], "status")
        self.assertEqual(receipt["orca_priority"], "urgent")

        sent = self._read_orca_state()["sent"][0]["record"]
        self.assertIn(tricky_body, sent["body"])
        self.assertEqual(sent["on_server"], "remote-mac")
        self.assertEqual(sent["to_handle"], "orca_session_id:chat-task-2")

        # Verify by BOTH Orca msg_id and real peer.py UUID
        v1, _ = self._run("verify", "orca:bot:Coordinator", "--message-id", "msg_fake_0003", "--json")
        self.assertEqual(json.loads(v1)["delivery_status"], "verified_delivered")
        v2, _ = self._run("verify", "orca:bot:Coordinator/chat-task-2", "--message-id", receipt["message_id"], "--json")
        self.assertEqual(json.loads(v2)["delivery_status"], "verified_delivered")
        # Blocking #7c regression: loose substring must NOT verify
        self._run("verify", "orca:bot:Coordinator/chat-task-2", "--message-id", "tricky", "--json", expected_code=peer.EXIT_UNVERIFIED)

        # Verify read=1 returns verified_read
        v_read, _ = self._run("verify", "orca:bot:Coordinator", "--message-id", "msg_existing_read", "--json")
        self.assertEqual(json.loads(v_read)["delivery_status"], "verified_read")

        # Inbox returns unread by default, and includes read with --all
        in_unread, _ = self._run("inbox", "orca:bot:Coordinator/chat-task-2", "--json")
        unread_ids = [i["message_id"] for i in json.loads(in_unread)["items"]]
        self.assertIn("msg_fake_0003", unread_ids)
        self.assertNotIn("msg_existing_read", unread_ids)

        in_all, _ = self._run("inbox", "orca:bot:Coordinator/chat-task-2", "--all", "--json")
        all_ids = [i["message_id"] for i in json.loads(in_all)["items"]]
        self.assertIn("msg_existing_read", all_ids)

        # --ack fails closed on Orca inbox
        self._run("inbox", "orca:bot:Coordinator/chat-task-2", "--ack", "--json", expected_code=peer.EXIT_USAGE)

    def test_send_request_maps_to_question_and_rejects_bad_combinations(self) -> None:
        out, _ = self._run(
            "send", "orca:bot:Coordinator",
            "--kind", "request",
            "--topic", "status-check",
            "--expires-in", "120",
            "--orca-chat", "chat-home-1",
            "--message", "Please confirm status",
            "--json",
        )
        receipt = json.loads(out)
        self.assertEqual(receipt["orca_type"], "question")
        self.assertEqual(receipt["target"], "orca:bot:Coordinator/chat-home-1")

        # Bot target rejects non-bot --orca-type dispatch
        self._run(
            "send", "orca:bot:Coordinator",
            "--orca-type", "dispatch",
            "--message", "nope",
            "--json",
            expected_code=peer.EXIT_TARGET,
        )

        # Conflicting chat IDs fail closed
        self._run(
            "send", "orca:bot:Coordinator/chat-home-1",
            "--orca-chat", "chat-task-2",
            "--message", "conflict",
            "--json",
            expected_code=peer.EXIT_TARGET,
        )

        # Mutual exclusion of --orca-on and --orca-on-client
        self._run(
            "send", "orca:bot:Coordinator",
            "--orca-on", "srv1",
            "--orca-on-client", "cli1",
            "--message", "conflict",
            "--json",
            expected_code=peer.EXIT_TARGET,
        )

    def test_error_outcome_classification_not_sent_vs_unknown(self) -> None:
        st = self._read_orca_state()
        st["mode"] = "invalid_argument"
        self._write_orca_state(st)
        out1, _ = self._run("send", "orca:bot:Coordinator", "--message", "hi", "--json", expected_code=peer.EXIT_TRANSPORT)
        self.assertEqual(json.loads(out1)["outcome"], "not_sent")

        st["mode"] = "unknown_error"
        self._write_orca_state(st)
        out2, _ = self._run("send", "orca:bot:Coordinator", "--message", "hi", "--json", expected_code=peer.EXIT_TRANSPORT)
        self.assertEqual(json.loads(out2)["outcome"], "unknown")

    def test_orca_replies(self) -> None:
        # Add an original message whose own id == thread_id to ensure it is NOT echoed as a reply
        st = self._read_orca_state()
        st["messages"].append({
            "id": "msg_parent_001",
            "from_handle": "orca_session_id:chat-home-1",
            "to_handle": "orca_session_id:chat-home-1",
            "subject": "Original self-threaded",
            "body": "original",
            "type": "question",
            "priority": "normal",
            "thread_id": "msg_parent_001",
            "read": 1,
            "delivered_at": "2026-01-01T00:01:00Z",
            "created_at": "2026-01-01T00:01:00Z",
        })
        self._write_orca_state(st)

        out, _ = self._run("replies", "orca:bot:Coordinator/chat-home-1", "--message-id", "msg_parent_001", "--json")
        data = json.loads(out)
        self.assertEqual(data["reply_status"], "found")
        self.assertEqual(data["reply_count"], 1)
        self.assertEqual(data["replies"][0]["reply_id"], "msg_reply_001")
        # Exact chat target must pass --terminal filter
        self.assertEqual(self._read_orca_state()["inbox_calls"][-1]["terminal"], "orca_session_id:chat-home-1")

        # Blocking #3 regression: wait --message-id and wait --inbox succeed via --orca-bin
        w_rep, _ = self._run("wait", "--message-id", "msg_parent_001", "orca:bot:Coordinator/chat-home-1", "--timeout", "1", "--json")
        self.assertEqual(json.loads(w_rep)["status"], "ready")
        w_inb, _ = self._run("wait", "--inbox", "orca:bot:Coordinator/chat-home-1", "--timeout", "1", "--json")
        self.assertEqual(json.loads(w_inb)["status"], "ready")

    def test_orca_sender_normalization_and_non_orca_sender_reply_merge(self) -> None:
        # 1) Orca bot with Unicode + slash as --from normalizes cleanly to orca_session_id:<chat>
        out_bot, _ = self._run(
            "send", "orca:bot:Coordinator/chat-home-1",
            "--from", "orca:bot:中文助手/chat-task-2",
            "--message", "handoff from unicode bot",
            "--json",
        )
        self.assertEqual(json.loads(out_bot)["transport_status"], "accepted")
        self.assertEqual(self._read_orca_state()["sent"][-1]["record"]["from_handle"], "orca_session_id:chat-task-2")

        # 2) Non-Orca sender sends request to Orca bot; Bot replies in Orca inbox with thread_id=orca_msg_id
        sender = "antigravity:22222222-2222-2222-2222-222222222222"
        out_req, _ = self._run(
            "send", "orca:bot:Coordinator/chat-home-1",
            "--from", sender,
            "--kind", "request",
            "--topic", "rebase-check",
            "--expires-in", "120",
            "--message", "Did you rebase?",
            "--json",
        )
        req_receipt = json.loads(out_req)
        peer_uuid = req_receipt["message_id"]
        orca_msg_id = req_receipt["orca_message_id"]

        st = self._read_orca_state()
        st["messages"].insert(0, {
            "id": "msg_bot_reply_99",
            "from_handle": "orca_session_id:chat-home-1",
            "to_handle": sender,
            "subject": "Re: rebase-check",
            "body": "Yes, rebased onto new main.",
            "type": "status",
            "priority": "normal",
            "thread_id": orca_msg_id,
            "read": 0,
            "delivered_at": "2026-01-01T00:05:00Z",
            "created_at": "2026-01-01T00:05:00Z",
        })
        self._write_orca_state(st)

        # Query replies using the ORIGINAL peer.py UUID (not even needing the Orca msg_id!)
        rep_out, _ = self._run("replies", sender, "--message-id", peer_uuid, "--json")
        rep = json.loads(rep_out)
        self.assertEqual(rep["reply_status"], "found")
        self.assertEqual(rep["reply_count"], 1)
        self.assertEqual(rep["replies"][0]["reply_id"], "msg_bot_reply_99")
        self.assertIn("rebased onto new main", rep["replies"][0]["envelope"])

    def test_post_send_verify_error_preserves_accepted_and_does_not_mark_not_sent(self) -> None:
        # Blocking #1 regression: inbox error after successful send must NOT downgrade to not_sent
        st = self._read_orca_state()
        st["mode"] = "inbox_unavailable"
        self._write_orca_state(st)

        out, _ = self._run(
            "send", "orca:bot:Coordinator/chat-task-2",
            "--message", "already sent",
            "--wait", "0.5",
            "--json",
            expected_code=peer.EXIT_UNVERIFIED,
        )
        receipt = json.loads(out)
        self.assertEqual(receipt["transport_status"], "accepted")
        self.assertEqual(receipt["delivery_status"], "accepted_unverified")
        self.assertIn("verify_error", receipt)
        self.assertEqual(len(self._read_orca_state()["sent"]), 1)

        # Board row must be committed as accepted, never not_sent
        board = peer.coordination.Board(self.state_dir, read_only=True)
        try:
            row = board.find_message(receipt["message_id"])
            self.assertIsNotNone(row)
            self.assertEqual(row["state"], "accepted")
        finally:
            board.close()

    def test_orca_chat_canonicalization_dedup_reply_and_thread_id(self) -> None:
        # Blocking #4 & #7a & #7d & NB #4 & #5 regressions
        r1_out, _ = self._run(
            "send", "orca:bot:Coordinator",
            "--orca-chat", "chat-home-1",
            "--from", "dsh:sender-1",
            "--kind", "request",
            "--topic", "deploy-check",
            "--expires-in", "120",
            "--message", "Check home chat",
            "--json",
        )
        r1 = json.loads(r1_out)
        self.assertEqual(r1["target"], "orca:bot:Coordinator/chat-home-1")

        # Second request with SAME topic to a DIFFERENT --orca-chat must NOT be suppressed_pending
        r2_out, _ = self._run(
            "send", "orca:bot:Coordinator",
            "--orca-chat", "chat-task-2",
            "--from", "dsh:sender-1",
            "--kind", "request",
            "--topic", "deploy-check",
            "--expires-in", "120",
            "--message", "Check task chat",
            "--json",
        )
        r2 = json.loads(r2_out)
        self.assertEqual(r2["transport_status"], "accepted")
        self.assertEqual(r2["target"], "orca:bot:Coordinator/chat-task-2")

        # Orca inbox item must enrich coord metadata (kind=request, topic=deploy-check)
        inb_out, _ = self._run("inbox", "orca:bot:Coordinator/chat-home-1", "--json")
        inb_items = json.loads(inb_out)["items"]
        req_item = next(i for i in inb_items if i["orca_message_id"] == r1["orca_message_id"])
        self.assertEqual(req_item["kind"], "request")
        self.assertEqual(req_item["topic"], "deploy-check")
        self.assertTrue(req_item["ack_required"])

        # Uncoordinated Orca item must keep full msg_... id in next_command and canonical reply_to
        raw_item = next(i for i in inb_items if i["message_id"] == "msg_reply_001")
        self.assertEqual(raw_item["reply_to"], "orca:session:chat-task-2")
        self.assertIn("msg_reply_001", raw_item["next_command"])

        # peer.py reply from orca:bot:Coordinator/chat-home-1 on board UUID must succeed
        rep_out, _ = self._run(
            "reply", r1["message_id"],
            "--from", "orca:bot:Coordinator/chat-home-1",
            "--message", "Home chat confirmed",
            "--json",
        )
        self.assertEqual(json.loads(rep_out)["transport_status"], "accepted")

        # peer.py reply on uncoordinated Orca msg_id from Orca target must find parent and send --thread-id
        rep_uncoord_out, _ = self._run(
            "reply", "msg_reply_001",
            "--from", "orca:bot:Coordinator/chat-home-1",
            "--message", "Thanks for update",
            "--json",
        )
        rep_uncoord = json.loads(rep_uncoord_out)
        self.assertEqual(rep_uncoord["target"], "orca:session:chat-task-2")
        self.assertEqual(self._read_orca_state()["sent"][-1]["record"]["thread_id"], "msg_reply_001")

        # Blocking #7b regression: Orca sender querying replies by peer UUID correlates via orca_message_id
        o_req_out, _ = self._run(
            "send", "orca:bot:Coordinator/chat-task-2",
            "--from", "orca:bot:Coordinator/chat-home-1",
            "--kind", "request",
            "--topic", "sync",
            "--expires-in", "120",
            "--message", "sync please",
            "--json",
        )
        o_req = json.loads(o_req_out)
        st = self._read_orca_state()
        st["messages"].insert(0, {
            "id": "msg_sync_reply_77",
            "from_handle": "orca_session_id:chat-task-2",
            "to_handle": "orca_session_id:chat-home-1",
            "subject": "Re: sync",
            "body": "synced!",
            "type": "status",
            "priority": "normal",
            "thread_id": o_req["orca_message_id"],
            "read": 0,
            "delivered_at": "2026-01-01T00:06:00Z",
            "created_at": "2026-01-01T00:06:00Z",
        })
        self._write_orca_state(st)
        o_rep_out, _ = self._run("replies", "orca:bot:Coordinator/chat-home-1", "--message-id", o_req["message_id"], "--json")
        o_rep = json.loads(o_rep_out)
        self.assertEqual(o_rep["reply_status"], "found")
        self.assertEqual(o_rep["replies"][0]["reply_id"], "msg_sync_reply_77")

    def test_unicode_zero_chat_bot_subject_guards_and_precedence(self) -> None:
        # Blocking #5 regression: Unicode bot with 0 chats must not crash on --terminal
        st = self._read_orca_state()
        st["bots"].append({"id": "bot-3", "name": "中文助手", "agent": "antigravity", "paused": False, "specialty": "CN"})
        st["chats"]["中文助手"] = []
        self._write_orca_state(st)

        inb_cn, _ = self._run("inbox", "orca:bot:中文助手", "--json")
        self.assertEqual(json.loads(inb_cn)["provider"], "orca")

        # Blocking #6 regression: default subject skips [peer-coordination: ...] JSON and strips leading '-'
        self._run("send", "orca:bot:Coordinator/chat-home-1", "--message", "- bullet body line", "--json")
        subj = self._read_orca_state()["sent"][-1]["record"]["subject"]
        self.assertFalse(subj.startswith("[peer-coordination:"))
        self.assertFalse(subj.startswith("-"))
        self.assertEqual(subj, "bullet body line")

        # Explicit leading '-' subject and empty option strings fail closed
        self._run("send", "orca:bot:Coordinator", "--orca-subject=--help", "--message", "hi", "--json", expected_code=peer.EXIT_TARGET)
        self._run("send", "orca:bot:Coordinator", "--orca-subject", "   ", "--message", "hi", "--json", expected_code=peer.EXIT_TARGET)
        self._run("send", "orca:bot:Coordinator", "--orca-on", "", "--message", "hi", "--json", expected_code=peer.EXIT_TARGET)
        self._run("send", "orca:bot:Coordinator", "--orca-run", "", "--message", "hi", "--json", expected_code=peer.EXIT_TARGET)

        # NB #1 regression: explicit --orca-bin overrides ORCA_CLI_COMMAND=none on list --provider all
        prev = os.environ.get("ORCA_CLI_COMMAND")
        os.environ["ORCA_CLI_COMMAND"] = "none"
        try:
            out_all, _ = self._run("list", "--provider", "all", "--json")
            self.assertTrue(any(r["provider"] == "orca" for r in json.loads(out_all)))
        finally:
            if prev is None:
                os.environ.pop("ORCA_CLI_COMMAND", None)
            else:
                os.environ["ORCA_CLI_COMMAND"] = prev

        # NB #2 regression: --cwd filters out Orca rows on --provider orca
        out_cwd, _ = self._run("list", "--provider", "orca", "--cwd", str(self.root), "--json")
        self.assertEqual(json.loads(out_cwd), [])

        # NB #5 regression: NUL byte in --orca-bin raises OrcaUnavailableError (not ValueError)
        with self.assertRaises(orca_transport.OrcaUnavailableError):
            orca_transport.resolve_orca_binary("/tmp/bad\x00orca")


if __name__ == "__main__":
    unittest.main()
