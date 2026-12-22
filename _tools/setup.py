"""Set up a Richy clone. Connections and optional installs require opt-in."""
import argparse
import getpass
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import warnings
from pathlib import Path
from urllib.parse import urlsplit

sys.dont_write_bytecode = True
import connections
import development
import integrations
import desktop_options
import install_desktop
import presentation
import worker_github
import updater

ROOT = Path(__file__).resolve().parents[1]
ENV = Path.home() / ".local/share/richy/langfuse.env"
TRACE = ROOT / ".richy-runtime/trace-env/bin/python"
SOCIAL = ROOT / "_tools/marketplace"
SDK = "langfuse==5.3.0"


def yes(prompt, default=False):
    while True:
        answer = input(prompt + (" [Y/n] " if default else " [y/N] ")).strip().lower()
        if answer in ("", "y", "yes", "n", "no"):
            return answer.startswith("y") if answer else default
        print("Enter yes or no.")


def credentials_ready():
    return (ENV.is_file() and not ENV.is_symlink() and ENV.stat().st_uid == os.getuid()
            and not stat.S_IMODE(ENV.stat().st_mode) & 0o077)


def create_credentials():
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError("Enter Langfuse keys only from an interactive terminal.")
    base = input("Langfuse project base URL (HTTPS, without /project/...) ").strip().rstrip("/")
    url = urlsplit(base)
    if (url.scheme != "https" or not url.hostname or url.username is not None or url.query
            or url.fragment or url.path or not re.fullmatch(r"https://[A-Za-z0-9.-]+(:[0-9]+)?", base)):
        raise ValueError("Enter an HTTPS origin such as https://cloud.langfuse.com.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        public = getpass.getpass("Langfuse public key (hidden) ")
        secret = getpass.getpass("Langfuse secret key (hidden) ")
    if not all(re.fullmatch(r"[A-Za-z0-9._-]+", value) for value in (public, secret)):
        raise ValueError("Missing or invalid key. No credentials saved.")
    ENV.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with ENV.open("x") as out:
        os.fchmod(out.fileno(), 0o600)
        out.write(f"LANGFUSE_BASE_URL={base}\nLANGFUSE_PUBLIC_KEY={public}\nLANGFUSE_SECRET_KEY={secret}\n")


def ensure_langfuse(interactive):
    if not ENV.exists() and interactive:
        print("Use a Langfuse project's API keys. They stay in ~/.local/share/richy/langfuse.env.")
        create_credentials()
    if not credentials_ready():
        raise ValueError("Provide ~/.local/share/richy/langfuse.env as a private regular file (mode 600).")
    ensure_sdk()


def ensure_sdk():
    if not TRACE.exists():
        subprocess.run(["uv", "venv", "--python", sys.executable, TRACE.parents[1]], check=True)
    elif subprocess.run([TRACE, "-I", "-c",
                         "from importlib.metadata import version;print(version('langfuse'))"],
                        check=False, capture_output=True, text=True).stdout.strip() == SDK.split("==")[1]:
        return
    subprocess.run(["uv", "pip", "install", "--python", TRACE, SDK], check=True)


def verified_langfuse():
    if not credentials_ready() or not TRACE.exists():
        return False
    result = subprocess.run([TRACE, "-I", ROOT / "tests/evals/publish.py", "--check"], text=True,
                            check=False, capture_output=True, timeout=35,
                            env={"PATH": "/usr/bin:/bin", "HOME": str(Path.home())})
    return result.returncode == 0 and json.loads(result.stdout).get("verified") is True


def verify_tracker(settings):
    if settings["tracker"] == "github":
        if connections.github_origin(ROOT) != settings["repository"]:
            raise ValueError("GitHub origin changed. Review the destination in ./richy setup.")
        repository = worker_github.check(settings["repository"])
        if settings.get("auto_file") and repository.get("private") is not True:
            raise ValueError("Filing requires a private GitHub repository.")
        worker_github.identifier(worker_github.api("user"))
    elif settings["tracker"] == "linear":
        from worker_linear import LinearSession
        with LinearSession() as session:
            if not session.call("get_user", query="me").get("id"):
                raise RuntimeError("Linear did not return a connected account.")


def doctor(settings, online):
    provider = settings.get("provider", "codex")
    client = connections.client(provider)
    problems = []
    missing = [name for name in ("git", "desktop-file-validate", "fd") if not shutil.which(name)]
    if missing:
        problems.append("Install for local tests: " + ", ".join(missing))
    result = {"provider": provider, "model": settings.get("model", "default"),
              "development": development.plan(sys.modules[__name__], client),
              "configured": connections.settings_file(ROOT).is_file(),
              "tracker": settings["tracker"], "langfuse": settings["langfuse"],
              "desktop_missing": [c for c in install_desktop.required(client) if not shutil.which(c)],
              "desktop_options": desktop_options.status(ROOT),
              "social_installed": (SOCIAL / "node_modules/api-anything/package.json").is_file(),
              "problems": problems}
    result.update({k: settings[k] for k in ("slots", "project") if k in settings})
    result["auto_updates"] = updater.enabled(ROOT)
    result["auto_file"] = settings.get("auto_file", False)
    if settings["tracker"] == "github":
        result["repository"] = settings["repository"]
        if not shutil.which("gh"):
            problems.append("Install GitHub CLI and run gh auth login --hostname github.com --web.")
        if connections.github_origin(ROOT) != settings["repository"]:
            problems.append("Origin changed. Review the destination in ./richy setup.")
    if settings["tracker"] == "linear" and not shutil.which("codex"):
        problems.append("Install Codex and connect Linear in Apps.")
    if settings["langfuse"] and not (credentials_ready() and TRACE.is_file()):
        problems.append("Check Langfuse credentials and run ./richy setup to install the SDK.")
    if online:
        verified = {}
        if settings["tracker"] != "none":
            tracker = settings["tracker"]
            try:
                verify_tracker(settings)
                verified[tracker] = True
            except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError):
                verified[tracker] = False
                problems.append(f"Could not verify {tracker}. Check the account and repository or app access.")
        if settings.get("project"):
            import project_board
            try:
                result["project_url"] = project_board.inspect(ROOT, settings)["url"]
                verified["project"] = True
            except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError):
                verified["project"] = False
                problems.append("Check the private project link, Status field and gh project permission.")
        if settings["langfuse"]:
            try:
                verified["langfuse"] = verified_langfuse()
            except (OSError, ValueError, subprocess.SubprocessError):
                verified["langfuse"] = False
            if not verified["langfuse"]:
                problems.append("Could not verify the Langfuse project. Check its endpoint and keys.")
        result["verified"] = verified
    print(json.dumps(result, indent=2))
    return 1 if problems else 0


def choose_model(current):
    # The local Codex catalog is a convenience. Fresh sign-ins may not have one yet.
    home = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex")
    choices = []
    try:
        rows = json.loads((home / "models_cache.json").read_text())["models"]
        for row in rows:
            if row.get("visibility") == "list":
                choices.append(connections.model_id(row["slug"]))
    except (OSError, KeyError, ValueError, AttributeError, TypeError):
        choices = []
    print("\nModel for new Richy chats and workers in this clone. Use default to follow Codex.")
    for i, name in enumerate(choices, 1):
        print(f"  {i}. {name}")
    while True:
        value = input(f"Model ID or number [{current or 'default'}] ").strip()
        if not value:
            return current
        if value == "default":
            return None
        if value.isascii() and value.isdigit():
            if len(value) < 6 and 1 <= int(value) <= len(choices):
                return choices[int(value) - 1]
            print("Choose a listed number or type a model ID.")
            continue
        try:
            return connections.model_id(value)
        except ValueError as exc:
            print(exc)


def choose_tracker(current):
    print("\nWorker status can update one comment per issue. Git claims always use origin.")
    print("  github   GitHub Issues on your own repository (see README.md to set up origin)")
    print("  linear   Existing Linear connection in Codex Apps")
    print("  none     Local setup, recommended for a first run from the public clone")
    while True:
        choice = input(f"Choose github, linear or none [{current}] ").strip().lower() or current
        if choice in connections.TRACKERS:
            return choice


def offer_login(binary, check, login):
    if not shutil.which(binary):
        print(f"Install {binary} before using this connection.")
        return
    if (subprocess.run([binary, *check], check=False, capture_output=True, timeout=25).returncode
            and yes(f"Start {binary} sign-in now?")):
        subprocess.run([binary, *login], check=True)


def main():
    parser = argparse.ArgumentParser(prog="richy setup", description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true", help="inspect local configuration without connecting")
    modes.add_argument("--verify", action="store_true", help="also test enabled connections without publishing")
    modes.add_argument("--first-run", action="store_true", help=argparse.SUPPRESS)
    modes.add_argument("--non-interactive", action="store_true", help="apply only the specified settings")
    modes.add_argument("--print-model", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--model", type=connections.model_id, help="model ID for new chats and workers, or default")
    parser.add_argument("--auto-updates", choices=("on", "off"), help="stage tested updates daily for new chats")
    parser.add_argument("--tracker", choices=connections.TRACKERS)
    parser.add_argument("--project", type=int, help="linked private GitHub Project number, 0 to disable")
    parser.add_argument("--slots", type=int, help="planned concurrent claims, 0 for unknown")
    parser.add_argument("--auto-file", choices=("on", "off"), help="file confirmed replay failures on GitHub")
    parser.add_argument("--langfuse", choices=("on", "off"), help="on installs the pinned SDK using uv")
    parser.add_argument("--social", action="store_true", help="install the locked MCP dependencies using npm")
    parser.add_argument("--desktop", action="store_true", help="install the Omarchy launcher and attention watcher")
    desktop_options.arguments(parser)
    parser.add_argument("--presentation", choices=("terminal", "rex"),
                        help="where attention signals appear: the Omarchy desktop terminal or Rex")
    parser.add_argument("--rex-session", help="Rex session that shows Richy attention (default Richy)")
    parser.add_argument("--provider", choices=connections.PROVIDERS, help="client for new chats and workers")
    parser.add_argument("--dev", action="store_true", help="only check/install development dependencies")
    parser.add_argument("--codex-auto-review", action=argparse.BooleanOptionalAction,
                        help="Request automatic Codex review in new interactive chats only.")
    parser.add_argument("--guarded-tools", action=argparse.BooleanOptionalAction,
                   help="Attach the offline test bridge and restrict native shell access for alternate clients.")
    parser.add_argument("--opencode-review", action=argparse.BooleanOptionalAction,
                   help="Review eligible OpenCode edits with the session model. May use model credit.")
    parser.add_argument("--opencode-ask", action=argparse.BooleanOptionalAction,
                   help="Use the ask-first agent for new OpenCode and Grok chats.")
    parser.add_argument("--claude-auto-review", action=argparse.BooleanOptionalAction,
                   help="Request Claude Auto in new interactive chats only.")
    parser.add_argument("--permissions", action="store_true", help="Show review choices and OpenCode rules.")
    parser.add_argument("--probe-claude-mode", action="store_true",
                   help="With --permissions, send one tool-free Claude test prompt. May use credit.")
    hub = parser.add_mutually_exclusive_group()
    hub.add_argument("--hub", action="store_true", help="Start interactive chats in the Hub picker.")
    hub.add_argument("--no-hub", action="store_true", help="Restore direct chat startup.")
    hub.add_argument("--hub-status", action="store_true", help="Show the Hub startup preference.")
    args = parser.parse_args()
    if args.hub or args.no_hub or args.hub_status:
        if any(v != parser.get_default(k) for k,v in vars(args).items()
               if k not in ("hub", "no_hub", "hub_status", "non_interactive")):
            parser.error("Run Hub launcher setup separately.")
        import hub_launch
        hub_launch.configure(disable=args.no_hub, status=args.hub_status)
        return 0
    if args.probe_claude_mode and not args.permissions:
        parser.error("--probe-claude-mode requires --permissions.")
    if args.rex_session and args.presentation != "rex":
        parser.error("--rex-session requires --presentation rex.")
    if args.permissions:
        if any(v != parser.get_default(k) for k, v in vars(args).items()
               if k not in ("permissions", "probe_claude_mode")):
            parser.error("Run --permissions separately from setup changes.")
        import provider_review
        raise SystemExit(provider_review.report(connections.review_settings(ROOT), connections.read(ROOT), args.probe_claude_mode))
    app = sys.modules[__name__]
    if args.dev:
        if any(value != parser.get_default(key) for key, value in vars(args).items()
               if key not in ("provider", "dev", "check", "non_interactive")):
            parser.error("Combine --dev only with --provider and --check or --non-interactive.")
        provider = args.provider or (connections.read(ROOT).get("provider", "codex")
                                     if shutil.which("git") else "codex")
        client = connections.client(provider)
        if args.check:
            report = development.plan(app, client)
            print(json.dumps(report, indent=2))
            return int(not report["ready"])
        if not args.non_interactive and not (sys.stdin.isatty() and sys.stdout.isatty()):
            parser.error("Use a terminal to review installation or pass --non-interactive --dev.")
        return int(not development.install(app, client, review=not args.non_interactive))
    if args.first_run and connections.settings_file(ROOT).exists():
        return 0
    settings = connections.read(ROOT)
    current = settings.get("provider", "codex")
    args.client = connections.client(args.provider or current)
    if args.print_model:
        print(settings.get("model", ""))
        return 0
    choices = {k: v for k, v in vars(args).items() if k in connections.REVIEW_KEYS and v is not None}
    if args.check or args.verify or args.desktop_plan:
        if (choices or args.provider or args.model or args.auto_updates or args.tracker or args.langfuse or args.social or args.auto_file
                or (not args.desktop_plan and desktop_options.requested(args))
                or args.presentation is not None or args.rex_session is not None
                or args.project is not None or args.slots is not None):
            parser.error("Use a separate setup command to make changes.")
        if args.desktop_plan:
            if args.check or args.verify or args.first_run:
                parser.error("Use --desktop-plan separately.")
            desktop_options.configure(ROOT, args)
            return 0
        return doctor(settings, args.verify)
    os.umask(0o077)
    interactive = not args.non_interactive
    if interactive:
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            parser.error("Use a terminal for guided setup, or pass --non-interactive.")
        print("Richy setup • local tests and task memory work without a tracker or tracing.")
    provider = args.provider or (integrations.choose_provider(current) if interactive else current)
    args.client = connections.client(provider)
    if interactive:
        development.install(app, args.client)
        integrations.offer_provider(app, provider)
    selected = args.model
    if interactive and selected is None:
        selected = integrations.choose_model(app, provider, settings.get("model") if provider == current else None)
        selected = selected or "default"
    connections.set_provider(settings, provider, selected)
    tracker = args.tracker or (choose_tracker(settings["tracker"]) if interactive else settings["tracker"])
    data = {"tracker": tracker, "langfuse": settings["langfuse"]}
    data.update({key: settings[key] for key in ("model", "provider") if key in settings})
    slots = args.slots if args.slots is not None else settings.get("slots")
    if slots:
        data["slots"] = slots
    if (args.project or 0) < 0 or (slots or 0) < 0:
        parser.error("Use a positive number or 0 to disable.")
    if tracker == "github":
        try:
            origin = connections.github_origin(ROOT)
        except ValueError as error:
            if not interactive:
                raise
            print(error)
            if not yes("Continue setup without an issue tracker?", True):
                raise
            data["tracker"] = "none"
    if data["tracker"] == "github":
        if interactive:
            if not yes(f"Allow worker status comments on GitHub Issues in {origin}?",
                       settings.get("repository") == origin):
                data["tracker"] = "none"
            else:
                offer_login("gh", ["auth", "status", "--hostname", "github.com"],
                            ["auth", "login", "--hostname", "github.com", "--web"])
        if data["tracker"] == "github":
            if not interactive and not args.tracker and origin != settings.get("repository"):
                raise ValueError("GitHub origin changed. Select the tracker again to confirm.")
            data["repository"] = origin
            filing = settings.get("auto_file", False) if origin == settings.get("repository") else False
            if args.auto_file:
                filing = args.auto_file == "on"
            elif interactive:
                filing = yes(f"Automatically open issues in {origin} for confirmed regression failures?", filing)
            if filing:
                if (args.auto_file or interactive) and worker_github.check(origin).get("private") is not True:
                    raise ValueError("Automatic issue filing requires a private repository.")
                data["auto_file"] = True
            previous = settings.get("project", 0) if origin == settings.get("repository") else 0
            project = args.project
            if project is None and interactive:
                print("Optional board sync moves issues with worker claims. Done may close an issue via GitHub.")
                project = int(input(f"Linked private GitHub Project number, 0 to skip [{previous}] ") or previous)
            if project is None:
                project = previous
            if project:
                import project_board
                data["project"] = project
                connections.validate(data)
                if args.project is not None or interactive:
                    try:
                        project_board.inspect(ROOT, data)
                    except (KeyError, TypeError, ValueError, RuntimeError) as error:
                        raise ValueError("Check board linkage, Status and gh auth refresh -s project.") from error
    elif tracker == "linear" and interactive:
        print("Connect Linear in Codex Apps with access to your team. Use ./richy setup --verify to check it.")
    if (args.project or args.auto_file == "on") and data["tracker"] != "github":
        parser.error("Select GitHub before enabling project sync or issue filing.")
    if args.langfuse or interactive:
        enabled = (args.langfuse == "on" if args.langfuse else
                   yes("\nInstall the Langfuse SDK with uv and send sanitized test names, scores and timings?",
                       settings["langfuse"]))
        if enabled:
            ensure_langfuse(interactive)
        data["langfuse"] = enabled
    custom = desktop_options.requested(args)
    guided = (interactive and not custom and not args.presentation
              and yes("Install Richy Terminal and enable desktop attention signals?"))
    if guided:
        args.desktop = True
    if custom or guided:
        desktop_options.configure(ROOT, args, yes if guided else None)
    if args.presentation == "rex":
        session = args.rex_session or "Richy"
        installed = presentation.install(ROOT, session)
        stopped = presentation.stop_terminal_watcher()
        print(f"Rex presentation: plugin in {installed['config']}, attention signals go to session {session}.")
        if installed["backup"]:
            print(f"Previous Rex config saved as {installed['backup']}.")
        if stopped:
            print("Stopped the desktop attention watcher.")
        print("Run rex config reload (or restart the Rex client) to load the plugin and chords.")
    elif args.presentation == "terminal":
        presentation.write("terminal")
    connections.save(ROOT, data)
    if choices:
        connections.save_review(ROOT, choices)
    if args.social or (interactive and not development.locked(ROOT, "marketplace")
                       and yes("Install API Anything and MCP dependencies with npm?")):
        subprocess.run(["npm", "ci", "--ignore-scripts", "--prefix", SOCIAL], check=True)
    probe = interactive and (data["langfuse"] or data["tracker"] != "none") and yes(
        "Verify the enabled connections now without posting comments or traces?", True)
    if interactive:
        if yes("Review hardware sizing and guided Windows or Android setup?"):
            subprocess.run([ROOT / "richy", "vm", "plan"], check=True)
            for guest in ("windows", "android"):
                if yes(f"Walk through {guest.title()} setup?"):
                    if subprocess.run([ROOT / "richy", "vm", guest]).returncode:
                        print(f"Setup incomplete. Retry with ./richy vm {guest}.")
        if yes("Set up encrypted backups on local disk, a private GitHub repo or Google Drive?"):
            subprocess.run([ROOT / "richy", "backup", "setup"], check=True)
    schedule = args.auto_updates
    if interactive and schedule is None:
        if updater.enabled(ROOT):
            if yes("Disable automatic updates for this checkout?"):
                schedule = "off"
        else:
            try:
                source = updater.origin(ROOT)
            except ValueError:
                print("Set a supported origin to enable automatic updates.")
            else:
                print(f"Automatic updates test code daily from {source} (main) and install on a new chat.")
                if yes("Trust this origin and enable automatic updates?"):
                    schedule = "on"
    if schedule is not None:
        updater.configure(ROOT, schedule == "on")
    print("Use ./richy vm plan for sizing or ./richy backup setup for encrypted backups.")
    print("Preferences saved for this clone. Run ./richy integrations for account options.")
    if provider == "codex":
        print("Review the recovery hook in Codex /hooks.")
    print("For an optional Windows test desktop run ./richy windows check and see _tools/windows/CONTEXT.md.")
    print("Run ./richy regress --offline for local checks or ./richy setup --verify to test connections.")
    return doctor(data, probe)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (EOFError, KeyboardInterrupt):
        sys.exit("Setup stopped. Run ./richy setup to continue.")
    except (OSError, ValueError, RuntimeError, getpass.GetPassWarning, subprocess.SubprocessError) as error:
        sys.exit(f"Setup failed: {error}")
