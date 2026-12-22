"""Presentation choice for Richy signals: the desktop terminal and/or Rex."""
import json
import os
import shutil
import subprocess
import time
from pathlib import Path


def settings_path():
    return Path.home() / ".local/share/richy/presentation.json"


def config_dir():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "rex"


def read():
    """Presentation options from the environment, over the saved local choice."""
    values = {"presentation": "terminal", "rex_session": "Richy"}
    try:
        data = json.loads(settings_path().read_text())
    except (OSError, ValueError):
        data = None
    if isinstance(data, dict):
        if data.get("presentation") in ("terminal", "rex"):
            values["presentation"] = data["presentation"]
        if isinstance(data.get("rex_session"), str) and data["rex_session"]:
            values["rex_session"] = data["rex_session"]
    if os.environ.get("RICHY_PRESENTATION") in ("terminal", "rex"):
        values["presentation"] = os.environ["RICHY_PRESENTATION"]
    if os.environ.get("RICHY_REX_SESSION"):
        values["rex_session"] = os.environ["RICHY_REX_SESSION"]
    return values


def write(presentation, rex_session="Richy"):
    """Save the local presentation choice for this account."""
    if presentation not in ("terminal", "rex"):
        raise ValueError("Choose presentation terminal or rex.")
    if not isinstance(rex_session, str) or not rex_session.strip():
        raise ValueError("Choose a Rex session label.")
    path = settings_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    data = {"presentation": presentation, "rex_session": rex_session.strip()}
    _put(path, (json.dumps(data, indent=2) + "\n").encode())
    return path


def _put(path, content):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_bytes(content)
    temp.chmod(0o600)
    temp.replace(path)


def install(root, rex_session="Richy"):
    """Copy this checkout's Rex plugin into the user's Rex config and select it."""
    source = Path(root) / "presentation" / "rex"
    if not (source / "init.lua").is_file() or not (source / "richy" / "plugin.lua").is_file():
        raise ValueError("This checkout has no presentation/rex plugin files.")
    target = config_dir()
    init = target / "init.lua"
    wanted = (source / "init.lua").read_bytes()
    backup = None
    if init.exists() and init.read_bytes() != wanted:
        backup = target / ("init.lua.before-rex-" + time.strftime("%Y%m%d-%H%M%S"))
        shutil.copy2(init, backup)
    if not init.exists() or init.read_bytes() != wanted:
        _put(init, wanted)
    plugin = source / "richy" / "plugin.lua"
    if not (target / "richy" / "plugin.lua").is_file() or \
            (target / "richy" / "plugin.lua").read_bytes() != plugin.read_bytes():
        _put(target / "richy" / "plugin.lua", plugin.read_bytes())
    write("rex", rex_session)
    return {"config": target, "backup": backup}


def stop_terminal_watcher():
    """Disable the installed desktop attention watcher units when switching to Rex."""
    unit_dir = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd/user"
    units = [name for name in ("richy-attention.path", "richy-attention.service")
             if (unit_dir / name).exists()]
    if not units or not shutil.which("systemctl"):
        return False
    try:
        result = subprocess.run(["systemctl", "--user", "disable", "--now", *units],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                timeout=15, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def push(reason, message=None, *, rex=None, timeout=15):
    """Ask the Rex presentation to show an attention signal. True when it was sent."""
    choice = read()
    if choice["presentation"] != "rex":
        return False
    rex = rex or shutil.which("rex")
    if not rex:
        return False
    args = [rex, "-s", choice["rex_session"], "do", "richy_attention", "kind=" + reason]
    if message:
        args.append("message=" + message)
    try:
        result = subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0
