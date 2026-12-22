"""Translate Richy launches to native CLI arguments. Never invoke a shell."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from uuid import uuid4

import connections

START = ("Start Richy. Read AGENTS.md and 01_resume/CONTEXT.md. Recover only this chat using "
         "./richy resume and list the project skills using ./richy skills. Briefly report readiness, "
         "then wait for my request. Leave the workspace as you found it during this startup check.")


def require_opencode():
    result = subprocess.run(["opencode", "--version"], capture_output=True, text=True, timeout=15)
    version = result.stdout.strip().removeprefix("opencode ").lstrip("v").split(".")
    if result.returncode or len(version) < 2 or version[0] != "2" or not version[1].isdigit() or int(version[1]) < 5:
        raise ValueError("Richy needs OpenCode 2.5.x or newer in the 2.x series.")


def command(settings, worker=False, *, machine=None):
    binary = connections.client(settings.get("provider", "codex"))
    if not shutil.which(binary):
        raise ValueError(f"Install {binary} with ./richy setup --dev or choose another provider.")
    model = ["--model", settings["model"]] if settings.get("model") else []
    if binary == "codex":
        if worker:
            return ["codex", *model, "--ask-for-approval", "never", "exec", "--sandbox", "workspace-write",
                    "--ephemeral", "-"]
        if (machine or {}).get("codex_auto_review") is True:
            return ["codex", *model, "--approve-for-me", START]
        return ["codex", *model, "--sandbox", "workspace-write", "--ask-for-approval", "on-request", START]
    if binary == "claude":
        if worker:
            return ["claude", *model, "--print", "--no-session-persistence", "--permission-mode", "acceptEdits",
                    "--tools", "Read,Glob,Grep,Edit,Write"]
        mode = "auto" if (machine or {}).get("claude_auto_review") is True else "default"
        return ["claude", *model, "--permission-mode", mode, "--plugin-dir", "./.agents", START]
    require_opencode()
    if worker:
        return ["opencode", "run", "--standalone", *model]
    # The full interactive TUI (not mini). It takes model and agent from
    # config (OPENCODE_CONFIG_CONTENT), never --model/--agent flags; see
    # opencode_config. --standalone keeps a private server that carries the
    # Richy plugin env and config; sessions still live in the shared database.
    return ["opencode", "--standalone", "--prompt", START]


def opencode_config(settings, machine):
    """Config overrides for the full OpenCode TUI: its config, not flags, selects model and agent."""
    config = {}
    if settings.get("model"):
        config["model"] = settings["model"]
    if (machine or {}).get("opencode_ask") is True:
        import provider_review
        provider_review.check_ask()
        config["default_agent"] = "richy-ask"
    return config


def environment(binary):
    # Never let the new agent bind checkpoints to its launching agent's chat.
    env = os.environ.copy()
    for key in ("CODEX_THREAD_ID", "RICHY_CHAT_ID", "CLAUDE_CODE_SESSION_ID", "OPENCODE_SESSION_ID"):
        env.pop(key, None)
    if binary != "codex":
        env["RICHY_CHAT_ID"] = str(uuid4())
    return env


def launch(picker=False):
    root = Path(__file__).resolve().parents[1]
    machine = connections.review_settings(root)
    settings = connections.read(root)
    action = "local"
    if sys.stdin.isatty() and sys.stdout.isatty():
        import hub_launch
        try:
            if picker or hub_launch.config().get("enabled"):
                action = hub_launch.browse(settings, machine)
        except (ImportError, OSError, ValueError) as error:
            if picker:
                raise ValueError(str(error)) from error
            print(f"Hub unavailable. Opening the local launcher. {error}", file=sys.stderr)
    if not action:
        return
    args = command(settings, machine=machine)
    env = environment(args[0])
    if args[0] == "opencode" and "run" not in args:
        config = opencode_config(settings, machine)
        if config:
            base = json.loads(env.get("OPENCODE_CONFIG_CONTENT") or "{}")
            base.update(config)
            env["OPENCODE_CONFIG_CONTENT"] = json.dumps(base)
    if args[0] == "claude":
        args[1:1] = ["--session-id", env["RICHY_CHAT_ID"]]
    import guard
    guard.attach(args, env, machine, root)
    if action == "resume":
        if args[0] != "codex" or args[-1] != START:
            raise ValueError("Cannot open this client's local session picker.")
        # Let the native client list only workspace chats. Never guess --last.
        args = ["codex", "resume", *args[1:-1]]
    os.execvpe(args[0], args, env)


if __name__ == "__main__":
    try:
        launch(picker=sys.argv[1:] == ["--picker"])
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Cannot start Richy: {error}")
