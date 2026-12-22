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
```

In the client: click the handoff pane and use `n`/`p` (record), `r` (latest),
`j/k/↑↓/g/G/PgUp/PgDn` (scroll). `ctrl+alt+o` opens the handoff tab from any
pane. The attention note dismisses on any key.

## Status

- [x] Blocks proven live (2026-12-22): styled rendering, record navigation,
      push refresh, attention proof verified client-side
- [ ] `./richy attention` does the push itself (see
      [ISSUES.md](ISSUES.md) B1)
- [ ] `setup --presentation rex` installs this path (B3)
