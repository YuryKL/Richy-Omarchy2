#!/usr/bin/python3
"""Capture-based checks for the Richy Rex presentation against a live rex server.

Creates its own scratch session, drives the real blocks through the rex CLI,
reads them with `rex capture` (text + HTML palette evidence), and destroys
the session. Exits 0 when rex or a server is absent (nothing to check).
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LABEL = "richy-rex-check-" + str(os.getpid())


def rex(*args):
    done = subprocess.run(["rex", *args], capture_output=True, text=True, timeout=30)
    if done.returncode:
        raise RuntimeError(f"rex {' '.join(args)}: {done.stderr.strip() or done.stdout.strip()}")
    return done.stdout


def api(method, args):
    return json.loads(rex("api", "call", method, json.dumps(args)) or "{}")


def capture(session, block, *extra):
    return rex("-s", session, "capture", "-b", block, *extra)


def block_in(session, flavor):
    blocks = json.loads(rex("-s", session, "block", "ls", "--json")).get("blocks", [])
    for block in blocks:
        if block.get("flavor") == flavor:
            return block["block_id"]
    return None


def windows(session):
    return json.loads(rex("-s", session, "window", "ls", "--json")).get("windows", [])


def wait_for(check, what, timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.15)
    raise AssertionError("timed out waiting for " + what)


def check_handoff():
    rex("-s", LABEL, "do", "richy_handoff_show")
    block = wait_for(lambda: block_in(LABEL, "richy.status.handoff"), "handoff block")
    rex("-s", LABEL, "block", "call", "-b", block, "resize", '{"columns":70,"rows":14}')
    wait_for(lambda: "Richy Handoff" in capture(LABEL, block, "--trim"), "handoff render")
    text = capture(LABEL, block, "--trim")
    assert "# Handoff" in text and "record 1/" in text, text
    assert "q close" in text and "n/p record" in text, text
    html = capture(LABEL, block, "--format=html")
    assert "var(--vt-palette-9)" in html and "var(--vt-palette-8)" in html, "styled runs missing"
    rex("-s", LABEL, "send-key", "-b", block, "n")
    wait_for(lambda: "record 2/" in capture(LABEL, block, "--trim"), "record navigation")
    rex("-s", LABEL, "send-key", "-b", block, "r")
    wait_for(lambda: "record 1/" in capture(LABEL, block, "--trim"), "return to latest")
    rex("-s", LABEL, "send-key", "-b", block, "q")
    wait_for(lambda: block_in(LABEL, "richy.status.handoff") is None and not windows(LABEL),
             "handoff self-close")


def open_note(kind, message):
    rex("-s", LABEL, "do", "richy_attention", "kind=" + kind, "message=" + message)
    block = wait_for(lambda: block_in(LABEL, "richy.attention.note"), "attention block")
    rex("-s", LABEL, "block", "call", "-b", block, "resize", '{"columns":60,"rows":10}')
    wait_for(lambda: message in capture(LABEL, block, "--trim"), "attention render")
    return block


def check_attention():
    block = open_note("done", "rex capture check")
    text = capture(LABEL, block, "--trim")
    assert "DONE" in text and "rex capture check" in text, text
    assert "var(--vt-palette-10)" in capture(LABEL, block, "--format=html"), "green check style missing"
    rex("-s", LABEL, "send-key", "-b", block, "x")
    wait_for(lambda: not windows(LABEL), "attention any-key close")


def check_cli_push():
    env = dict(os.environ, RICHY_PRESENTATION="rex", RICHY_REX_SESSION=LABEL)
    done = subprocess.run([str(ROOT / "richy"), "attention", "question", "--message", "from cli"],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
    if done.returncode:
        raise RuntimeError("richy attention failed: " + (done.stderr or done.stdout))
    try:
        block = wait_for(lambda: block_in(LABEL, "richy.attention.note"), "pushed attention block")
        rex("-s", LABEL, "block", "call", "-b", block, "resize", '{"columns":60,"rows":10}')
        wait_for(lambda: "from cli" in capture(LABEL, block, "--trim"), "pushed note render")
        text = capture(LABEL, block, "--trim")
        assert "QUESTION" in text and "from cli" in text, text
        rex("-s", LABEL, "send-key", "-b", block, "x")
        wait_for(lambda: not windows(LABEL), "pushed note close")
    finally:
        runtime = ROOT / ".richy-runtime" / "attention"
        try:
            if runtime.read_text() == "question":
                runtime.unlink()
        except OSError:
            pass


def main():
    if not any((Path(p) / "rex").exists() for p in os.environ.get("PATH", "").split(os.pathsep)):
        print("rex not on PATH: Rex presentation checks skipped")
        return 0
    if subprocess.run(["rex", "ls"], capture_output=True).returncode:
        print("No live rex server: Rex presentation checks skipped")
        return 0
    created = None
    try:
        created = api("session.create", {"label": LABEL})["session_id"]
        check_handoff()
        check_attention()
        check_cli_push()
        print("OK: Rex presentation checks passed")
        return 0
    except Exception as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    finally:
        if created:
            try:
                api("session.destroy", {"session_id": created})
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(main())
