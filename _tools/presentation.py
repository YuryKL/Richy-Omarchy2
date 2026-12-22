"""Presentation choice for Richy signals: the desktop terminal and/or Rex."""
import json
import os
import shutil
import subprocess
from pathlib import Path


def settings_path():
    return Path.home() / ".local/share/richy/presentation.json"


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
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, indent=2) + "\n")
    temp.chmod(0o600)
    temp.replace(path)
    return path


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
