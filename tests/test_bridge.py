"""Acceptance at the launcher, JSON-RPC and offline execution boundaries."""
from pathlib import Path
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "_tools"))


class PortableTools(unittest.TestCase):
    def test_stdio_never_runs_unreviewed_commands(self):
        cli = "richy.py" if (ROOT / "richy.py").exists() else "richy"
        calls = [("initialize", {"protocolVersion": "2025-06-18"}),
                 ("tools/list", {}),
                 ("tools/call", {"name": "sandbox_run", "arguments": {"argv": ["sh", "-c", "echo no"]}}),
                 ("tools/call", {"name": "sandbox_run", "arguments": {"argv": ["python3", "-c", "pass"]}}),
                 ("tools/call", {"name": "github_issue", "arguments": {"number": True}})]
        requests = [dict(jsonrpc="2.0", id=n, method=k, params=v) for n, (k, v) in enumerate(calls)]
        raw = "\n".join(map(json.dumps, requests)) + "\n"
        run = subprocess.run([sys.executable, str(ROOT / cli), "bridge", "serve", "--worker"],
                             cwd=ROOT, input=raw, text=True, capture_output=True, timeout=25)
        self.assertEqual(run.returncode, 0, run.stderr[:300])
        answers = [json.loads(s) for s in run.stdout.splitlines()]
        self.assertEqual(len(answers), len(calls))
        self.assertEqual(answers[0]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual([t["name"] for t in answers[1]["result"]["tools"]], ["sandbox_run"])
        self.assertTrue(all(row.get("result", {}).get("isError") for row in answers[2:]))

    def test_missing_backend_and_private_files(self):
        import bridge
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("test_a.py", ".env", ".env.py", "secrets.py", "key.pem", "tokens.json"):
                (root/name).write_text("private")
            with zipfile.ZipFile(io.BytesIO(bridge.snapshot(root))) as archive:
                self.assertEqual(archive.namelist(), ["test_a.py"])
            with patch.object(bridge, "backend", return_value=None):
                with self.assertRaises(ValueError):
                    bridge.run(root, ["python3", "-m", "unittest", "discover"])

    def test_policy_and_read_only_scopes(self):
        import bridge
        self.assertEqual(bridge.review(["python3", "-m", "unittest", "discover"]), "allow")
        for argv in ([], "bash", ["node", "--eval", "1"], ["bash", "-c", "exit"], ["python3", "-m", "pip"],
                     ["python3", "-m", "unittest", "../../a.py"], ["python3", "-m", "unittest", "-c;pwd"]):
            self.assertNotEqual(bridge.review(argv), "allow")
        with patch.dict(os.environ, {"RICHY_GITHUB_REPO": "owner/project", "RICHY_LINEAR_TEAM": "EX",
                                     "LINEAR_API_KEY": "fictional"}):
            self.assertIn("github_issue", bridge.available(False))
            self.assertIn("linear_issue", bridge.available(False))
            with self.assertRaises(ValueError):
                bridge.invoke("linear_issue", {"id": "WRONG-1"}, ROOT, False)
            with self.assertRaises(ValueError):
                bridge.invoke("github_issue", {"number": 1, "repo": "another/repo"}, ROOT, False)
            with self.assertRaises(ValueError):
                bridge.invoke("github_issue", {"number": 1}, ROOT, True)


    def test_guard_stays_scoped_to_client_and_worker(self):
        import guard
        settings = {"guarded_tools": True, "opencode_review": True}
        a, env = ["claude", "--print", "--tools", "Read,Write"], {}
        guard.attach(a, env, settings, ROOT, worker=True)
        config = json.loads(a[a.index("--mcp-config")+1])
        self.assertIn("--worker", config["mcpServers"]["richy"]["args"])
        self.assertIn("--strict-mcp-config", a)
        self.assertNotIn("Bash", " ".join(a))
        b = ["codex", "--sandbox", "workspace-write", "start"]
        guard.attach(b, {}, settings, ROOT)
        self.assertEqual(b[-3:], ["--sandbox", "workspace-write", "start"])
        self.assertIn("mcp_servers.richy.command", " ".join(b))
        c = ["opencode", "mini", "--standalone", "--agent", "richy-ask", "--prompt", "start"]
        with patch.object(guard, "check_profile") as check:
            guard.attach(c, env, settings, ROOT)
            check.assert_called_once()
        config = json.loads(env["OPENCODE_CONFIG_CONTENT"])
        self.assertIn({"action": "shell", "resource": "*", "effect": "deny"}, config["permissions"])
        self.assertIn({"action": "edit", "resource": "*", "effect": "ask"}, config["permissions"])
        self.assertEqual(env["RICHY_REVIEW_EDITS"], "1")
        self.assertNotIn("--auto", c)
        self.assertFalse(config["mcp"]["servers"]["richy"]["codemode"])
        with self.assertRaises(ValueError):
            guard.attach(c, env, settings, ROOT)

    def test_guard_full_tui_takes_agent_and_model_from_config(self):
        import guard
        settings = {"guarded_tools": True, "opencode_review": True}
        args = ["opencode", "--standalone", "--prompt", "start"]
        env = {"OPENCODE_CONFIG_CONTENT": json.dumps({"model": "m/x", "default_agent": "richy-ask"})}
        with patch.object(guard, "check_profile") as check:
            guard.attach(args, env, settings, ROOT)
            check.assert_called_once()
        config = json.loads(env["OPENCODE_CONFIG_CONTENT"])
        self.assertEqual(config["default_agent"], "build")
        self.assertEqual(config["model"], "m/x")
        self.assertIn({"action": "edit", "resource": "*", "effect": "ask"}, config["permissions"])
        self.assertNotIn("--agent", args)
        self.assertTrue(args[-1].startswith("start Use the injected checkpoint"))

    def test_guard_requires_loaded_denials(self):
        import guard
        fake = [{"id": "build", "permissions": [{"action": "*", "effect": "allow", "resource": "*"}]}]
        with patch.object(guard.subprocess, "run") as call:
            for payload in [fake, [], None, "unexpected"]:
                call.return_value.stdout = json.dumps(payload)
                with self.assertRaises(ValueError):
                    guard.check_profile("opencode", ROOT, {}, "build")
            for action in ("shell", "external_directory"):
                fake[0]["permissions"].append({"action": action, "effect": "deny", "resource": "*"})
            call.return_value.stdout = json.dumps(fake)
            guard.check_profile("opencode", ROOT, {}, "build")

    def test_issue_tools_pin_destination(self):
        import bridge
        with patch.dict(os.environ, {"RICHY_GITHUB_REPO": "demo/project", "RICHY_LINEAR_TEAM": "EX",
                                     "LINEAR_API_KEY": "mock-value"}):
            with patch("bridge.subprocess.run") as gh:
                gh.return_value.stdout = '{"number":5}'
                self.assertEqual(bridge.invoke("github_issue", {"number": 5}, ROOT, False), {"number": 5})
                self.assertIn("repos/demo/project/issues/5", gh.call_args.args[0])
            with patch("bridge.urllib.request.build_opener") as opener:
                opener.return_value.open.return_value.__enter__.return_value.read.return_value = (
                    b'{"data":{"issue":{"identifier":"EX-2","title":"example"}}}')
                self.assertEqual(bridge.invoke("linear_issue", {"id":"EX-2"}, ROOT, False)["title"], "example")
                req = opener.return_value.open.call_args.args[0]
                self.assertEqual(req.full_url, "https://api.linear.app/graphql")
                self.assertNotIn(b"mock-value", req.data)


    def test_chat_tools_require_bound_nonworker_launcher(self):
        import bridge
        params = {"name": "resume", "arguments": {"session_id": "other"}}
        self.assertTrue(bridge.dispatch("tools/call", params, ROOT, False, "chat")["isError"])
        with patch.object(bridge, "chat_call", return_value="here") as call:
            params["arguments"] = {}
            self.assertTrue(bridge.dispatch("tools/call", params, ROOT, True, "chat")["isError"])
            self.assertTrue(bridge.dispatch("tools/call", params, ROOT, False)["isError"])
            call.assert_not_called()
            bridge.dispatch("tools/call", params, ROOT, False, "chat")
            call.assert_called_once_with("resume", {}, "chat")

    def test_new_review_profile_requires_plugin_registration(self):
        import guard
        env = {"RICHY_REVIEW_EDITS": "1"}
        with patch.object(guard.subprocess, "run") as proc:
            proc.return_value.stdout = "[]"
            with self.assertRaises(ValueError):
                guard.check_profile("opencode", ROOT, env, None)
            self.assertNotIn("RICHY_REVIEW_PROBE", env)
