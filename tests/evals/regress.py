"""Run Richy regressions, retain sanitized outcomes and verify Langfuse delivery."""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import unittest
from uuid import UUID, uuid4
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tests.evals import navigation
sys.path.insert(0, str(ROOT / "_tools"))
import connections
import improve
import project_board

RUNS = ROOT / ".richy-runtime/regression"
# Top-level CLI commands are discovered from the actual help, and skills from
# the same workspace the user sees. Extra desktop entry points have no CLI verb.
DESKTOP = {"agent", "terminal", "dictate"}
HELPERS = {"hub_launch", "bridge", "guard", "updater", "vm", "backup", "attention", "dictate", "launcher_check", "task_state", "terminal_width",
           "workers", "worker_claims", "worker_linear", "worker_run", "worker_github", "presentation",
           "integrations", "development", "harness", "provider_review", "setup", "connections", "install_desktop", "desktop_options", "voice_setup", "improve", "project_board"}
MODULES = {"test_hub_checks": "hub", "test_command_center": "hub", "test_hub": "hub", "test_hub_launch": "hub", "test_hub_stress": "hub", "test_bridge": "bridge", "test_update": "update", "test_vm": "vm", "test_backup": "backup",
           "test_use_workflow": "test-use", "test_phone": "phone", "test_windows": "windows", "test_by_use": "test-use", "test_terminal_width": "terminal-width",
           "test_launcher_check": "check-launcher", "test_task_state": "state",
           "test_worker_claims": "workers", "test_worker_run": "workers",
           "test_worker_linear": "workers", "test_workers": "workers",
           "test_regress": "regress", "test_show": "show",
           "test_setup": "setup", "test_integrations": "integrations", "test_worker_github": "workers",
           "test_improve": "improve", "test_project_board": "workers"}


def target(case):
    module, cls, method = case.id().rsplit(".", 2)
    name = method.removeprefix("test_").replace("_", "-")
    if module == "test_guides":
        return "skill/" + name
    if module == "test_social":
        return "tool/" + {"Reddit": "reddit", "Instagram": "instagram", "Browser": "marketplace"}[cls]
    if module == "test_surfaces":
        if cls == "Navigation":
            return "skill/richy-navigation"
        if cls == "Marketplace":
            return "tool/marketplace"
        name = {"attention-pushes-to-rex-when-selected": "attention",
                "presentation-choice-round-trip": "attention"}.get(name, name)
        return "tool/" + name
    if module == "test_task_state":
        if name.startswith("resume-"):
            return "tool/resume"
        if name.startswith("older-handoffs"):
            return "tool/checkpoint"
    return "tool/" + MODULES[module]


def inventory():
    help_text = subprocess.check_output([ROOT / "richy", "--help"], text=True)
    commands = re.search(r"\{([a-z,-]+)\}", help_text)[1].split(",")
    skills = subprocess.check_output([ROOT / "richy", "skills"], text=True).splitlines()
    files = {p.parent.name for p in (ROOT / ".agents/skills").glob("*/SKILL.md")}
    if set(skills) != files or not files:
        raise ValueError("Skill inventory does not match disk")
    helpers = {p.stem for p in (ROOT / "_tools").glob("*.py") if p.name != "__init__.py"}
    if helpers != HELPERS:
        raise ValueError(f"Review helper coverage for {sorted(helpers ^ HELPERS)}")
    return {"tool/" + c for c in set(commands) | DESKTOP} | {"skill/" + s for s in skills}


def flatten(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from flatten(test)
        else:
            yield test


def plan():
    tests = defaultdict(list)
    loader = unittest.TestLoader()
    suite = loader.discover(str(ROOT / "tests"))
    if loader.errors:
        raise ValueError("Test discovery failed. Run python3 -m unittest discover -s tests")
    for case in flatten(suite):
        tests[target(case)].append(case)
    return tests


def coverage(required, tests):
    return sorted(required.symmetric_difference({k for k, v in tests.items() if v}))


def generation_usage(generation):
    """Allow only measured generation metadata, never prompts or completions."""
    model, tokens = generation["model"], generation["usage_details"]
    if not re.fullmatch(r"[A-Za-z0-9._:/-]{1,96}", model):
        raise ValueError("Invalid model identifier")
    if (not {"input", "output"} <= tokens.keys()
            or not tokens.keys() <= {"input", "output", "cache_read_input_tokens", "total"}
            or any(type(n) is not int or n < 0 for n in tokens.values())):
        raise ValueError("Expected observed input and output token counts")
    values = {"model": model, "usage_details": dict(tokens)}
    if "cost_usd" in generation:
        cost = generation["cost_usd"]
        if type(cost) not in (float, int) or not math.isfinite(cost) or cost < 0:
            raise ValueError("Invalid measured cost")
        values["cost_details"] = {"total": cost}
    return values


def digest(files):
    h = hashlib.sha256()
    for path in sorted(files):
        h.update(str(path.relative_to(ROOT)).encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return h.hexdigest()[:16]


def revision(name, code):
    if name.startswith("skill/"):
        directory = ROOT / ".agents/skills" / name.split("/")[1]
        return digest(p for p in directory.rglob("*")
                      if p.is_file() and "__pycache__" not in p.parts and "node_modules" not in p.parts)
    return code


def check(case):
    start = time.monotonic()
    run = unittest.TestResult()
    case.run(run)
    passed = (run.wasSuccessful() and run.testsRun == 1 and not run.skipped and not run.expectedFailures)
    status = "pass" if passed else "skipped" if run.skipped else "error" if run.errors else "fail"
    row = dict(name=case.id(), mode="replay", status=status, ms=round(1000 * (time.monotonic() - start)))
    if hasattr(case, "generations"):
        try:
            row["generations"] = [generation_usage(g) for g in case.generations]
        except (AttributeError, TypeError, KeyError, ValueError):
            row["status"] = "invalid_usage"
    return row


def live_marketplace():
    proc = subprocess.run([ROOT / "richy", "marketplace", "guitar"], capture_output=True, timeout=150)
    result = json.loads(proc.stdout)
    rows = result.get("listings", [])
    calls = result.get("attempts", [])
    names = [x["name"] for x in calls]
    expected = ["call_operation"] if "learn_site" not in names else ["learn_site", "call_operation"]
    choice = [x for x in names if x != "get_job"] == expected
    args = result.get("region") == "Chicago area" and any(x.get("arguments") is True for x in calls)
    match = sum(bool(re.search(r"guitar|fender|gibson|epiphone|ibanez|stratocaster|telecaster|les paul",
                               x["title"], re.I)) for x in rows)
    valid = bool(rows) and match * 2 >= len(rows) and len({x["item"] for x in rows}) == len(rows)
    status = result["status"]
    if status == "pass" and (proc.returncode or not all([choice, args, valid])):
        status = "mismatch"
    return dict(status=status, calls=calls, tool_choice=choice, arguments=args,
                listing_count=len(rows), related=match)


def live_focus():
    cmd = [sys.executable, ROOT / "tests/by_use/focus.py"]
    if not (os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") and os.environ.get("DISPLAY")):
        cmd = ["systemd-run", "--user", "--quiet", "--wait", "--pipe", "--collect", *cmd]
    proc = subprocess.run(cmd, capture_output=True, timeout=35)
    status = json.loads(proc.stdout)["status"]
    return {"status": "unverified" if proc.returncode and status == "pass" else status}


def live_social(argv):
    proc = subprocess.run([ROOT / "richy", *argv], capture_output=True, timeout=165)
    result = json.loads(proc.stdout)
    status = result["status"]
    desktop = result.get("desktop", {})
    via_browser = "--browse" in argv or (argv[0] == "reddit" and result.get("route") == "browser")
    calls = result.get("attempts", [])
    target = "browser_read" if via_browser else "call_operation"
    choice = any(c.get("name") == target and c.get("status") == "pass" for c in calls)
    if argv[0] == "reddit":
        expected = ("https://www.reddit.com/search/?q=" + quote(argv[2], safe="") if argv[1] == "search"
                    else f"https://www.reddit.com/r/{argv[2]}/hot/?t=day")
    elif argv[0] == "instagram":
        expected = f"https://www.instagram.com/{argv[2]}/"
    else:
        expected = "https://www.facebook.com/marketplace/chicago/search/?query=" + quote(argv[1], safe="")
    arguments = result.get("source") == expected
    if argv[1] == "profile":
        rows = [result["profile"]] if result.get("profile") else []
        arguments = arguments and bool(rows) and rows[0]["username"] == argv[2]
    else:
        rows = result.get("listings", result.get("posts", []))
    if via_browser:
        arguments = arguments and desktop.get("workspace") == 3 and desktop.get("focus_unchanged") is True
    else:
        arguments = arguments and any(c.get("arguments") is True for c in calls)
    if status == "pass" and (proc.returncode or not rows or not choice or not arguments):
        status = "mismatch"
    return dict(status=status, calls=calls, listing_count=len(rows), tool_choice=choice,
                arguments=arguments, **{k: desktop[k] for k in ("workspace", "focus_unchanged") if k in desktop})


SOCIAL = {
    "tool/reddit": [("reddit.search", ["reddit", "search", "linux kernel"]),
                    ("reddit.feed", ["reddit", "feed", "python", "--browse"])],
    "tool/instagram": [("instagram.profile", ["instagram", "profile", "nasa"]),
                       ("instagram.posts", ["instagram", "posts", "nasa", "--browse"])],
    "tool/marketplace": [("marketplace.browser", ["marketplace", "guitar", "--browse"])],
}


def live_phone(target):
    """Run the public CLI and send only a verdict to the trace."""
    proc = subprocess.run([ROOT / "richy", "test-use", "run", target], capture_output=True,
                          text=True, timeout=480, check=False)
    report = json.loads(proc.stdout)
    result = report["results"][target]
    status = result["status"]
    if (report["target"] != target or report["status"] != status
            or {"pass": 0, "fail": 1, "blocked": 2}.get(status) != proc.returncode):
        return {"status": "unverified"}
    if status == "pass":
        shot = result["screenshot"]
        path = Path(shot["path"]).resolve()
        if (path.parent != (ROOT / ".richy-runtime/phone").resolve()
                or not path.is_file() or not result.get("passed")):
            return {"status": "unverified"}
        if path.stat().st_size < 58:
            return {"status": "unverified"}
        with path.open("rb") as f:
            header = f.read(24)
            f.seek(-12, os.SEEK_END)
            trailer = f.read(12)
        if (len(header) != 24 or header[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
                or trailer != b"\x00\x00\x00\x00IEND\xaeB\x60\x82"
                or min(shot["width"], shot["height"]) <= 0
                or int.from_bytes(header[16:20], "big") != shot["width"]
                or int.from_bytes(header[20:24], "big") != shot["height"]):
            return {"status": "unverified"}
        if target == "web" and not (result.get("matched") and result.get("tapped") and result.get("touch")):
            return {"status": "unverified"}
        if target == "android" and result.get("app") != "com.android.settings":
            return {"status": "unverified"}
    return {"status": status}


def live(name, function):
    start = time.monotonic()
    try:
        result = function()
    except subprocess.TimeoutExpired:
        result = {"status": "timeout"}
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
        result = {"status": "unverified"}
    return dict(name=name, mode="live", ms=round(1000 * (time.monotonic() - start)), **result)


def outcomes(report):
    return {case["name"]: case["status"] for group in report["targets"].values() for case in group["cases"]}


def compare(previous, report):
    old, new = outcomes(previous), outcomes(report)
    return {"missing": sorted(old.keys() - new.keys()),
            "regressed": sorted(k for k in old.keys() & new.keys() if old[k] == "pass" and new[k] != "pass"),
            "recovered": sorted(k for k in old.keys() & new.keys() if old[k] != "pass" and new[k] == "pass")}


def publish(report):
    python = ROOT / ".richy-runtime/trace-env/bin/python"
    if not python.exists():
        return {"verified": False, "error": "Install the trace environment as documented in tests/evals/CONTEXT.md"}
    try:
        proc = subprocess.run([python, "-I", Path(__file__).with_name("publish.py")],
                              input=json.dumps(report), capture_output=True, text=True, timeout=120,
                              env={"PATH": "/usr/bin:/bin", "HOME": str(Path.home())})
        return json.loads(proc.stdout)
    except (ValueError, OSError, subprocess.TimeoutExpired):
        return {"verified": False, "error": "Trace process failed or timed out"}


def issue_summary(report):
    result = "Passed" if report["passed"] else "Failed"
    lines = ["## Richy regression\n<!-- richy-regression -->",
             f"**{result}** · {len(outcomes(report))} cases · {len(report['failures'])} failures",
             f"Run `{report['run']}` · revision `{report['revision']}`"]
    trace = report["trace"]
    if trace.get("verified") is True:
        if not re.fullmatch(r"https://[a-zA-Z0-9.:-]+/[a-zA-Z0-9_./-]+", trace["url"]):
            raise ValueError("Invalid trace link.")
        lines.append(f"[Verified Langfuse trace]({trace['url']})")
    elif trace.get("mode") != "local":
        lines.append("Langfuse delivery unverified.")
    if report.get("issue_change"):
        delta = report["issue_change"]
        lines.append(f"Since the previous linked run · {delta['compared']} comparable cases · "
                     f"{delta['recovered']} recovered · {delta['regressed']} regressed · "
                     f"{delta['missing']} missing · {delta['added']} added")
    return "\n\n".join(lines)


def main():
    parser = argparse.ArgumentParser(prog="richy regress", description=__doc__)
    parser.add_argument("--offline", action="store_true", help="replay only, without Langfuse or live checks")
    parser.add_argument("--marketplace", action="store_true", help="add a live signed-out Chicago search")
    parser.add_argument("--social", action="store_true", help="test all three public integrations and workspace 3 browsing")
    parser.add_argument("--phone", action="store_true", help="exercise an idle Android emulator and the mobile touch demo")
    parser.add_argument("--show", action="store_true", help="test native presentation on hidden workspaces 8 and 3")
    parser.add_argument("--show-case", type=UUID, help="include an existing paired Astra benchmark receipt")
    parser.add_argument("--prepare-windows", action="store_true", help="stage a new guest case and exit")
    parser.add_argument("--windows-case", type=UUID, help="verify a staged guest result by case ID")
    parser.add_argument("--windows-focus", action="store_true",
                        help="open and cancel Run on the already focused Windows viewer")
    parser.add_argument("--compare", type=UUID, help="require all cases from this local run and show changes")
    posting = parser.add_mutually_exclusive_group()
    posting.add_argument("--issue", type=connections.issue_id,
                         help="post a summary and any verified trace link to this issue")
    posting.add_argument("--file-regressions", action="store_true",
                         help="automatically file repeated, confirmed failures on the private GitHub origin")
    args = parser.parse_args()
    config = connections.DEFAULTS if args.offline else connections.read(ROOT)
    tracing = config["langfuse"]
    if args.file_regressions and (args.offline or args.prepare_windows or config["tracker"] != "github"):
        parser.error("Automatic filing requires a GitHub tracker and a non-offline test run.")
    file_regressions = args.file_regressions or (config.get("auto_file") and not args.issue)
    if args.issue:
        if args.offline or args.prepare_windows:
            parser.error("Issue publishing cannot be combined with offline replay or staging.")
        if config["tracker"] == "none":
            parser.error("Connect an issue tracker with ./richy setup first.")
        connections.validate_issue(ROOT, args.issue, config)
    if args.offline and (args.marketplace or args.social or args.phone or args.show or args.show_case or args.prepare_windows or args.windows_case or args.windows_focus):
        parser.error("Live checks require a separate online run")
    if args.prepare_windows:
        if args.windows_case or args.compare or args.marketplace or args.social or args.phone or args.show or args.show_case or args.windows_focus:
            parser.error("Stage the guest case separately")
        return navigation.prepare()
    os.umask(0o077)
    previous = None
    if args.compare:
        previous = json.loads((RUNS / str(args.compare) / "report.json").read_text())
    groups = plan()
    gaps = coverage(inventory(), groups)
    if gaps:
        parser.error(f"Missing or stale coverage for {', '.join(gaps)}")
    code = digest([ROOT / ".claude/settings.json", ROOT / ".opencode/agents/richy-ask.md",
                   ROOT / ".opencode/plugins/richy.js",
                   ROOT / "CLAUDE.md", ROOT / "richy", *(ROOT / "hub").glob("*.py"), *(ROOT / "_tools").glob("*.py"), *(ROOT / "_tools/marketplace").glob("*.*"),
                   *(ROOT / "_tools/show").glob("*.*"),
                   *(p for p in (ROOT / "_tools/phone").glob("*") if p.is_file()),
                   ROOT / "tests/windows_signin_replay.py",
                   *(p for p in (ROOT / "_tools/windows").rglob("*") if p.is_file() and "__pycache__" not in p.parts),
                   ROOT / "_tools/terminal", ROOT / "_tools/agent", ROOT / "_tools/tmux.conf",
                   *(ROOT / "_tools").glob("richy-*.service"), *(ROOT / "_tools").glob("richy-*.lua"),
                   ROOT / "_tools/richy-attention.path",
                   *(ROOT / "tests").glob("test*.py"), *(ROOT / "tests/evals").glob("*.py"),
                   ROOT / "tests/evals/show_controls.mjs",
                   *(ROOT / "tests/by_use").glob("*.*")])
    report = dict(run=str(uuid4()), started=datetime.now(timezone.utc).isoformat(), revision=code, targets={})
    folder = RUNS / report["run"]
    folder.mkdir(parents=True)
    verdict = folder / "check.md"
    verdict.write_text("fail: incomplete run\n")
    focus = live("navigation.open.cancel", live_focus) if args.windows_focus else None
    for name, tests in sorted(groups.items()):
        print(f"Testing {name}", file=sys.stderr, flush=True)
        group = dict(revision=revision(name, code), cases=[check(case) for case in tests])
        if name == "skill/richy-phone" and args.phone:
            for target in ("android", "web"):
                group["cases"].append(live("phone." + target, lambda target=target: live_phone(target)))
        if name == "skill/show-me" and args.show_case:
            from tests.evals import show_model
            group["cases"].extend(show_model.collect(args.show_case, generation_usage))
        if name=="tool/show" and args.show:
            from tests.evals import show
            for example in show.CASES:
                group["cases"].append(live("show."+example, lambda: show.check(example)))
        if name == "tool/marketplace" and (args.marketplace or args.social):
            group["cases"].append(live("marketplace.chicago.guitar", live_marketplace))
        if args.social:
            for label, argv in SOCIAL.get(name, []):
                group["cases"].append(live(label, lambda: live_social(argv)))
        if name == "skill/richy-navigation" and args.windows_case:
            group["cases"].append(live("navigation.explorer.notepad",
                                      lambda: {"status": navigation.collect(args.windows_case)}))
            group["cases"][-1].update(source="guest_receipt", model_usage="unavailable")
        if name == "skill/richy-navigation" and focus:
            group["cases"].append(focus)
        report["targets"][name] = group
    checks = outcomes(report)
    failures = {k: v for k, v in checks.items() if v != "pass"}
    if previous:
        report["baseline"] = previous["run"]
        report["comparison"] = compare(previous, report)
        failures.update({k: "missing" for k in report["comparison"]["missing"]})
    report["passed"] = not failures
    report["failures"] = failures
    path = folder / "report.json"
    path.write_text(json.dumps(report, indent=2) + "\n")
    trace = publish(report) if tracing else {"mode": "offline" if args.offline else "local"}
    report["trace"] = trace
    if args.issue:
        report["issue"] = {"id": args.issue, "scope": improve.scope(config)}
        try:
            history = [row for row in improve.history(RUNS) if row["run"] != report["run"]]
            row = dict(report, _values=improve.snapshot(report))
            report["issue_change"] = improve.metrics(RUNS, history + [row], args.issue, config)["since_previous"]
            comment = connections.publish(ROOT, config, args.issue, issue_summary(report), regression=True)
            report["issue"]["comment"] = comment
            if config.get("project"):
                report["issue"]["board"] = project_board.sync(ROOT, config, args.issue)
        except (ValueError, OSError, RuntimeError, KeyError, TypeError, subprocess.SubprocessError):
            report["issue"]["error"] = "Issue update failed. Check ./richy setup --verify."
    path.write_text(json.dumps(report, indent=2) + "\n")
    ok = not failures and (not tracing or trace.get("verified") is True) and "error" not in report.get("issue", {})
    verdict.write_text("pass\n" if ok else "fail: see report.json for failed cases or delivery errors\n")
    filing = None
    if file_regressions and failures:
        try:
            filing = improve.analyze(ROOT, apply=True, run=report["run"], config=config)
        except (ValueError, OSError, RuntimeError, KeyError, TypeError) as error:
            filing = {"error": str(error), "retry": "./richy improve --file"}
        report["filing"] = filing
        path.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"run": report["run"], "targets": len(groups), "cases": len(checks),
                      "failures": failures, "comparison": report.get("comparison"),
                      "report": str(path), "trace": trace, "issue": report.get("issue"),
                      "filing": filing}, indent=2))
    return 0 if ok else 1 if failures else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Regression setup failed: {error}")
