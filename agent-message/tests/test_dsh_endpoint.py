#!/usr/bin/env python3
"""Exercise DSH through the normal CLI and the real filesystem wait backends."""

from concurrent.futures import ThreadPoolExecutor
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock


SPEC = importlib.util.spec_from_file_location(
    "dsh_test_peer", Path(__file__).resolve().parents[1] / "scripts" / "peer.py"
)
peer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(peer)

ROUTER = "dsh:router-1"
WORKER = "dsh:worker-1"
FIXTURE_UUID = "11111111-1111-4111-8111-111111111111"


class DshEndpointTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="peer dsh ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.state = self.root / "state"
        self.inboxes = self.state / "dsh-inbox"
        self.common = ["--state-dir", str(self.state), "--claude-home", str(self.root / "claude"),
                       "--codex-home", str(self.root / "codex"), "--antigravity-home", str(self.root / "agy"),
                       "--orca-bin", "none"]

    def command(self, *args, env=None, code=0, diagnostic=None):
        out, errors = io.StringIO(), io.StringIO()
        with (mock.patch.dict(os.environ, env or {}, clear=True),
              contextlib.redirect_stdout(out), contextlib.redirect_stderr(errors)):
            status = peer.main([*self.common, *args])
        self.assertEqual(status, code, (out.getvalue(), errors.getvalue()))
        if diagnostic is not None:
            self.assertIn(diagnostic, errors.getvalue())
        return json.loads(out.getvalue()) if out.getvalue() else None

    def request(self, target=WORKER, sender=ROUTER, reply_to=ROUTER, *extra):
        return self.command("send", target, "--from", sender, "--reply-to", reply_to,
                            "--kind", "request", "--topic", "fixture-work", "--expires-in", "60",
                            "--message", "  inspect fixture\r\n保留空格  \n", "--json", *extra)

    def receive(self, envelope, address, *, env_key="DSH_SESSION_ID"):
        envelope_file = self.root / "received.txt"
        envelope_file.write_bytes(envelope.encode("utf-8"))
        return self.command("coord", "receive", str(envelope_file), "--actor", address,
                            env={env_key: address.split(":", 1)[1]})

    def board_message(self, message_id):
        with contextlib.closing(peer.coordination.Board(self.state, read_only=True)) as board:
            return board.find_message(message_id)

    def test_exact_address_validation_and_rejection_before_send(self):
        for endpoint_id in ("a0", "Router_1.Prod-2", "a" * 128):
            self.assertEqual(peer.dsh_transport.parse_dsh_id(f"dsh:{endpoint_id}"), endpoint_id)
        for target in ("dsh:", "dsh:a", "dsh:.hidden", "dsh:../foo", "dsh:ab..cd", "dsh:a/b",
                       "dsh:a\\b", "dsh:a b", "dsh:ab\n", "dsh:ab\0", "dsh:é1", "dsh:" + "a" * 129):
            with self.subTest(target=target):
                self.assertRaises(peer.dsh_transport.DshError, peer.dsh_transport.parse_dsh_id, target)
                result = self.command("send", target, "--message", "fixture", "--json", code=peer.EXIT_TARGET)
                self.assertEqual(result["outcome"], "not_sent")
        for flag in ("--from", "--reply-to"):
            result = self.command("send", WORKER, flag, "dsh:../foo", "--message", "fixture", "--json",
                                  code=peer.EXIT_TARGET)
            self.assertEqual(result["outcome"], "not_sent")
        self.assertFalse(self.inboxes.exists())

    def test_symlink_inbox_directory_file_and_cursor_refused(self):
        outside = self.root / "outside"
        outside.mkdir(mode=0o700)
        sentinel = outside / "preserve.jsonl"
        sentinel.write_bytes(b"sentinel\n")
        sentinel.chmod(0o600)
        self.state.mkdir()
        self.inboxes.symlink_to(outside, target_is_directory=True)
        self.assertEqual(self.command("send", WORKER, "--message", "fixture", "--json", code=peer.EXIT_TARGET)["outcome"], "not_sent")
        self.command("inbox", WORKER, "--json", code=peer.EXIT_TRANSPORT)
        self.command("list", "--provider", "dsh", "--json", code=peer.EXIT_TRANSPORT,
                     diagnostic="DSH endpoint discovery failed")
        self.inboxes.unlink()
        self.inboxes.mkdir(mode=0o700)
        for name, target in (("worker-1.jsonl", sentinel), ("worker-1.cursor", outside / "missing")):
            with self.subTest(name=name):
                link = self.inboxes / name
                link.symlink_to(target)
                self.assertEqual(self.command("send", WORKER, "--message", "fixture", "--json",
                                              code=peer.EXIT_TARGET)["outcome"], "not_sent")
                self.command("inbox", WORKER, "--ack", "--json", code=peer.EXIT_TRANSPORT)
                self.command("verify", WORKER, "--message-id", "fixture-id", "--json", code=peer.EXIT_TRANSPORT)
                if name.endswith(".jsonl"):
                    self.command("list", "--provider", "dsh", "--json", code=peer.EXIT_TRANSPORT,
                                 diagnostic="unsafe DSH inbox file")
                link.unlink()
        self.assertEqual(sentinel.read_bytes(), b"sentinel\n")
        self.assertFalse((outside / "missing").exists())

    def test_case_alias_does_not_deliver_to_another_address(self):
        self.request()
        lower = self.inboxes / "worker-1.jsonl"
        upper = self.inboxes / "Worker-1.jsonl"
        original = lower.read_bytes()
        shares_file = upper.exists()
        self.command("send", "dsh:Worker-1", "--message", "fixture", "--json",
                     code=peer.EXIT_TARGET if shares_file else 0)
        self.assertEqual(lower.read_bytes(), original)

    def test_send_peek_ack_verify_and_discovery(self):
        empty = self.command("inbox", WORKER, "--ack", "--json")
        self.assertEqual(empty["acked_count"], 0)
        self.assertFalse(self.inboxes.exists())
        sent = self.request()
        self.assertEqual((sent["transport_status"], sent["delivery_status"], sent["route"]),
                         ("accepted", "accepted_durable_inbox", "dsh_inbox_queue"))
        inbox = self.inboxes / "worker-1.jsonl"
        cursor = self.inboxes / "worker-1.cursor"
        self.assertEqual(stat.S_IMODE(self.inboxes.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(inbox.stat().st_mode), 0o600)
        raw = inbox.read_bytes()
        stored = json.loads(raw)
        item, = self.command("inbox", WORKER, "--json")["items"]
        self.assertEqual(item["envelope"].encode(), stored["envelope"].encode())
        self.assertIn("  inspect fixture\r\n保留空格  \n", item["envelope"])
        self.assertEqual((item["message_id"], item["sender"], item["reply_to"], item["topic"],
                          item["kind"], item["thread_id"]),
                         (sent["message_id"], ROUTER, ROUTER, "fixture-work", "request", sent["message_id"]))
        self.assertTrue(item["ack_required"])
        self.assertFalse(cursor.exists())
        found = self.command("verify", WORKER, "--message-id", sent["message_id"], "--json")
        self.assertEqual((found["delivery_status"], found["line"], found["drained"]), ("verified_queued", 1, False))
        self.command("verify", WORKER, "--message-id", sent["message_id"][:8], "--json", code=peer.EXIT_UNVERIFIED)
        self.assertEqual(self.command("inbox", WORKER, "--ack", "--json")["acked_count"], 1)
        self.assertEqual(stat.S_IMODE(cursor.stat().st_mode), 0o600)
        self.assertEqual(int(cursor.read_text()), len(raw))
        self.assertEqual(inbox.read_bytes(), raw)
        self.assertEqual(self.command("inbox", WORKER, "--json")["items"], [])
        self.assertTrue(self.command("inbox", WORKER, "--all", "--json")["items"][0]["drained"])
        self.assertTrue(self.command("verify", WORKER, "--message-id", sent["message_id"], "--json")["drained"])
        row, = self.command("list", "--provider", "dsh", "--json")
        self.assertEqual((row["address"], row["status"], row["alive"]), (WORKER, "inbox_present", None))
        self.assertIn(row, self.command("list", "--provider", "all", "--json"))

    def test_record_byte_limit_accepts_exact_boundary_and_rejects_next_byte(self):
        limit = 1_048_576
        flags = ["--from", ROUTER, "--json"]
        sample = 'fixture é "quoted"\n'
        inbox = self.inboxes / "worker-1.jsonl"
        with (mock.patch.object(peer.time, "time", return_value=1_800_000_000.5),
              mock.patch.object(peer.coordination, "iso", return_value="2027-01-15T08:00:00.500000+00:00")):
            self.command("send", WORKER, *flags, "--message", sample)
            first = inbox.read_bytes()
            exact = sample + "x" * (limit - len(first))
            receipt = self.command("send", WORKER, *flags, "--message", exact)
            self.assertEqual(receipt["delivery_status"], "accepted_durable_inbox")
            before = inbox.read_bytes()
            self.assertTrue(before.startswith(first))
            line = before[len(first):]
            self.assertEqual(len(line), limit)
            self.assertTrue(line.endswith(b"\n"))
            self.assertEqual(json.loads(line)["message_id"], receipt["message_id"])
            for target in (WORKER, "dsh:worker-2"):
                with self.subTest(target=target):
                    error = self.command("send", target, *flags, "--message", exact + "x",
                                         code=peer.EXIT_USAGE)
                    self.assertEqual((error["status"], error["outcome"]), ("error", "not_sent"))
                    self.assertIn("1048577", error["error"])
                    self.assertIn("1048576", error["error"])
                    self.assertNotIn("delivery_status", error)
            self.assertEqual(inbox.read_bytes(), before)
            self.assertFalse((self.inboxes / "worker-2.jsonl").exists())

    def test_dsh_only_list_rejects_unsafe_directory_and_file(self):
        self.inboxes.mkdir(parents=True, mode=0o700)
        self.inboxes.chmod(0o755)
        error = self.command("list", "--provider", "dsh", "--json", code=peer.EXIT_TRANSPORT,
                             diagnostic="unsafe DSH inbox directory")
        self.assertEqual(error["status"], "error")
        self.inboxes.chmod(0o700)
        for name, mode in (("router-1.jsonl", 0o600), ("worker-1.jsonl", 0o644)):
            path = self.inboxes / name
            path.touch()
            path.chmod(mode)
        error = self.command("list", "--provider", "dsh", "--limit", "1", "--json",
                             code=peer.EXIT_TRANSPORT, diagnostic="unsafe DSH inbox file 'worker-1.jsonl'")
        self.assertEqual(error["status"], "error")

    def test_aggregate_discovery_preserves_legacy_rows_with_unsafe_dsh_storage(self):
        claude = {"sessionId": FIXTURE_UUID, "pid": 12345, "alive": True,
                  "socketExists": True, "name": "fixture"}
        codex = {"id": FIXTURE_UUID, "title": "fixture"}
        agy = {"address": f"antigravity:{FIXTURE_UUID}", "id": FIXTURE_UUID,
               "status": "idle", "alive": None, "reachable": True, "delivery_hint": "resume"}
        with (mock.patch.object(peer, "claude_registry", return_value=[claude]),
              mock.patch.object(peer, "codex_threads", return_value=[codex]),
              mock.patch.object(peer.antigravity_transport, "list_conversations", return_value=([agy], False))):
            legacy_rows = self.command("list", "--provider", "all", "--json")
            self.assertEqual([row["provider"] for row in legacy_rows], ["claude", "codex", "antigravity"])
            self.inboxes.mkdir(parents=True, mode=0o700)
            safe = self.inboxes / "router-1.jsonl"
            safe.touch()
            safe.chmod(0o600)
            self.inboxes.chmod(0o755)
            rows = self.command("list", "--provider", "all", "--json",
                                diagnostic="unsafe DSH inbox directory")
            self.assertEqual(rows, legacy_rows)

            self.inboxes.chmod(0o700)
            (self.inboxes / "worker-1.jsonl").symlink_to(safe)
            rows = self.command("list", "--json", diagnostic="unsafe DSH inbox file 'worker-1.jsonl'")
            self.assertEqual(rows[:3], legacy_rows)
            self.assertEqual([row["address"] for row in rows[3:]], [ROUTER])

    def test_bidirectional_dsh_with_coordination_settlement(self):
        sent = self.request()
        item, = self.command("inbox", WORKER, "--json")["items"]
        received = self.receive(item["envelope"], WORKER)
        self.assertEqual((received["status"], received["integrity"]), ("action_needed", "verified_prepared_core"))
        reply = self.command("reply", sent["message_id"][:8], "--message", "fixture result", "--json",
                             env={"DSH_SESSION_ID": "worker-1"})
        self.assert_round_trip(sent, reply, WORKER)

    def assert_round_trip(self, sent, reply, sender):
        self.assertEqual((reply["target"], reply["in_reply_to"], reply["thread_id"]),
                         (ROUTER, sent["message_id"], sent["message_id"]))
        replies = self.command("replies", ROUTER, "--message-id", sent["message_id"], "--json")
        match, = replies["replies"]
        self.assertEqual((match["sender"], match["reply_id"], match["evidence"]["kind"]),
                         (sender, reply["message_id"], "dsh_inbox_queue"))
        verified = self.command("verify", ROUTER, "--message-id", reply["message_id"], "--json")
        self.assertEqual(verified["delivery_status"], "verified_queued")
        item, = self.command("inbox", ROUTER, "--json")["items"]
        self.assertEqual((item["kind"], item["in_reply_to"], item["thread_id"]),
                         ("reply", sent["message_id"], sent["message_id"]))
        self.assertEqual(self.receive(match["envelope"], ROUTER)["integrity"], "verified_prepared_core")
        parent = self.board_message(sent["message_id"])
        self.assertEqual(parent["workflow"], "closed")
        self.assertIsNotNone(parent["received_at"])

    def test_antigravity_inbox_round_trip(self):
        target = f"antigravity:{FIXTURE_UUID}"
        fixture = {"id": FIXTURE_UUID, "address": target, "status": "running", "alive": True}
        with mock.patch.object(peer.antigravity_transport, "resolve_conversation", return_value=fixture):
            sent = self.request(target, ROUTER, ROUTER, "--antigravity-delivery", "queued")
        self.assertEqual(sent["route"], "antigravity_inbox_queue")
        item, = self.command("inbox", target, "--json")["items"]
        self.assertEqual((item["sender"], item["reply_to"]), (ROUTER, ROUTER))
        self.assertEqual(self.receive(item["envelope"], target, env_key="ANTIGRAVITY_CONVERSATION_ID")["status"],
                         "action_needed")
        reply = self.command("reply", sent["message_id"], "--message", "fixture result", "--json",
                             env={"ANTIGRAVITY_CONVERSATION_ID": FIXTURE_UUID})
        self.assert_round_trip(sent, reply, target)

    def test_explicit_dsh_reply_to_distinct_from_board_sender(self):
        sent = self.request(WORKER, "dsh:dispatch-1", ROUTER)
        item, = self.command("inbox", WORKER, "--json")["items"]
        self.assertEqual(self.receive(item["envelope"], WORKER)["status"], "action_needed")
        reply = self.command("reply", sent["message_id"], "--from", WORKER, "--message", "fixture result", "--json")
        self.assert_round_trip(sent, reply, WORKER)
        self.assertEqual(self.board_message(sent["message_id"])["sender"], "dsh:dispatch-1")
        self.assertFalse((self.inboxes / "dispatch-1.jsonl").exists())

    def test_claude_and_codex_send_preserve_dsh_return_address(self):
        claude_target = f"claude-session:{FIXTURE_UUID}"
        entry = {"sessionId": FIXTURE_UUID, "pid": 12345, "socketExists": True,
                 "name": "fixture", "alive": True, "messagingSocketPath": str(self.root / "socket")}
        socket = mock.Mock()
        with (mock.patch.object(peer, "claude_registry", return_value=[entry]),
              mock.patch.object(peer, "claude_token", return_value="fixture-only"),
              mock.patch.object(peer.socket, "socket", return_value=socket)):
            sent = self.request(claude_target)
        self.assertEqual(sent["transport_status"], "accepted")
        frame = json.loads(socket.sendall.call_args.args[0].splitlines()[1])
        envelope = frame["message"]["content"]
        self.assertIn(f"[reply: peer.py send {ROUTER}]", envelope)
        with contextlib.closing(peer.coordination.Board(self.state)) as board:
            result = board.receive(envelope, f"claude:{FIXTURE_UUID}")
        self.assertEqual(result["integrity"], "verified_prepared_core")

        codex_target = f"codex:{FIXTURE_UUID}"
        with (mock.patch.object(peer, "resolve_codex_entry", return_value={"id": FIXTURE_UUID}),
              mock.patch.object(peer.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "queued", "")) as run):
            sent = self.request(codex_target, ROUTER, ROUTER, "--codex-delivery", "queued")
        parsed = peer.parse_codex_envelope(run.call_args.args[0][-1])
        self.assertEqual((parsed["message_id"], parsed["sender"], parsed["reply_to"]),
                         (sent["message_id"], ROUTER, ROUTER))

    def test_whoami_and_auto_sender_fail_closed_on_host_conflict(self):
        for key in ("DSH_SESSION_ID", "GRU_DSH_SESSION_ID"):
            env = {key: "router-1"}
            self.assertEqual(self.command("whoami", "--json", env=env)["address"], ROUTER)
            with mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(peer.auto_sender(), ROUTER)
        for extra in ({"CLAUDE_CODE_SESSION_ID": FIXTURE_UUID}, {"CLAUDE_CODE_SESSION_NAME": "fixture"},
                      {"CODEX_THREAD_ID": FIXTURE_UUID}, {"ANTIGRAVITY_CONVERSATION_ID": FIXTURE_UUID},
                      {"GRU_DSH_SESSION_ID": "worker-1"}):
            with self.subTest(extra=extra):
                env = {"DSH_SESSION_ID": "router-1", **extra}
                self.command("whoami", "--json", env=env, code=peer.EXIT_TARGET)
                self.assertEqual(self.command("send", WORKER, "--message", "fixture", "--json", env=env,
                                              code=peer.EXIT_TARGET)["outcome"], "not_sent")
        self.command("whoami", "--json", env={"DSH_SESSION_ID": "", "GRU_DSH_SESSION_ID": "router-1"},
                     code=peer.EXIT_TARGET)
        self.assertFalse(self.state.exists())

    def test_coord_start_renew_status_and_release_validate_current_actor(self):
        ownership = ["--scope", "fixture", "--task", "fixture-task", "--actor", ROUTER]
        env = {"GRU_DSH_SESSION_ID": "router-1", "CODEX_THREAD_ID": FIXTURE_UUID}
        self.command("coord", "start", *ownership, env={}, code=peer.EXIT_TARGET)
        self.assertFalse(self.state.exists())
        claimed = self.command("coord", "start", *ownership, "--resource", "fixture-resource", env=env)
        self.assertEqual((claimed["status"], claimed["actor"]), ("registered", ROUTER))
        self.assertEqual(self.command("coord", "renew", *ownership, env=env)["status"], "renewed")
        result = self.command("coord", "status", "--actor", ROUTER, "--scope", "fixture", env=env)
        self.assertEqual(result["owners"][0]["owner"], ROUTER)
        self.assertEqual(self.command("coord", "release", *ownership, env=env)["status"], "released")

    def test_wait_for_missing_inbox_and_correlated_reply_on_both_backends(self):
        for use_kqueue in (False, True):
            if use_kqueue and not peer.peer_wait._kqueue_available():
                continue
            for mode in ("inbox", "reply"):
                with self.subTest(use_kqueue=use_kqueue, mode=mode):
                    target = f"dsh:wait-{int(use_kqueue)}-{mode}"
                    watched = self.inboxes / f"{target.removeprefix('dsh:')}.jsonl"
                    body = "in_reply_to: request-fixture\nresult" if mode == "reply" else "result"
                    criteria = ["--message-id", "request-fixture"] if mode == "reply" else ["--inbox"]
                    started = threading.Event()
                    original_check = peer.read_dsh_inbox

                    def observe_empty(*args, **kwargs):
                        snapshot = original_check(*args, **kwargs)
                        if not snapshot["exists"]:
                            started.set()
                        return snapshot

                    def append():
                        self.assertTrue(started.wait(2))
                        self.assertFalse(watched.exists())
                        time.sleep(0.1)
                        peer.send_dsh(target, body, WORKER, WORKER, "fixture-reply", self.state)

                    with (ThreadPoolExecutor(max_workers=1) as writers,
                          mock.patch.object(peer, "read_dsh_inbox", side_effect=observe_empty),
                          mock.patch.object(peer.peer_wait, "_kqueue_available", return_value=use_kqueue)):
                        append_result = writers.submit(append)
                        result = self.command("wait", *criteria, target, "--timeout", "3", "--json")
                        append_result.result()
                    self.assertEqual((result["status"], result["mode"], result["backend"]),
                                     ("ready", mode, "kqueue" if use_kqueue else "poll"))
                    self.assertLess(result["waited_seconds"], 2)

    def test_send_wait_reply_uses_dsh_sender_inbox(self):
        started = threading.Event()
        original_read = peer.read_dsh_inbox

        def watch_receiver(*args, **kwargs):
            if args[1] == ROUTER:
                started.set()
            return original_read(*args, **kwargs)

        def answer():
            self.assertTrue(started.wait(2))
            item, = original_read(self.state, WORKER)["items"]
            peer.send_dsh(ROUTER, f"in_reply_to: {item['message_id']}\nfixture result",
                          WORKER, WORKER, "fixture-reply", self.state)

        with (ThreadPoolExecutor(max_workers=1) as writers,
              mock.patch.object(peer, "read_dsh_inbox", side_effect=watch_receiver)):
            reply = writers.submit(answer)
            sent = self.command("send", WORKER, "--from", ROUTER, "--message", "fixture",
                                "--wait-reply", "3", "--json")
            reply.result()
        self.assertEqual(sent["reply_wait"]["replies"]["replies"][0]["reply_id"], "fixture-reply")
        self.assertLess(sent["reply_wait"]["waited_seconds"], 2)

    def test_concurrent_append_and_ack_and_partial_record(self):
        def append(number):
            peer.send_dsh(WORKER, "fixture", ROUTER, ROUTER, f"fixture-{number}", self.state)

        with ThreadPoolExecutor(max_workers=8) as pool:
            writes = [pool.submit(append, number) for number in range(24)]
            acknowledgements = [pool.submit(peer.read_dsh_inbox, self.state, WORKER, ack=True) for _ in range(4)]
            for write in writes:
                write.result()
            acknowledged = [item["message_id"] for result in acknowledgements for item in result.result()["items"]]
        acknowledged.extend(item["message_id"] for item in peer.read_dsh_inbox(self.state, WORKER, ack=True)["items"])
        self.assertCountEqual(acknowledged, [f"fixture-{number}" for number in range(24)])
        cursor = self.inboxes / "worker-1.cursor"
        before = cursor.read_bytes()
        with (self.inboxes / "worker-1.jsonl").open("ab") as stream:
            stream.write(b'{"v":1')
        self.command("inbox", WORKER, "--ack", "--json", code=peer.EXIT_TRANSPORT)
        self.command("send", WORKER, "--message", "fixture", "--json", code=peer.EXIT_TRANSPORT)
        self.assertEqual(cursor.read_bytes(), before)

    def test_damaged_wire_identity_is_neither_verified_nor_acked(self):
        sent = self.request()
        inbox = self.inboxes / "worker-1.jsonl"
        record = json.loads(inbox.read_bytes())
        record["reply_to"] = "dsh:unrelated-1"
        inbox.write_text(json.dumps(record) + "\n", encoding="utf-8")
        self.command("verify", WORKER, "--message-id", sent["message_id"], "--json", code=peer.EXIT_TRANSPORT)
        self.command("inbox", WORKER, "--ack", "--json", code=peer.EXIT_TRANSPORT)
        self.assertFalse((self.inboxes / "worker-1.cursor").exists())


if __name__ == "__main__":
    unittest.main()
