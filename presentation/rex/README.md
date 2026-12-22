# Rex presentation plugin (opt-in)

Richy's state, shown inside the Rex terminal client: handoff records with
navigation, attention signals, and refresh pushes — rendered server-side by
the Rex server, displayed by any Rex client (blocks-preview fork or later
upstream block support).

Nothing here is required to run Richy. The engine, the Richy Terminal, and
this presentation layer are independent.

## Files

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
rex do richy_agent_open                     # raise the Richy Terminal (selected agent)
```

Client chords (after `rex config reload`):

| chord | does |
|---|---|
| `ctrl+alt+o` | open the latest handoff **inside the current tab** (splits the focused pane; no context switch) |
| `ctrl+alt+r` | raise the Richy Terminal, starting its service if needed |

In the handoff pane: `n`/`p` (record), `r` (latest), `j/k/↑↓/g/G/PgUp/PgDn`
(scroll), **`q` closes the pane** (and its tab if it was the only pane).
The attention note closes on any key. Universal Rex close: **Ctrl+Shift+W**
(`client.close` — focused pane, or the tab when it has one pane).

## Status

- [x] Blocks proven live (2026-12-22): styled rendering, record navigation,
      push refresh, attention proof verified client-side
- [ ] `./richy attention` does the push itself (see
      [ISSUES.md](ISSUES.md) B1)
- [ ] `setup --presentation rex` installs this path (B3)
