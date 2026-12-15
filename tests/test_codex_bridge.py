"""Exercise the bridge with an actual stdio peer, never a model request."""
import sys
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
        result = {"account": None if case == "logged-out" else {"type": "chatgpt", "email": "not-for-ui"},
                  "requiresOpenaiAuth": True}
    elif method == "mcpServerStatus/list":
        disabled = "mcp_servers.test.enabled=false" in sys.argv
        exposed = case == "mcp" or (case == "thread_mcp" and p.get("threadId") == "thread-1")
        result = {"data": [{"name": "test", "tools": {} if disabled and not exposed else {"local": {}}}]}
    elif method in ("thread/start", "thread/resume"):
        assert case != "probe"
        assert "mcp_servers.test.enabled=false" in sys.argv
        assert p["sandbox"] == "read-only" and p["approvalPolicy"] == "never"
        assert p["cwd"] == os.getcwd()
        if case == "resume":
            assert method == "thread/resume" and p["threadId"] == "thread-1"
        else:
            assert method == "thread/start"
        result = {"thread": {"id": "thread-1"}, "approvalPolicy": "never",
                  "cwd": os.path.dirname(os.getcwd()) if case == "cwd" else os.getcwd(),
                  "sandbox": {"type": "dangerFullAccess" if case == "unsafe" else "readOnly"}}
    elif method == "turn/start":
        assert p["threadId"] == "thread-1"
        assert p["sandboxPolicy"] == {"type": "readOnly", "networkAccess": False}
        assert "回路" in p["input"][0]["text"] and "3.5" in p["input"][0]["text"]
        if case == "rpc-error":
            send(id=msg["id"], error={"code": 123, "message": "sensitive detail"})
            continue
        send(id=msg["id"], result={"turn": {"id": "turn-1", "status": "inProgress"}})
        if case == "request":
            send(id=900, method="item/commandExecution/requestApproval", params={})
            continue
        for tid, phase, text in [("elsewhere","final_answer","unrelated"), ("turn-1","commentary","working"),
                                 ("turn-1","final_answer","可以")]:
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
    def peer(self, case):
        return patch.object(codex_bridge, "_command", return_value=[
            sys.executable, "-u", "-X", "utf8", "-c", PEER, case
        ])

    def test_probe_is_private_and_starts_no_thread(self):
        with self.peer("probe"):
            result = codex_bridge.probe()
            self.assertTrue(result["available"])
            self.assertIn("0.177.4", result["version"])
            self.assertNotIn("not-for-ui", str(result))
        with self.peer("logged-out"):
            self.assertFalse(codex_bridge.probe()["available"])

    def test_new_and_continued_chat_only_return_current_final_message(self):
        for case, previous in (("fresh", None), ("resume", "thread-1")):
            with self.subTest(case=case), self.peer(case):
                self.assertEqual(codex_bridge.ask("回路", {"load": 3.5}, previous),
                                 {"text": "可以", "thread_id": "thread-1"})

    def test_fail_closed(self):
        for case in ("logged-out", "unsafe", "rpc-error", "request", "failed", "cwd", "mcp", "thread_mcp"):
            with self.subTest(case=case), self.peer(case):
                with self.assertRaises(RuntimeError) as err:
                    codex_bridge.ask("回路", {"load": 3.5})
                self.assertNotIn("sensitive detail", str(err.exception))

    def test_invalid_input_never_starts_codex(self):
        with patch.object(codex_bridge, "_command") as command:
            for args in (("", {}), ("问题", {"t": float("inf")}), ("问", {}, "../x")):
                with self.assertRaises(ValueError):
                    codex_bridge.ask(*args)
            command.assert_not_called()

    def test_deadline(self):
        with self.peer("timeout"), patch.object(codex_bridge, "TIMEOUT", 0.3):
            with self.assertRaisesRegex(RuntimeError, "超时"):
                codex_bridge.ask("回路", {"load": 3.5})
