"""Use a fresh clone, private home and simulated external programs for setup."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "_tools"))
from _tools import setup as onboarding


class Setup(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.repo = self.home / "Richy workspace"
        self.repo.mkdir()
        self.tools = self.repo / "_tools"
        self.tools.mkdir()
        self.settings = self.repo / ".git/richy-settings.json"
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.env = {"HOME": str(self.home), "PATH": f"{self.bin}:/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1"}
        shutil.copy2(ROOT / "richy", self.repo)
        for path in (ROOT / "_tools").iterdir():
            if path.is_file():
                shutil.copy2(path, self.tools)
        shutil.copytree(ROOT / "presentation", self.repo / "presentation")
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", "git@github.com:demo/Richy.git")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.repo, env=self.env, check=True, capture_output=True)

    def cli(self, *args, ok=True):
        p = subprocess.run(["./richy", "setup", *args], cwd=self.repo, env=self.env,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=10, check=False)
        self.assertEqual(p.returncode == 0, ok, p.stderr + p.stdout)
        return p.stdout if ok else p.stderr + p.stdout

    def shim(self, name, body="exit 0"):
        file = self.bin / name
        file.write_text("#!/bin/sh\n" + body + "\n")
        file.chmod(0o700)

    def test_rex_presentation_installs_plugin_and_records_choice(self):
        out = self.cli("--non-interactive", "--presentation", "rex", "--rex-session", "Agent")
        self.assertIn("Rex presentation", out)
        config = self.home / ".local/share/richy/presentation.json"
        self.assertEqual(json.loads(config.read_text()),
                         {"presentation": "rex", "rex_session": "Agent"})
        self.assertEqual(config.stat().st_mode & 0o777, 0o600)
        init = self.home / ".config/rex/init.lua"
        plugin = self.home / ".config/rex/richy/plugin.lua"
        self.assertIn("richy_attention", init.read_text())
        self.assertEqual(plugin.read_bytes(),
                         (self.repo / "presentation/rex/richy/plugin.lua").read_bytes())
        init.write_text("-- custom config\n")
        out = self.cli("--non-interactive", "--presentation", "rex")
        self.assertIn("Previous Rex config saved", out)
        backups = list((self.home / ".config/rex").glob("init.lua.before-rex-*"))
        self.assertEqual([b.read_text() for b in backups], ["-- custom config\n"])
        self.cli("--non-interactive", "--presentation", "terminal")
        self.assertEqual(json.loads(config.read_text()),
                         {"presentation": "terminal", "rex_session": "Richy"})
        self.cli("--non-interactive", "--rex-session", "Agent", ok=False)

    def test_check_does_not_change_presentation(self):
        out = self.cli("--check", "--presentation", "rex", ok=False)
        self.assertIn("separate setup command", out)
        self.assertFalse((self.home / ".config/rex").exists())

    def test_default_and_check_stay_local(self):
        self.shim("gh", 'touch "$HOME/gh-called"')
        result = json.loads(self.cli("--check"))
        self.assertEqual(result["tracker"], "none")
        self.assertFalse(result["langfuse"])
        self.assertFalse(self.settings.exists())
        self.cli("--non-interactive")
        self.assertEqual(self.settings.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(self.cli("--verify"))["verified"], {})
        self.assertFalse((self.home / "gh-called").exists())
        self.assertEqual(self.cli("--first-run"), "")

    def test_first_run_prompts_once_and_reuses_github_choice(self):
        self.shim("gh")
        with patch.object(onboarding, "ROOT", self.repo), patch.object(onboarding, "offer_login"), \
                patch.object(sys, "stdin"), patch.object(sys, "stdout"), \
                patch.object(sys, "argv", ["setup", "--first-run"]), \
                patch.object(onboarding.os, "umask"), patch.object(onboarding, "doctor", return_value=0), \
                patch("builtins.input", side_effect=["", "n", "", "github", "y", "n", "0", "n", "n", "n", "n", "n", "n", "n"]) as ask:
            self.assertEqual(onboarding.main(), 0)
            self.assertIn("Langfuse", ask.call_args_list[7].args[0])
            saved = self.settings.read_bytes()
            self.assertEqual(json.loads(saved)["repository"], "demo/Richy")
            self.assertEqual(onboarding.main(), 0)
            self.assertEqual(ask.call_count, 14)
            self.assertIn("Model ID", ask.call_args_list[2].args[0])
            self.assertIn("automatic updates", ask.call_args_list[-1].args[0])
            self.assertIn("Android", ask.call_args_list[-3].args[0])
            self.assertIn("Google Drive", ask.call_args_list[-2].args[0])
            with patch.object(sys, "argv", ["setup"]):
                ask.side_effect = ["", "n", "", "", "", "", "", "", "", "", "n", "n", "n", "n"]
                self.assertEqual(onboarding.main(), 0)
                self.assertEqual(self.settings.read_bytes(), saved)

    def test_github_setup_is_repeatable_and_pins_origin(self):
        self.shim("gh", """case "$*" in
          *"GET repos/demo/Richy") echo '{"full_name":"demo/Richy","archived":false,"has_issues":true}' ;;
          *"GET user") echo '{"id":24}' ;;
          *) exit 1 ;;
        esac""")
        self.cli("--non-interactive", "--tracker", "github")
        first = self.settings.read_bytes()
        self.cli("--non-interactive", "--langfuse", "off")
        self.assertEqual(self.settings.read_bytes(), first)
        self.assertEqual(json.loads(self.cli("--verify"))["verified"], {"github": True})
        self.git("remote", "set-url", "origin", "https://github.com/different/project")
        self.assertIn("Origin changed", self.cli("--check", ok=False))
        self.assertIn("origin changed", self.cli("--non-interactive", ok=False))
        self.assertEqual(self.settings.read_bytes(), first)
        self.cli("--non-interactive", "--tracker", "none")
        self.assertNotIn("repository", json.loads(self.settings.read_text()))

    def test_distribution_is_for_installation_only(self):
        self.shim("gh", 'touch "$HOME/gh-called"')
        for remote in ("https://github.com/Dracomorfus/Richy-Omarchy.git",
                       "git@github.com:dracomorfus/richy-omarchy",
                       "ssh://git@github.com/Dracomorfus/Richy-Omarchy.git/"):
            self.git("remote", "set-url", "origin", remote)
            self.cli("--non-interactive", "--tracker", "none")
            before = self.settings.read_bytes()
            error = self.cli("--non-interactive", "--tracker", "github", ok=False)
            self.assertIn("your own", error)
            self.assertFalse((self.home / "gh-called").exists())
            self.assertEqual(self.settings.read_bytes(), before)
        self.git("remote", "set-url", "origin", "https://github.com/demo/Richy-Omarchy.git")
        self.cli("--non-interactive", "--tracker", "github")
        self.assertEqual(json.loads(self.settings.read_text())["repository"], "demo/Richy-Omarchy")

    def test_public_wizard_can_fall_back_to_local(self):
        self.git("remote", "set-url", "origin", "https://github.com/Dracomorfus/Richy-Omarchy.git")
        with patch.object(onboarding, "ROOT", self.repo), patch.object(onboarding, "offer_login") as login, \
                patch.object(sys, "stdin"), patch.object(sys, "stdout"), patch.object(sys, "argv", ["setup"]), \
                patch.object(onboarding.os, "umask"), patch.object(onboarding, "doctor", return_value=0), \
                patch("builtins.input", side_effect=["", "n", "", "github", "", "n", "n", "n", "n", "n", "n"]):
            self.assertEqual(onboarding.main(), 0)
            self.assertEqual(json.loads(self.settings.read_text()), {"tracker": "none", "langfuse": False})
            self.assertEqual([call.args[0] for call in login.call_args_list], ["codex"])

    def test_doctor_reports_missing_search_tool(self):
        with patch.object(onboarding.shutil, "which", side_effect=lambda cmd: None if cmd == "fd" else cmd), \
                patch("builtins.print") as output:
            self.assertEqual(onboarding.doctor({"tracker": "none", "langfuse": False}, False), 1)
            self.assertIn("fd", json.loads(output.call_args.args[0])["problems"][0])

    def test_rejects_untrusted_origin_without_printing_it(self):
        self.shim("gh")
        for remote in ("https://private-value@github.com/demo/Richy", "https://github.com.fake/demo/Richy",
                       "ssh://git@github.com/demo/..", "https://github.com/a/b/c"):
            self.git("remote", "set-url", "origin", remote)
            failure = self.cli("--non-interactive", "--tracker", "github", ok=False)
            self.assertNotIn("private-value", failure)
            self.assertFalse(self.settings.exists())

    def test_failed_sign_in_is_not_a_success(self):
        self.shim("gh", 'echo "private diagnostic" >&2; exit 1')
        self.cli("--non-interactive", "--tracker", "github")
        error = self.cli("--verify", ok=False)
        self.assertNotIn("private diagnostic", error)
        self.assertEqual(json.loads(error)["verified"], {"github": False})

    def test_explicit_board_capacity_and_auto_filing_persist_and_can_be_disabled(self):
        self.shim("gh", """case "$*" in
          *"GET repos/demo/Richy") echo '{"full_name":"demo/Richy","private":true,"archived":false,"has_issues":true}' ;;
          *"GET user") echo '{"id":24}' ;;
          *"POST graphql"*) echo '{"data":{"repository":{"nameWithOwner":"demo/Richy","isPrivate":true,
            "hasIssuesEnabled":true,"projectsV2":{"nodes":[{"url":"https://github.com/users/demo/projects/2",
            "number":2,"id":"P","closed":false,"public":false,"viewerCanUpdate":true,"field":{"id":"F",
            "options":[{"id":"1","name":"Todo"},{"id":"2","name":"In Progress"},{"id":"3","name":"Done"}]}}]}}}}' ;;
          *) exit 1 ;;
        esac""")
        self.cli("--non-interactive", "--tracker", "github", "--project", "2", "--slots", "4", "--auto-file", "on")
        self.cli("--non-interactive", "--langfuse", "off")
        data = json.loads(self.cli("--verify"))
        self.assertEqual(data["verified"], {"github": True, "project": True})
        self.assertEqual((data["project"], data["slots"], data["auto_file"]), (2, 4, True))
        self.cli("--non-interactive", "--project", "7", ok=False)
        self.assertEqual(json.loads(self.settings.read_text())["project"], 2)
        self.cli("--non-interactive", "--project", "0", "--slots", "0", "--auto-file", "off")
        self.assertEqual(json.loads(self.settings.read_text()),
                         {"tracker": "github", "repository": "demo/Richy", "langfuse": False})

    def test_invalid_or_missing_credentials_leave_preferences_intact(self):
        self.cli("--non-interactive")
        saved = self.settings.read_bytes()
        self.cli("--non-interactive", "--langfuse", "on", ok=False)
        env = self.home / ".local/share/richy/langfuse.env"
        env.parent.mkdir(parents=True)
        env.write_text("private-value")
        env.chmod(0o644)
        result = self.cli("--non-interactive", "--langfuse", "on", ok=False)
        self.assertNotIn("private-value", result)
        self.assertEqual(self.settings.read_bytes(), saved)
        self.assertEqual(env.read_text(), "private-value")

    def test_interactive_key_storage_is_private_and_exclusive(self):
        env = self.home / ".local/share/richy/langfuse.env"
        with patch.object(onboarding, "ENV", env), patch.object(sys, "stdin"), patch.object(sys, "stdout"), \
                patch("builtins.input", return_value="https://cloud.langfuse.com"), \
                patch.object(onboarding.getpass, "getpass", side_effect=["a", "b", "c", "d"]):
            onboarding.create_credentials()
            self.assertEqual(env.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                onboarding.create_credentials()
            self.assertIn("LANGFUSE_SECRET_KEY=b\n", env.read_text())

    def test_optional_installs_use_native_validator_and_protect_existing_files(self):
        for command in onboarding.install_desktop.REQUIRED:
            if command != "desktop-file-validate":
                self.shim(command, 'echo "$0 $*" >> "$HOME/commands"')
        self.shim("npm", 'echo "$0 $*" >> "$HOME/commands"')
        self.cli("--non-interactive", "--desktop", "--social")
        link = self.home / ".local/share/richy/checkout"
        self.assertEqual(link.resolve(), self.repo)
        self.assertTrue((link / "_tools/terminal").is_file())
        desktop = self.home / ".local/share/applications/richy-terminal.desktop"
        self.assertIn(str(link), desktop.read_text())
        log = (self.home / "commands").read_text()
        self.assertIn("npm ci --ignore-scripts", log)
        self.assertIn("systemctl --user enable --now richy-attention.path", log)
        self.cli("--non-interactive", "--desktop")
        desktop.write_text("unrelated launcher\n")
        self.assertIn("Keeping existing", self.cli("--non-interactive", "--desktop", ok=False))
        self.assertEqual(desktop.read_text(), "unrelated launcher\n")

    def isolated_desktop(self):
        for command in onboarding.install_desktop.REQUIRED:
            if command != "desktop-file-validate":
                self.shim(command, 'echo "$0 $*" >> "$HOME/commands"')
        config = self.home / ".config/hypr/hyprland.lua"
        config.parent.mkdir(parents=True)
        config.write_text("-- Personal configuration\n")
        self.shim("hyprctl", """case "$*" in
  "configerrors")
    if test -f "$HOME/fail" && grep -q 'BEGIN Richy' "$HOME/.config/hypr/hyprland.lua"; then echo broken; fi ;;
  "-j binds")
    if grep -q 'Toggle Richy drop-down' "$HOME/.config/hypr/hyprland.lua"; then
      echo '[{"description":"Toggle Richy drop-down","keycode":49,"modmask":64}]'
    else
      echo '[{"description":"Toggle Quake console","keycode":49,"modmask":64},{"description":"Set reminder","key":"R","modmask":68}]'
    fi ;;
  "reload") echo reload >> "$HOME/commands" ;;
  *) exit 1 ;;
esac""")
        self.env["PATH"] = str(self.home / ".local/bin") + ":" + self.env["PATH"]
        return config

    def test_command_forwards_outside_checkout_and_protects_other_launchers(self):
        link = self.home / ".local/bin/richy"
        self.cli("--non-interactive", "--global-command")
        self.assertEqual(link.resolve(), self.tools / "terminal")
        run = subprocess.run([link, "--help"], cwd=self.home, env=self.env,
                             capture_output=True, text=True, check=True)
        self.assertIn("test-use", run.stdout)
        self.cli("--non-interactive", "--global-command")
        self.cli("--non-interactive", "--no-global-command")
        self.assertFalse(link.is_symlink())
        link.write_text("personal command\n")
        for mode in ["--global-command", "--no-global-command"]:
            self.assertIn("Keeping existing", self.cli("--non-interactive", mode, ok=False))
        self.assertEqual(link.read_text(), "personal command\n")

    def test_preview_and_shortcut_conflicts_do_not_write(self):
        config = self.isolated_desktop()
        for args, marker in [
                (["--dropdown"], "Quake"),
                (["--shortcut", "CTRL+SUPER+R"], "Set reminder"),
                (["--shortcut", "super+y", "--terminal-shortcut", "SUPER+Y"], "different"),
                (["--shortcut", "shift+F4"], "Use SUPER"),
                (["--shortcut", 'SUPER+R");print(1)'], "Use SUPER"),
                (["--shortcut", "SUPER+Y", "--replace-quake"], "only")]:
            self.assertIn(marker, self.cli("--non-interactive", *args, ok=False))
        preview = json.loads(self.cli("--desktop-plan", "--dropdown", "--replace-quake",
                                      "--autostart", "--global-command", "--voice"))
        self.assertTrue(preview["voice_install"])
        self.assertTrue(preview["autostart"])
        self.assertEqual(preview["shortcut"], "SUPER+GRAVE")
        self.assertEqual(config.read_text(), "-- Personal configuration\n")
        for path in [self.settings, self.home / ".local", self.home / "commands"]:
            self.assertFalse(path.exists())

    def test_login_dropdown_repeat_and_restore_user_configuration(self):
        config = self.isolated_desktop()
        args = ["--non-interactive", "--dropdown", "--replace-quake", "--autostart"]
        self.cli(*args)
        once = config.read_text()
        self.assertIn('o.rebind("SUPER + code:49"', once)
        self.assertIn('workspace = "1 silent"', once)
        self.assertIn('mode = "maximized"', once)
        self.assertIn("start richy-terminal.service", once)
        self.assertIn('special:richy', once)
        self.cli(*args)
        self.assertEqual(once, config.read_text())
        self.assertEqual((self.home / "commands").read_text().splitlines().count("reload"), 1)
        self.cli("--non-interactive", "--no-autostart")
        self.assertNotIn("exec_on_start", config.read_text())
        self.assertEqual(json.loads(self.cli("--check"))["desktop_options"]["shortcut"], "SUPER+GRAVE")
        config.write_text(config.read_text() + "-- Added later\n")
        self.cli("--non-interactive", "--no-dropdown")
        self.assertEqual(config.read_text(), "-- Personal configuration\n-- Added later\n")

    def test_failed_reload_rolls_back_config_and_link(self):
        config = self.isolated_desktop()
        (self.home / "fail").touch()
        result = self.cli("--non-interactive", "--autostart", "--global-command", ok=False)
        self.assertIn("configuration errors", result)
        self.assertEqual(config.read_text(), "-- Personal configuration\n")
        self.assertFalse((self.home / ".local/bin/richy").is_symlink())
        self.assertFalse((self.home / ".local/share/richy/desktop-options.json").exists())

    def test_edited_block_preserved(self):
        config = self.isolated_desktop()
        self.cli("--non-interactive", "--autostart")
        changed = config.read_text().replace("1 silent", "7 silent")
        config.write_text(changed)
        self.assertIn("Keeping edited", self.cli("--non-interactive", "--no-autostart", ok=False))
        self.assertEqual(config.read_text(), changed)

    def test_guided_desktop_chooses_alternate_and_skips_optional_downloads(self):
        config = self.isolated_desktop()
        with patch.object(onboarding, "ROOT", self.repo), patch.object(onboarding, "offer_login"), \
                patch.object(sys, "stdin"), patch.object(sys, "stdout"), \
                patch.object(sys, "argv", ["setup"]), patch.object(onboarding.os, "umask"), \
                patch.object(onboarding, "doctor", return_value=0), patch.dict("os.environ", self.env, clear=True), \
                patch("builtins.input", side_effect=["", "n", "", "none", "n", "y", "y", "y", "y", "", "n",
                                                    "super+alt+y", "super+alt+r", "n", "n", "n", "n", "n"]), \
                patch.object(onboarding.desktop_options, "reload_config"), \
                patch.object(onboarding.desktop_options.voice_setup, "install") as voice:
            self.assertEqual(onboarding.main(), 0)
        voice.assert_not_called()
        self.assertIn('o.bind("SUPER + ALT + Y"', config.read_text())
        self.assertIn('o.bind("SUPER + ALT + R"', config.read_text())
        self.assertNotIn("o.rebind", config.read_text())
        self.assertTrue((self.home / ".local/bin/richy").is_symlink())

    def test_voice_rejects_corrupt_model_before_unpack(self):
        voice = onboarding.desktop_options.voice_setup
        archive = self.home / "bad.zip"
        archive.write_bytes(b"bad archive")
        with self.assertRaisesRegex(ValueError, "checksum"):
            voice.extract(archive, self.home)
        self.assertFalse((self.home / voice.MODEL).exists())

    def test_voice_setup_installs_only_missing_packages_then_reuses_model(self):
        voice = onboarding.desktop_options.voice_setup
        voice_dir = self.home / ".local/share/richy-voice"
        (voice_dir / voice.MODEL).mkdir(parents=True)
        (voice_dir / "venv").mkdir()
        available = set()
        def package(cmd, **kwargs):
            self.assertEqual(cmd, ["omarchy", "pkg", "add", "libpulse"])
            available.add("parec")
        with patch.dict("os.environ", self.env, clear=True), \
                patch.object(voice.shutil, "which", side_effect=lambda c: c in available), \
                patch.object(voice.subprocess, "run", side_effect=package) as install, \
                patch.object(voice, "check") as probe, patch("builtins.print"):
            voice.install()
            voice.install()
            install.assert_called_once()
            self.assertEqual(probe.call_count, 2)
        self.assertEqual(sorted(x.name for x in voice_dir.iterdir()), sorted(["venv", voice.MODEL]))

    def test_desktop_options_cannot_run_from_read_only_check(self):
        for args in (["--check", "--voice"], ["--verify", "--dropdown"],
                     ["--desktop-plan", "--tracker", "github"]):
            self.cli(*args, ok=False)
        self.assertFalse(self.settings.exists())

    def test_physical_codes_and_symbolic_conflicts(self):
        helper = onboarding.desktop_options
        self.assertEqual(helper.chord("shift+super+backtick"), "SUPER+SHIFT+GRAVE")
        self.assertTrue(helper.matches({"modmask": 65, "keycode": 49}, "SUPER+SHIFT+GRAVE"))
        self.assertTrue(helper.matches({"modmask": 64, "keycode": 27}, "SUPER+R"))
        self.assertFalse(helper.matches({"modmask": 64, "key": "R", "submap": "resize"}, "SUPER+R"))

    def test_model_survives_new_launchers_and_unrelated_setup(self):
        self.shim("codex", 'printf "%s\\n" "$@"')
        self.cli("--non-interactive", "--model", "demo-2.1")
        self.cli("--non-interactive", "--slots", "2")
        self.assertEqual(json.loads(self.cli("--check"))["model"], "demo-2.1")

        def launch():
            return subprocess.check_output([self.tools / "agent"], cwd=self.home, env=self.env,
                                           stdin=subprocess.DEVNULL, text=True).splitlines()

        for _ in range(2):
            self.assertEqual(launch()[:2], ["--model", "demo-2.1"])
        self.cli("--non-interactive", "--model", "default")
        self.assertNotIn("--model", launch())
        self.assertNotIn("model", json.loads(self.settings.read_text()))
        self.assertFalse((self.home / ".codex/config.toml").exists())

    def test_catalog_numbers_keep_reset_and_direct_model_entry(self):
        catalog = self.home / "models_cache.json"
        catalog.write_text(json.dumps({"models": [{"slug": "private", "visibility": "hide"},
                                                 {"slug": "example-1", "visibility": "list"}]}))
        with patch.dict("os.environ", CODEX_HOME=str(self.home)), patch("builtins.print"), \
                patch("builtins.input", side_effect=["2", "1", "", "default", "test-2"]):
            self.assertEqual(onboarding.choose_model(None), "example-1")
            self.assertEqual(onboarding.choose_model("example-1"), "example-1")
            self.assertIsNone(onboarding.choose_model("example-1"))
            catalog.unlink()
            self.assertEqual(onboarding.choose_model(None), "test-2")

    def test_invalid_model_and_read_only_options_keep_settings(self):
        self.cli("--non-interactive", "--model", "first")
        saved = self.settings.read_bytes()
        for args in (["--non-interactive", "--model=--bad"], ["--non-interactive", "--model", "with spaces"],
                     ["--check", "--model", "next"], ["--verify", "--auto-updates", "on"]):
            self.cli(*args, ok=False)
        self.assertEqual(self.settings.read_bytes(), saved)

    def test_update_schedule_is_separate_from_portable_settings(self):
        self.shim("systemctl")
        self.cli("--non-interactive", "--auto-updates", "on")
        self.assertTrue(json.loads(self.cli("--check"))["auto_updates"])
        self.assertNotIn("auto_updates", json.loads(self.settings.read_text()))
        self.cli("--non-interactive", "--auto-updates", "off")
        self.assertFalse(json.loads(self.cli("--check"))["auto_updates"])
