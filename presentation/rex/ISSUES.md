# Issues — engine/presentation decoupling

Working log for the `rex-decoupling` branch. Statuses:
**open** = needs a fix in this fork, **proven** = fix already demonstrated,
**decision** = needs Yury to choose, **quirk** = Rex behavior documented, not
fixed here. Sources: repo audit + live proofs, 2026-12-22 (details in
`memory/entries/` and `/home/yury/Work/richy-rex-decoupling.md`).

## A. Richy couples the agent experience to the terminal (the core complaint)

| # | Issue | Evidence | Status |
|---|---|---|---|
| A1 | `harness.py` substitutes the client: `opencode mini --standalone` — mini is OpenCode's "minimal interactive interface" (fewer `/` commands, `ctrl+p` menu behavior) and `--standalone` uses a private server, so sessions differ from the terminal one | `opencode mini --help`; `harness.py:49`; version gate `harness.py:16-20` requires 2.5+ "mini and standalone" | **open** → launcher profile: rex profile = full TUI + shared background service |
| A2 | The launch is wrapped by `guard.attach` (stdio bridge, `RICHY_REVIEW_EDITS`, `check_profile` refusing launch unless deny-rules confirm) + optional `--agent richy-ask` + injected `START` prompt | `guard.py:1,32-44`; `harness.py:11-13,45-48` | **decision** → these are safety/behavior features, not terminal features; port them to the new profile deliberately, keep or drop per feature |
| A3 | Everything runs inside `tmux -L richy-agent`: `tmux-256color`, `set-clipboard off`, status bar owns **F8** (dictation) and **F9** (hub) | `_tools/terminal`, `_tools/tmux.conf` | **open** → bypassed entirely by the rex profile; terminal profile keeps it |

## B. Presentation machinery welded to the engine

| # | Issue | Evidence | Status |
|---|---|---|---|
| B1 | `./richy attention` = runtime file + 2 systemd units + 127-line daemon (hyprctl focus, screensaver kill, tmux popup). Rex replaces it with one action + ~45-line block | `attention.py`, `richy-attention.{service,path}`; proof: `richy_attention` action, client-side verified via OCR | **proven** → wire into `./richy attention` as a guarded push (P1) |
| B2 | `show` presentation half (open/reveal/preview/find/web, 293 + 160 lines of Hyprland dispatch) duplicates `rex open` + `viewer.file` + `fs.browser` | proofs today: viewer rendered `demo.md`; browser hints; `rex open --help` (URLs+files, localhost forwarding) | **proven pieces** → decide which `show` subcommands to re-route vs keep |
| B3 | No setup profile: `--desktop` conflates install of terminal stack with Richy itself | `setup --help` flags | **open** → `--presentation {terminal,rex,none}` (P2) |
| B4 | Hub picker binds its shortcut inside the richy tmux server only; F9 is lost outside the terminal | `hub_launch.py:112-121` `sync_key()` mux commands | **decision** → hub stays a CLI (`./richy hub` in any tty) or gets a Rex block later |
| B5 | Richy's dictation (F8, vosk, tmux popup) is redundant here — superwhisper is already the global voice path on this machine | `_tools/tmux.conf` F8; `dictate.py` | **decision** → retire for the rex profile |

## C. Engine facts that make the split cheap (keep, don't fix)

| # | Fact | Evidence |
|---|---|---|
| C1 | Chat binding is env-derived (`CODEX_THREAD_ID` → `CLAUDE_CODE_SESSION_ID` → `uuid5(opencode:<OPENCODE_SESSION_ID>)` → `RICHY_CHAT_ID`); works wherever the agent runs | `richy:66-69` |
| C2 | `resume` fails cleanly when unbound — no silent cross-chat fallback | `task_state.py:100-107` |
| C3 | State is plain files (`memory/`, `03_handoff/records/`); workers use git worktrees with zero presentation refs | audit greps |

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
- [ ] Yury turns on **Remote control** for the host in Rex Rune (Settings →
      Remote Hosts, or palette → "Turn on remote control for …") so
      `session.select` is allowed, then presses `ctrl+alt+r`
- [ ] A1+A2 — launcher profile for the rex presentation (client-fidelity test: full TUI, shared server, same `/` commands)
- [ ] B1 — `./richy attention` gains the guarded rex push
- [ ] A2/B4/B5 — decisions recorded above get a config surface
- [ ] B3 — `setup --presentation rex`
- [ ] chat-continuity live test (full opencode, shared server, close/reopen, `./richy resume`)
- [ ] by-use tests for the rex profile (capture-based)
