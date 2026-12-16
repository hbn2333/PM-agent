"""Exercise the bridge with an actual stdio peer, never a model request."""
import json
import sys
import threading
import time
import unittest
from unittest.mock import patch

import codex_bridge


PEER = r"""
import json, os, sys, time
case = sys.argv[1]
assert not os.listdir()

def send(**data):
    print(json.dumps(data), flush=True)

for raw in sys.stdin:
    msg = json.loads(raw)
    method = msg.get("method")
    p = msg.get("params", {})
    if case == "timeout":
        time.sleep(10)
    if method == "initialized":
        continue
    if method == "initialize":
        result = {"userAgent": "Codex Desktop/0.177.4 (Windows)"}
    elif method == "account/read":
        assert p["refreshToken"] is False
        if case == "malformed":
            print("sensitive detail", flush=True)
            sys.exit(0)
        if case in ("routing", "account-error"):
            detail = "workspace routing discovery timed out" if case == "routing" else "sensitive detail"
            send(id=msg["id"], error={"code": -32603, "message": detail})
            continue
        result = {"account": None if case == "logged-out" else {"type": "chatgpt", "email": "not-for-ui"},
                  "requiresOpenaiAuth": True}
    elif method == "mcpServerStatus/list":
        disabled = "mcp_servers.test.enabled=false" in sys.argv
        exposed = case == "mcp" or (case == "thread_mcp" and p.get("threadId") == "thread-1")
        result = {"data": [{"name": "test", "tools": {} if disabled and not exposed else {"local": {}}}]}
    elif method in ("thread/start", "thread/resume"):
        assert case != "probe"
        assert "mcp_servers.test.enabled=false" in sys.argv
        if case == "lost-before-turn":
            sys.exit(0)
        assert p["sandbox"] == "read-only" and p["approvalPolicy"] == "never"
        if case == "benchmark":
            advice = p["developerInstructions"]
            assert "代拟" in advice and "基准" in advice and "方腔" not in advice
            assert "热流" in advice and "温差" in advice
        assert p["cwd"] == os.getcwd()
        if case == "resume" or case.startswith("mpi-"):
            assert method == "thread/resume" and p["threadId"] == "thread-1"
        else:
            assert method == "thread/start"
        result = {"thread": {"id": "thread-1"}, "approvalPolicy": "never",
                  "cwd": os.path.dirname(os.getcwd()) if case == "cwd" else os.getcwd(),
                  "sandbox": {"type": "dangerFullAccess" if case == "unsafe" else "readOnly"}}
    elif method == "turn/start":
        assert p["threadId"] == "thread-1"
        assert p["sandboxPolicy"] == {"type": "readOnly", "networkAccess": False}
        if not case.startswith("mpi-"):
            assert "回路" in p["input"][0]["text"] and "3.5" in p["input"][0]["text"]
            assert "outputSchema" not in p
        if case == "lost-before-ack":
            sys.exit(0)
        if case == "rpc-error":
            send(id=msg["id"], error={"code": 123, "message": "sensitive detail"})
            continue
        send(id=msg["id"], result={"turn": {"id": "turn-1", "status": "inProgress"}})
        if case == "lost-after-ack":
            sys.exit(0)
        if case == "cancel":
            interrupt = json.loads(next(sys.stdin))
            assert interrupt["method"] == "turn/interrupt"
            assert interrupt["params"] == {"threadId":"thread-1","turnId":"turn-1"}
            sys.exit(0)
        if case == "request":
            send(id=900, method="item/commandExecution/requestApproval", params={})
            continue
        answer = (json.dumps({"action":"run","text":"拟运行","inputs":{"processes":0}})
                  if case == "mpi-plan" else "可以")
        for tid, phase, text in [("elsewhere","final_answer","unrelated"), ("turn-1","commentary","working"),
                                 ("turn-1","final_answer",answer)]:
            item = {"type": "agentMessage", "phase": phase, "text": text}
            send(method="item/completed", params={"threadId": "thread-1", "turnId": tid, "item": item})
        status = "failed" if case == "failed" else "completed"
        send(method="turn/completed", params={"threadId": "thread-1", "turn": {"id":"turn-1","status":status}})
        continue
    elif not method and msg["id"] == 900:
        assert msg.get("result", {}).get("decision") == "decline"
        send(method="turn/completed", params={"threadId":"thread-1", "turn":{"id":"turn-1","status":"failed"}})
        continue
    else:
        raise AssertionError(method)
    send(id=msg["id"], result=result)
"""


class BridgeTests(unittest.TestCase):
    def test_local_mpi_reference_scope_cannot_be_inferred_from_project_alone(self):
        for plugin in ("heat-mpi", "mass-mpi", "phase-mpi", "rbc-mpi", "poiseuille-mpi"):
            with self.subTest(plugin=plugin):
                local = dict(plugin=plugin, reference=True, phase="plan")
                rules = codex_bridge._instructions({"local_compute":local})
                self.assertIn("独立参考", rules)
                self.assertIn("明确要求", rules)
                self.assertIn("scope", rules)
                self.assertIn("model", rules)
                local["phase"] = "review"
                self.assertIn("独立参考", codex_bridge._instructions({"local_compute":local}))

    def test_invalid_local_requests_stop_before_submitting_a_turn(self):
        with patch.object(codex_bridge, "_command") as command:
            for local in ({"plugin":"custom.exe","phase":"plan"},
                          {"plugin":"rbc-mpi","phase":"execute"},
                          {"plugin":"poiseuille-mpi","phase":"plan"}):
                with self.assertRaises(ValueError):
                    codex_bridge.ask("请算", {"local_compute":local})
            with self.assertRaises(ValueError):
                codex_bridge.ask("请算", {}, output_schema="bad")
            command.assert_not_called()

    def test_local_mpi_schema_and_permissions_are_scoped_to_each_turn(self):
        schema = {"type":"object", "properties":{
            "action":{"type":"string","enum":["run","answer"]}, "text":{"type":"string"},
            "inputs":{"type":"object","properties":{"processes":{"type":"integer"}},
                      "required":["processes"],"additionalProperties":False}},
            "required":["action","text","inputs"],"additionalProperties":False}
        sent = {}
        send = codex_bridge._RPC.send

        def record(rpc, **packet):
            sent[packet.get("method")] = packet.get("params")
            send(rpc, **packet)

        for phase, expected in (("plan", "processes=0"), ("review", "实算"), ("advice", "本机计算")):
            with self.subTest(phase=phase), self.peer("mpi-" + phase), \
                    patch.object(codex_bridge._RPC, "send", record):
                sent.clear()
                local = dict(plugin="poiseuille-mpi", phase=phase, defaults={"processes":0})
                if phase == "review":
                    local["latest"] = {"profile_error":0.000123}
                reply = codex_bridge.ask("请帮我运行泊肃叶案例", {"local_compute":local},
                                         "thread-1", output_schema=schema if phase == "plan" else None)
                self.assertEqual(reply["thread_id"], "thread-1")
                rules = sent["thread/resume"]["developerInstructions"]
                self.assertIn(expected, rules)
                self.assertIn("泊肃叶", rules)
                turn = sent["turn/start"]
                prompt = turn["input"][0]["text"]
                self.assertIn("PM-Agent 4.2", prompt)
                if phase == "plan":
                    self.assertEqual(turn["outputSchema"], schema)
                    self.assertEqual(json.loads(reply["text"])["action"], "run")
                else:
                    self.assertNotIn("outputSchema", turn)
                    self.assertEqual(reply["text"], "可以")
                    if phase == "review":
                        self.assertIn("0.000123", prompt)

    def test_benchmark_consultation_distinguishes_proposals_from_measurements(self):
        with self.peer("benchmark"):
            reply = codex_bridge.ask("回路换热参数请代拟", {"spec":{"topic":"convection","kind":"research"},
                                   "result":{"benchmark":{"pr":3.5}}})
        self.assertEqual(reply["text"],"可以")

    def peer(self, case, *following):
        # Each process needs fresh arguments: the isolated peer adds its own MCP flags.
        cases = iter((case, *following))
        return patch.object(codex_bridge, "_command", side_effect=lambda: [
            sys.executable, "-u", "-X", "utf8", "-c", PEER, next(cases, case)
        ])

    def test_windows_folder_lock_does_not_lose_or_replay_a_turn(self):
        busy=PermissionError()
        busy.winerror=32
        with patch.object(codex_bridge.tempfile,'TemporaryDirectory') as create, \
                patch.object(codex_bridge.time,'sleep'):
            folder=create.return_value
            folder.name='missing-session-directory'
            folder.cleanup.side_effect=[busy,busy,None]
            with codex_bridge._session_directory("pm-check-") as path:
                self.assertEqual(path,folder.name)
            self.assertEqual(folder.cleanup.call_count,3)
            create.assert_called_once()
            folder.cleanup.side_effect=busy
            with codex_bridge._session_directory("pm-advice-"):
                pass
            folder.cleanup.side_effect=FileNotFoundError()
            with self.assertRaises(FileNotFoundError), codex_bridge._session_directory("pm-check-"):
                pass

    def test_probe_is_private_and_starts_no_thread(self):
        with self.peer("probe"):
            result = codex_bridge.probe()
            self.assertTrue(result["available"])
            self.assertIn("0.177.4", result["version"])
            self.assertNotIn("not-for-ui", str(result))
        with self.peer("logged-out"):
            result = codex_bridge.probe()
            self.assertFalse(result["available"])
            self.assertFalse(result.get("retryable"))
        with self.peer("routing") as command:
            result = codex_bridge.probe()
            self.assertFalse(result["available"])
            self.assertTrue(result["retryable"])
            self.assertIn("工作区", result["detail"])
            command.assert_called_once()

    def test_reconnect_before_submission_rechecks_isolation_and_sends_only_once(self):
        statuses, sent = [], []
        send = codex_bridge._RPC.send

        def record(rpc, **packet):
            sent.append(packet.get("method"))
            send(rpc, **packet)

        with self.peer("routing", "fresh", "lost-before-turn", "fresh", "resume"), \
                patch.object(codex_bridge, "RETRY_DELAYS", (0, 0)), \
                patch.object(codex_bridge._RPC, "send", record):
            reply = codex_bridge.ask("回路", {"load": 3.5}, "thread-1", on_status=statuses.append)
        self.assertEqual(reply, {"text": "可以", "thread_id": "thread-1"})
        # Two fresh discovery/isolation checks plus the final resumed thread check.
        self.assertEqual(sent.count("mcpServerStatus/list"), 5)
        self.assertEqual(sent.count("thread/resume"), 2)
        self.assertEqual(sent.count("turn/start"), 1)
        self.assertEqual(statuses[0]["phase"], "connecting")
        self.assertEqual(statuses[-1]["phase"], "answering")
        self.assertEqual(statuses[-1]["attempt"], 3)
        self.assertEqual([s["attempt"] for s in statuses if s["phase"] == "reconnecting"], [2, 3])
        self.assertTrue(all(s["max_attempts"] == 3 for s in statuses))
        self.assertNotIn("not-for-ui", str(statuses))

    def test_routing_timeout_retries_are_bounded(self):
        with self.peer("routing") as command, patch.object(codex_bridge, "RETRY_DELAYS", (0, 0)):
            with self.assertRaisesRegex(codex_bridge.ConnectionFailure, "超时.*未发送"):
                codex_bridge.ask("回路", {"load": 3.5})
            self.assertEqual(command.call_count, 3)

    def test_no_replay_after_turn_start_even_if_acknowledgement_was_lost(self):
        for case in ("lost-before-ack", "lost-after-ack"):
            with self.subTest(case=case), self.peer(case) as command:
                with self.assertRaisesRegex(codex_bridge.ConnectionFailure, "未自动重发"):
                    codex_bridge.ask("回路", {"load": 3.5})
                self.assertEqual(command.call_count, 2)

    def test_cancel_during_reconnect_delay_stops_before_next_peer(self):
        cancel = threading.Event()
        waiting = []

        def status(event):
            if event["phase"] == "reconnecting":
                waiting.append(time.monotonic())
                threading.Timer(.05, cancel.set).start()

        with self.peer("routing") as command, patch.object(codex_bridge, "RETRY_DELAYS", (3, 3)):
            with self.assertRaises(codex_bridge.ConsultationCancelled):
                codex_bridge.ask("回路", {"load": 3.5}, cancel=cancel, on_status=status)
            command.assert_called_once()
        self.assertTrue(waiting)
        self.assertLess(time.monotonic() - waiting[0], 2)

    def test_new_and_continued_chat_only_return_current_final_message(self):
        for case, previous in (("fresh", None), ("resume", "thread-1")):
            with self.subTest(case=case), self.peer(case):
                self.assertEqual(codex_bridge.ask("回路", {"load": 3.5}, previous),
                                 {"text": "可以", "thread_id": "thread-1"})

    def test_fail_closed(self):
        early = ("logged-out", "account-error", "malformed")
        for case in (*early, "unsafe", "rpc-error", "request", "failed", "cwd", "mcp", "thread_mcp"):
            with self.subTest(case=case), self.peer(case) as command:
                with self.assertRaises(RuntimeError) as err:
                    codex_bridge.ask("回路", {"load": 3.5})
                self.assertNotIn("sensitive detail", str(err.exception))
                self.assertEqual(command.call_count, 1 if case in early else 2)

    def test_invalid_input_never_starts_codex(self):
        with patch.object(codex_bridge, "_command") as command:
            for args in (("", {}), ("问题", {"t": float("inf")}), ("问", {}, "../x")):
                with self.assertRaises(ValueError):
                    codex_bridge.ask(*args)
            command.assert_not_called()

    def test_deadline(self):
        with self.peer("timeout") as command, patch.object(codex_bridge, "TIMEOUT", 0.3):
            with self.assertRaisesRegex(RuntimeError, "超时"):
                codex_bridge.ask("回路", {"load": 3.5})
            command.assert_called_once()

    def test_no_submission_after_expiring_during_setup(self):
        rpc = unittest.mock.Mock()
        with patch.object(codex_bridge, "_advice_session") as session, \
                patch.object(codex_bridge, "TIMEOUT", 0):
            session.return_value.__enter__.return_value = rpc, "thread-1"
            with self.assertRaisesRegex(codex_bridge.ConnectionFailure, "超时.*未发送"):
                codex_bridge.ask("回路", {"load": 3.5})
            rpc.call.assert_not_called()

    def test_cancel_before_start_does_not_launch_a_process(self):
        cancel = threading.Event()
        cancel.set()
        with patch.object(codex_bridge, "_command") as command:
            with self.assertRaises(codex_bridge.ConsultationCancelled):
                codex_bridge.ask("回路", {"load": 3.5}, cancel=cancel)
            command.assert_not_called()

    def test_cancel_interrupts_only_current_turn_without_waiting_for_output(self):
        cancel = threading.Event()
        processes = []
        answer = codex_bridge._RPC.answer

        def awaiting_reply(rpc, thread, turn):
            processes.append(rpc.process)
            # No further packets will arrive until the peer sees turn/interrupt.
            threading.Timer(.1, cancel.set).start()
            return answer(rpc, thread, turn)

        with self.peer("cancel"), patch.object(codex_bridge, "TIMEOUT", 4), \
                patch.object(codex_bridge._RPC, "answer", awaiting_reply):
            with self.assertRaises(codex_bridge.ConsultationCancelled):
                codex_bridge.ask("回路", {"load": 3.5}, cancel=cancel)
        self.assertEqual([process.returncode for process in processes], [0])
        with self.peer("fresh"):
            reply = codex_bridge.ask("回路", {"load": 3.5}, cancel=threading.Event())
            self.assertEqual(reply["text"], "可以")

    def test_cancel_during_unresponsive_initialization_reaps_peer(self):
        cancel = threading.Event()
        processes = []
        receive = codex_bridge._RPC.receive

        def initializing(rpc):
            processes.append(rpc.process)
            threading.Timer(.1, cancel.set).start()
            return receive(rpc)

        with self.peer("timeout"), patch.object(codex_bridge, "TIMEOUT", 4), \
                patch.object(codex_bridge._RPC, "receive", initializing):
            with self.assertRaises(codex_bridge.ConsultationCancelled):
                codex_bridge.ask("回路", {"load": 3.5}, cancel=cancel)
        self.assertEqual(len(processes), 1)
        self.assertIsNotNone(processes[0].returncode)
