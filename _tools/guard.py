"""Attach the coordinator's stdio bridge to a single launch, never to global settings."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def check_profile(client, root, env, agent):
    """The client must confirm the restrictions after resolving local overrides."""
    import provider_review
    try:
        with tempfile.TemporaryDirectory() as scratch:
            marker = Path(scratch) / "review.ready"
            probe = dict(env)
            if env.get("RICHY_REVIEW_EDITS") == "1":
                probe["RICHY_REVIEW_PROBE"] = str(marker)
            data = subprocess.run([client, "debug", "agents", "--standalone"], env=probe, cwd=root,
                                  stdin=subprocess.DEVNULL, text=True, capture_output=True, timeout=30, check=True)
            if "RICHY_REVIEW_PROBE" in probe and marker.read_text() != "ready":
                raise ValueError
            if agent:
                rules = provider_review.rules(json.loads(data.stdout))[agent]
                if not all(rules[k] == ["deny *"] for k in ("external_directory", "shell")):
                    raise ValueError
    except (KeyError, OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ValueError("Cannot confirm OpenCode review or guarded rules. Launch stopped.") from exc


def attach(args, env, settings, root, worker=False):
    client = Path(args[0]).stem.lower()
    if client not in ("opencode", "claude", "codex"):
        raise ValueError("Unrecognized client for guarded tools.")
    for key in ("RICHY_REVIEW_EDITS", "RICHY_REVIEW_PROBE", "RICHY_PROJECT_ROOT", "RICHY_PYTHON"):
        env.pop(key, None)
    if client == "opencode" and not worker:
        env.update(RICHY_PROJECT_ROOT=str(root.resolve()), RICHY_PYTHON=sys.executable)
        if settings.get("opencode_review") is True:
            env["RICHY_REVIEW_EDITS"] = "1"
            if settings.get("guarded_tools") is not True:
                check_profile(args[0], root, env, None)
    if settings.get("guarded_tools") is not True:
        return
    command = [sys.executable, "-I", str(HERE / "bridge.py"), "serve", "--root", str(root.resolve())]
    if worker:
        command.append("--worker")
    if client == "codex":
        # Keep the native sandbox and reviewer intact. Add only the local stdio tools.
        flags = ["-c", "mcp_servers.richy.command=" + json.dumps(command[0]),
                 "-c", "mcp_servers.richy.args=" + json.dumps(command[1:])]
        args[1:1] = flags
    elif client == "claude":
        if not worker:
            command.extend(["--chat", env["RICHY_CHAT_ID"]])
        config = {"mcpServers": {"richy": {"command": command[0], "args": command[1:]}}}
        flags = ["--strict-mcp-config", "--mcp-config", json.dumps(config),
                 "--allowedTools", "mcp__richy__sandbox_run"]
        if not worker:
            flags.extend(["--tools", "Read,Glob,Grep,Edit,Write,Skill"])
            args[-1] += " Use the Richy MCP skills, resume and checkpoint tools for those commands."
        args[1:1] = flags
    else:
        config = json.loads(env.get("OPENCODE_CONFIG_CONTENT") or "{}")
        if not isinstance(config, dict):
            raise ValueError("Invalid OpenCode config override.")
        if not all(isinstance(config.get(k, []), list) for k in ("policy", "permissions")):
            raise ValueError("Invalid OpenCode rule lists.")
        if not isinstance(config.get("mcp", {}), dict) or not isinstance(config.get("mcp", {}).get("servers", {}), dict):
            raise ValueError("Invalid OpenCode MCP settings.")
        servers = config.setdefault("mcp", {}).setdefault("servers", {})
        if "richy" in servers:
            raise ValueError("Existing Richy MCP entry. Resolve it before using guarded tools.")
        servers["richy"] = {"type": "local", "command": command, "codemode": False}
        for action in ("shell", "external_directory", "task", "subagent"):
            config.setdefault("permissions", []).append({"action": action, "resource": "*", "effect": "deny"})
            config.setdefault("policy", []).append({"action": "tool.use", "resource": action + ":*", "effect": "deny"})
        if "mini" not in args and "run" not in args:
            # The full TUI reads its agent from config, not flags.
            if config.get("default_agent") not in (None, "build", "richy-ask"):
                raise ValueError("Unsupported agent in guarded mode.")
            if config.get("default_agent") == "richy-ask":
                # The ask-first profile also asks for host shell access. Retain its edit prompt only.
                config["permissions"].append({"action": "edit", "resource": "*", "effect": "ask"})
            config["default_agent"] = "build"
        else:
            if "--agent" in args:
                # The ask-first profile also asks for host shell access. Retain its edit prompt only.
                i = args.index("--agent")
                if args[i+1] != "richy-ask":
                    raise ValueError("Unsupported agent in guarded mode.")
                del args[i:i+2]
                config["permissions"].append({"action": "edit", "resource": "*", "effect": "ask"})
            args[2:2] = ["--agent", "build"]
        if not worker:
            args[-1] += (" Use the injected checkpoint and the client skill list. Save with richy_checkpoint."
                         " Use richy_sandbox_run for allowed tests. Host shell access is disabled.")
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps(config)
        check_profile(args[0], root, env, "build")
