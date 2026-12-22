"""Run the user's entry points on controlled inputs without touching chat history."""
from contextlib import redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import types
from uuid import uuid4
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from _tools import attention, presentation
from _tools.marketplace.search import grade, FIELDS
from tests.evals import navigation
from tests.by_use import focus


class Surfaces(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        shutil.copy2(ROOT / "richy", self.home)
        (self.home / "_tools").mkdir()
        shutil.copy2(ROOT / "_tools/presentation.py", self.home / "_tools/presentation.py")
        self.env = dict(os.environ, HOME=str(self.home), CODEX_THREAD_ID="", RICHY_CHAT_ID="",
                        OPENCODE_SESSION_ID="", CLAUDE_CODE_SESSION_ID="")
        for key in ("RICHY_PRESENTATION", "RICHY_REX_SESSION"):
            self.env.pop(key, None)

    def cli(self, *args):
        return subprocess.check_output([self.home / "richy", *args], cwd=self.home,
                                       env=self.env, text=True).strip()

    def test_status(self):
        self.assertIn("Fresh workspace", self.cli("status"))
        record = self.cli("checkpoint", "--goal", "demo", "--done", "one",
                          "--next", "two", "--evidence", "synthetic")
        self.assertEqual(self.cli("status"), Path(record).read_text().strip())

    def test_note(self):
        path = Path(self.cli("note", "--fact", "blue", "--evidence", "sample"))
        self.assertEqual(path.parent, self.home / "memory/entries")
        self.assertIn("## Fact\nblue\n\n## Source\nsample", path.read_text())
        self.assertFalse(path.stat().st_mode & 0o077)
        self.assertIn("Fresh workspace", self.cli("status"))

    def test_attention(self):
        with patch.object(attention, "RUNTIME", self.home / ".richy-runtime"):
            for reason in ("question", "done"):
                self.cli("attention", reason)
                self.assertEqual(attention.take_request(), reason.encode())
                self.assertIsNone(attention.take_request())

    def test_attention_pushes_to_rex_when_selected(self):
        log = self.home / "rex-args"
        rex = self.home / "rex"
        rex.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$HOME/rex-args"\n')
        rex.chmod(0o700)
        old = self.env["PATH"]
        self.addCleanup(self.env.__setitem__, "PATH", old)
        self.env["PATH"] = str(self.home) + ":" + old
        self.cli("attention", "done")
        self.assertFalse(log.exists())
        with patch.dict(os.environ, {"HOME": str(self.home)}):
            path = presentation.write("rex", "Agent")
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.cli("attention", "done", "--message", "all done")
        expected = ["-s", "Agent", "do", "richy_attention", "kind=done", "message=all done"]
        self.assertEqual(log.read_text().splitlines(), expected)
        self.env["RICHY_PRESENTATION"] = "terminal"
        self.cli("attention", "question")
        self.assertEqual(log.read_text().splitlines(), expected)

    def test_presentation_choice_round_trip(self):
        with patch.dict(os.environ, {"HOME": str(self.home)}, clear=True):
            self.assertEqual(presentation.read(), {"presentation": "terminal", "rex_session": "Richy"})
            self.assertEqual(presentation.write("rex", "Work"),
                             self.home / ".local/share/richy/presentation.json")
            self.assertEqual(presentation.read(), {"presentation": "rex", "rex_session": "Work"})
            self.assertEqual(presentation.push("done", rex=str(self.home / "missing")), False)

    def test_skills(self):
        for name in ("zeta", "alpha", "unregistered"):
            path = self.home / ".agents/skills" / name
            path.mkdir(parents=True)
            if name != "unregistered":
                (path / "SKILL.md").touch()
        self.assertEqual(self.cli("skills").splitlines(), ["alpha", "zeta"])

    def test_terminal(self):
        for cmd in ("--help", "skills"):
            expected = subprocess.check_output([ROOT / "richy", cmd])
            self.assertEqual(subprocess.check_output([ROOT / "_tools/terminal", cmd]), expected)

    def test_agent(self):
        # Run the actual launcher with a synthetic Codex, no new chat.
        tools = self.home / "_tools"
        for name in ("agent", "harness.py", "connections.py", "guard.py"):
            shutil.copy2(ROOT / "_tools" / name, tools)
        subprocess.run(["git", "init", "-q"], cwd=self.home, check=True)
        binary = self.home / "codex"
        binary.write_text('#!/bin/bash\npwd\nprintf "%s\\n" "$@"\n')
        binary.chmod(0o700)
        invocation = subprocess.check_output([tools / "agent"], cwd=self.home, text=True, stdin=subprocess.DEVNULL,
                                             env=dict(self.env, PATH=f"{self.home}:/usr/bin:/bin"))
        self.assertEqual(invocation.splitlines()[0], str(self.home))
        self.assertIn("workspace-write", invocation)
        self.assertIn("on-request", invocation)
        self.assertNotIn("approvals_reviewer", invocation)
        self.assertIn("./richy resume", invocation)
        self.assertIn("./richy skills", invocation)

    def test_dictate(self):
        spec = importlib.util.spec_from_file_location("dictate", ROOT / "_tools/dictate.py")
        mod = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, vosk=types.SimpleNamespace(KaldiRecognizer=None, Model=None, SetLogLevel=None)):
            spec.loader.exec_module(mod)
        with patch.object(mod, "listen", return_value="test draft"), patch.object(
                mod.subprocess, "check_output", side_effect=["%7", "bash", "%7", "codex"]
        ), patch.object(mod.subprocess, "run") as runner, redirect_stdout(io.StringIO()):
            with self.assertRaises(RuntimeError):
                mod.main()
            runner.assert_not_called()
            mod.main()
            self.assertEqual(runner.call_args_list[0].kwargs["input"], b"test draft")
            commands = [c.args[0][3] for c in runner.call_args_list]
            self.assertEqual(commands, ["load-buffer", "paste-buffer", "delete-buffer"])


class Marketplace(unittest.TestCase):
    def answer(self, *rows):
        return grade({"ok": True, "data": {"columns": FIELDS, "rows": list(rows)}})

    def test_false_success(self):
        self.assertEqual(self.answer(["1", "Desk", "$9", "Oakland", "CA"]), ("wrong_region", []))
        self.assertEqual(grade({"ok": True, "wall": "login"})[0], "blocked")
        self.assertEqual(grade({"ok": False, "class": "drift"})[0], "drift")
        self.assertEqual(grade(None)[0], "missing_evidence")
        self.assertEqual(self.answer()[0], "unverified_empty")

    def test_normalize_and_validate(self):
        row = ["42", "Guitar", "$0", "Chicago", "IL"]
        status, cards = self.answer(row)
        self.assertEqual(status, "pass")
        self.assertEqual(cards[0]["price"], "Free")
        self.assertTrue(cards[0]["url"].endswith("/item/42/"))
        self.assertEqual(self.answer(row, row)[0], "duplicate")
        self.assertEqual(self.answer(row[:-1])[0], "incomplete")
        self.assertEqual(self.answer(["x/../", *row[1:]])[0], "incomplete")


class Navigation(unittest.TestCase):
    def test_guest_request_is_scoped_to_its_own_window(self):
        with patch.object(navigation.subprocess, "call", return_value=0) as command:
            self.assertEqual(navigation.prepare(), 0)
        argv = command.call_args.args[0]
        steps = argv[argv.index("--steps") + 1]
        self.assertIn("exact directory", steps)
        self.assertIn("If denied, report blocked and stop", steps)
        self.assertIn("Richy.cmd controls -WindowId", steps)
        self.assertIn("Alt+D", steps)
        self.assertIn(navigation.SKILL.read_text(), steps)
        self.assertNotIn(argv[argv.index("--expect") + 1], steps)

    def test_focus_and_absent_guest_evidence(self):
        with patch.object(focus, "output", return_value=b"Type the name of a program, folder"):
            self.assertTrue(focus.is_run(b""))
        with patch.object(focus, "output", return_value=b"Notepad"):
            self.assertFalse(focus.is_run(b""))
        with patch.object(focus, "output", return_value=b'{"class":"browser"}'):
            with self.assertRaises(ValueError):
                focus.viewer()
        with self.assertRaises(FileNotFoundError):
            navigation.collect(uuid4())

    def test_route_and_evidence(self):
        guide = navigation.SKILL.read_text()
        self.assertIn("Win+E, Alt+D, type absolute path, Enter", guide)
        self.assertIn("Read the focused label before acting", guide)
        self.assertLess(guide.index("Richy.cmd windows"), guide.index("Richy.cmd controls"))
        receipt = dict(task=navigation.task(), expected="Richy-000000000000")
        good = dict(task=navigation.task(), case_id="a", observation=receipt["expected"],
                    actions=["Explorer path", "Richy.cmd controls passed", "Notepad visible line"], status="pass")
        self.assertEqual(navigation.classify("a", receipt, good), "pass")
        for update, expected in [
            (dict(status="blocked"), "blocked"), (dict(status="pending"), "pending"),
            (dict(task="unrelated"), "unverified"), (dict(case_id="b"), "unverified"),
            (dict(actions=["read file"]), "unverified"),
            (dict(actions=["Explorer", "Richy.cmd controls failed", "Notepad"]), "unverified"), (dict(observation="old"), "fail")
        ]:
            self.assertEqual(navigation.classify("a", receipt, good | update), expected)
