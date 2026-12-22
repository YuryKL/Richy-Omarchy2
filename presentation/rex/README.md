# Rex presentation plugin (opt-in)

Richy's state, shown inside the Rex terminal client: handoff records with
navigation, attention signals, and refresh pushes — rendered server-side by
the Rex server, displayed by any Rex client (blocks-preview fork or later
upstream block support).

Nothing here is required to run Richy. The engine, the Richy Terminal, and
this presentation layer are independent.

## Install

```sh
./richy setup --presentation rex --rex-session Richy   # plugin + config + stops terminal watcher
rex config reload                                      # registers actions and the chord
rex api call server.plugin_restart '{"name":"richy"}'
```

Manual install (same files):

| File | Installs to |
|---|---|
| `init.lua` | merged into `~/.config/rex/init.lua` (actions + access chord) |
| `richy/plugin.lua` | `~/.config/rex/richy/plugin.lua` (block types; header comment is the probed plugin-API contract) |

```sh
mkdir -p ~/.config/rex/richy
cp init.lua ~/.config/rex/init.lua
cp richy/plugin.lua ~/.config/rex/richy/plugin.lua
rex config reload                      # registers actions and the chord
rex api call server.plugin_restart '{"name":"richy"}'
```

## What you get

```sh
rex -s <session> do richy_handoff_show      # latest handoff in a focused tab
rex -s <session> do richy.status.refresh    # push after a checkpoint/note
rex -s <session> do richy_attention kind=done message="finished"   # or kind=question
rex do richy_agent_open                     # show the Richy agent session (opens it if needed)
```

Client chords (after `rex config reload`):

| chord | does |
|---|---|
| `ctrl+alt+o` | open the latest handoff **inside the current tab** (splits the focused pane; no context switch) |
| `ctrl+alt+r` | select the **Richy** session in the client — its **Agent** tab is a Rex terminal running `./_tools/agent` (the Richy harness, no tmux); creates it on first use |

`ctrl+alt+r` uses the client action `session.select` through `rex.client.queue`.
Rex Rune refuses it until **Remote control** is on for this host (the client's
one-time consent: Settings → Remote Hosts, or Command Palette → "Turn on remote
control for <host>"). The Richy session itself is named `Richy`; its agent tab
is window `Agent`, and it can gain presentation tabs (handoff, attention) of
its own.

In the handoff pane: `n`/`p` (record), `r` (latest), `j/k/↑↓/g/G/PgUp/PgDn`
(scroll), **`q` closes the pane** (and its tab if it was the only pane).
The attention note closes on any key. Universal Rex close: **Ctrl+Shift+W**
(`client.close` — focused pane, or the tab when it has one pane).

## Attention from any Richy agent

```sh
./richy attention question --message "Which database?"   # or done
```

Writes the usual runtime signal and, when the presentation is `rex`, pushes the
note into the `rex_session` (default `Richy`). Choose the presentation in
`~/.local/share/richy/presentation.json` (`{"presentation":"rex","rex_session":"Richy"}`)
or per launch with `RICHY_PRESENTATION=rex` / `RICHY_REX_SESSION` — the Agent
terminal created by `ctrl+alt+r` sets both. Guarded: no `rex` on PATH or a
failed call never breaks the terminal signal.

## Test

```sh
python3 presentation/rex/test_rex.py
```

Needs a live Rex server; runs in a scratch session and cleans up. Skips when
`rex` or a server is absent.

## Status

- [x] Blocks proven live (2026-12-22): styled rendering, record navigation,
      push refresh, attention proof verified client-side
- [x] `./richy attention` pushes the signal (see Attention above)
- [x] `setup --presentation rex` installs this path
- Live check: `python3 presentation/rex/test_rex.py` (scratch session, capture-based)
