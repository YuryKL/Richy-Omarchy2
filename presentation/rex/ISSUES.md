# Issues — engine/presentation decoupling

Working log for the `rex-decoupling` branch. Statuses:
**open** = needs a fix in this fork, **proven** = fix already demonstrated,
**decision** = needs Yury to choose, **quirk** = Rex behavior documented, not
fixed here. Sources: repo audit + live proofs, 2026-12-22 (details in
`memory/entries/` and `/home/yury/Work/richy-rex-decoupling.md`).

## A. Richy couples the agent experience to the terminal (the core complaint)

| # | Issue | Evidence | Status |
|---|---|---|---|
| A1 | `harness.py` substituted the client: `opencode mini --standalone` — mini is OpenCode's "minimal interactive interface" (fewer `/` commands, `ctrl+p` menu behavior) | `opencode mini --help`; old `harness.py` | **fixed** (2026-12-22): launches the **full TUI** `opencode --standalone --prompt START`. Full CLI has no `--model`/`--agent` ("Unrecognized flag"), so `harness.opencode_config` passes `model` and `default_agent: richy-ask` through `OPENCODE_CONFIG_CONTENT`. `--standalone` stays because v2.5.1 honors that config env and the Richy plugin's env **only** on a private server (shared service ignores both — probes below); sessions still share `opencode.db` |
| A2 | Launch wrapped by `guard.attach` (stdio bridge, `RICHY_REVIEW_EDITS`, `check_profile`) + ask-first agent + injected `START` prompt | `guard.py`; probes | **fixed for full TUI**: guard sets `default_agent: "build"` in config (and keeps the edit-ask permission when `richy-ask` was requested) instead of inserting `--agent`; START prompt suffix unchanged; mini/run paths untouched. `tests/test_bridge.py` + `test_integrations.py` updated, 21 tests pass |
| A3 | Everything runs inside `tmux -L richy-agent`: `tmux-256color`, `set-clipboard off`, status bar owns **F8** (dictation) and **F9** (hub) | `_tools/terminal`, `_tools/tmux.conf` | **open** → bypassed entirely by the rex profile; terminal profile keeps it |

## B. Presentation machinery welded to the engine

| # | Issue | Evidence | Status |
|---|---|---|---|
| B1 | `./richy attention` = runtime file + 2 systemd units + 127-line daemon (hyprctl focus, screensaver kill, tmux popup). Rex replaces it with one action + ~45-line block | `attention.py`, `richy-attention.{service,path}`; proof: `richy_attention` action, client-side verified via OCR | **fixed** (2026-12-22): `./richy attention REASON [--message TEXT]` still writes the runtime file, then pushes `rex -s <session> do richy_attention` when the presentation is `rex` (`_tools/presentation.py`: `~/.local/share/richy/presentation.json` `{presentation, rex_session}`, overridden by env `RICHY_PRESENTATION`/`RICHY_REX_SESSION`; guarded by `rex` on PATH, 15s timeout, failures ignored). `presentation/rex/init.lua` sets those env vars on the Agent terminal (`env` option verified live: printed `ENV=rex`). Live: `./richy attention done --message "B1 live test"` created an active window in the Richy session showing `✓ DONE · raised 16:48:48 · B1 live test`; closed cleanly. Old terminal watcher unit still active (retire in B3/B4) |
| B2 | `show` presentation half (open/reveal/preview/find/web, 293 + 160 lines of Hyprland dispatch) duplicates `rex open` + `viewer.file` + `fs.browser` | proofs today: viewer rendered `demo.md`; browser hints; `rex open --help` (URLs+files, localhost forwarding) | **proven pieces** → decide which `show` subcommands to re-route vs keep |
| B3 | No setup profile: `--desktop` conflated install of terminal stack with Richy itself | `setup --help` flags | **fixed** (2026-12-22): `./richy setup --presentation rex [--rex-session LABEL]` copies `presentation/rex/` into `~/.config/rex` (a differing `init.lua` is saved as `init.lua.before-rex-<time>`), writes `~/.local/share/richy/presentation.json`, and disables the installed `richy-attention.{path,service}` units; `--presentation terminal` records the terminal choice. Guarded with `--check`/`--verify`; tests in `test_setup.py`. Applied live (watcher disabled/inactive) |
| B4 | Hub picker binds its shortcut inside the richy tmux server only; F9 is lost outside the terminal | `hub_launch.py:112-121` `sync_key()` mux commands | **decision** → hub stays a CLI (`./richy hub` in any tty) or gets a Rex block later |
| B5 | Richy's dictation (F8, vosk, tmux popup) is redundant here — superwhisper is already the global voice path on this machine | `_tools/tmux.conf` F8; `dictate.py` | **decision** → retire for the rex profile |

## C. Engine facts that make the split cheap (keep, don't fix)

| # | Fact | Evidence |
|---|---|---|
| C1 | Chat binding is env-derived (`CODEX_THREAD_ID` → `CLAUDE_CODE_SESSION_ID` → `uuid5(opencode:<OPENCODE_SESSION_ID>)` → `RICHY_CHAT_ID`); works wherever the agent runs | `richy:66-69` |
| C2 | `resume` fails cleanly when unbound — no silent cross-chat fallback | `task_state.py:100-107` |
| C3 | State is plain files (`memory/`, `03_handoff/records/`); workers use git worktrees with zero presentation refs | audit greps |
| C4 | OpenCode 2.5.1 full CLI flags: `--standalone`, `--server`, `--auto`, `--continue/-c`, `--session/-s`, `--prompt/-p` (no `--model`/`--agent`; exit 1 "Unrecognized flag") | pty probes 2026-12-22 |
| C5 | `OPENCODE_CONFIG_CONTENT` is honored by `--standalone` servers (footer showed the configured model and `Richy-Ask`) but **ignored by the shared background service** (footer stayed GLM-5.3); `OPENCODE_CONFIG` path env is not picked up either | pty probes |
| C6 | `.opencode/plugins/richy.js` reads `RICHY_PROJECT_ROOT`/`RICHY_PYTHON`/`RICHY_REVIEW_EDITS`/`RICHY_REVIEW_PROBE` from the server process env. Probe file: created with `--standalone`, missing with the shared service | pty probes |
| C7 | Sessions share one `opencode.db` between standalone servers and the background service (a `mini --standalone` chat appears in the shared `opencode session list` and was continued in the full TUI) | `session list`, Yury's continuation |
| C8 | `opencode --prompt TEXT` (full TUI) sends the prompt; config `model` and `default_agent` select the model/agent (footer confirmed) | pty probes |

## D. Rex-side quirks (documented; upstream candidates for the rex-rune fork)

| # | Quirk | Workaround |
|---|---|---|
| D1 | `rex.every` timers are pure Lua — no exec/call/os.execute, mutations don't redraw | push model: `rex -s SESSION do richy.status.refresh` after writes |
| D2 | Blocks don't know their session (`self.session_id` nil) → no self-close | **fixed**: creators thread `session_id` through layout options; q (handoff) / any key (attention) self-close via attach → describe_block → detach_block → block.close → close_window-if-empty. Verified: shared window keeps siblings, sole window disappears |
| D3 | A block created in an unviewed tab stays blank until first size | `rex block call -b <ID> resize '{"columns":W,"rows":H}'` |
| D4 | init.lua actions/registers apply at `rex config reload`, not plugin restart | reload after edits |
| D5 | Block targeting accepts only full `block:…` ids | resolve via `block ls --json | jq` |
| D6 | Omarchy's emoji-completion toggle (shell `emojis` plugin) grabs **ctrl+alt+h** via a layer-shell intercept — invisible to `hyprctl binds`, so chord choice must be physically tested. Richy access chord is now **ctrl+alt+o** | this file; `~/.config/rex` history |
| D7 | `rex.call(method, args)` returns `result, err` — failures give **nil + message, never raise**; discarding the second value hides every error | always capture both |
| D8 | Session-scoped plugin calls 409 "stream is not attached" until `rex.call("session.attach", {session_id=…})`; `rex.invoke` runs **actions**, not API methods; plugin-env `rex.session` is empty (sugar lives in config/script envs) | attach first; use `rex.call` in plugins, `rex.session.*` in init.lua |
| D9 | `rex api ls` truncates the method list — `new_split`/`new_block`/`new_layer` only appear in `help.all` | `rex api call help.all '{}'` |
| D10 | `rex.client.queue("session.select", …)` is refused until **Remote control** is on for the host in Rex Rune (Settings → Remote Hosts; stored as `hosts[].remote_control` in `~/.config/rex-rune/workspace.json`) — "The person at that computer can turn it on" | one-time client consent |
| D11 | `session.focus_block` / `focus_window` do NOT switch the client to another session — only the client action `session.select` does | `rex.client.queue("session.select", {session_id, window_id})` |

## Work order (from the plan)

- [x] P0 — plugin vendored here (`presentation/rex/`)
- [x] chord UX v2 — ctrl+alt+o splits handoff into the **current tab** (no
      context switch); q self-closes; universal close is Ctrl+Shift+W
      (`client.close`)
- [x] agent session — a named **Richy** Rex session whose `Agent` tab is a Rex
      terminal running the Richy harness (`./_tools/agent`, cwd = repo root,
      no tmux). `ctrl+alt+r` (`richy_agent_open`) selects it via the client
      action `session.select`, creating session/window if missing. Verified
      headlessly: session + Agent window + terminal running the Richy harness
      were created (`rex ls` shows `Richy`; capture shows the Hub picker)
- [x] Yury turned on **Remote control** for the host in Rex Rune; `ctrl+alt+r`
      selects the Richy session, `ctrl+alt+o` splits the handoff in-tab
- [x] A1+A2 — full OpenCode TUI launcher (`opencode --standalone --prompt START` + `OPENCODE_CONFIG_CONTENT` model/agent); guard adapted for the full-TUI shape
- [x] B1 — `./richy attention` pushes to Rex when presentation is rex (file +
      env marker on the Agent terminal); `--message` shown in the note
- [ ] A2/B4/B5 — decisions recorded above get a config surface
- [x] B3 — `setup --presentation rex` (plugin install + backup, presentation
      config, stops the desktop watcher)
- [x] chat-continuity: the full TUI launched by the new harness sets
      `OPENCODE_SESSION_ID` for tool shells; this continued chat (`ses_d60a81…`)
      crossed mini → full TUI and `./richy resume` returns `status: bound`;
      sessions share `opencode.db` between standalone servers and the shared
      service
- [x] by-use tests — `presentation/rex/test_rex.py` (live capture against a
      scratch Rex session: handoff render + palette HTML, n/r record nav, q
      self-close, attention note, `./richy attention` push); ran OK live
