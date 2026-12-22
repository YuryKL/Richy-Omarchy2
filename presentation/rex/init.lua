-- Richy experiment: server-rendered blocks for the Richy workspace,
-- shown by the patched Rex Rune client (blocks-preview fork).
rex.plugin {
  name = "richy",
  module = "richy.plugin",
}

-- Richy access chord (client keys; applies after `rex config reload`):
--   ctrl+alt+o  open the latest handoff record in a focused tab
-- NOTE: ctrl+alt+h was first, but the Omarchy shell's emoji-completion plugin
-- grabs it via a layer-shell keyboard intercept - invisible to `hyprctl binds`
-- and to portal globals. Only physical key presses are ground truth.
rex.bind("ctrl+alt+o", function(ctx, ev)
  local f = io.open("/tmp/opencode/rex-plugin-dump.txt", "a")
  if f then
    local parts = {}
    for k, v in pairs(ctx or {}) do
      parts[#parts + 1] = tostring(k) .. "=" .. tostring(v)
    end
    f:write("bind ctrl+alt+o ctx: ", table.concat(parts, " "), "\n")
    f:close()
  end
  local sid = ctx and ctx.session_id
  if type(sid) == "string" then
    rex.session.new_window {
      session_id = sid,
      layout = rex.layout.block { flavor = "richy.status.handoff" },
    }
  end
end)

-- Open the latest Richy handoff in a new window, from any chat or shell:
--   rex do richy_handoff_show
rex.action {
  name = "richy_handoff_show",
  title = "Show Richy Handoff",
  description = "Opens the latest Richy handoff record, rendered server-side by the richy plugin.",
  run = function(ctx, args)
    local w, err = rex.session.new_window {
      layout = rex.layout.block { flavor = "richy.status.handoff" },
    }
    if err ~= nil then error(err, 0) end
    return { window_id = w.window_id }
  end,
}

-- Rex-native attention signal: a done or question block in a new, focused
-- window - the replacement shape for `richy attention done|question`.
--   rex -s SESSION do richy_attention kind=done message="deploy finished"
rex.action {
  name = "richy_attention",
  title = "Richy Attention",
  description = "Shows a done or question signal in a new focused window.",
  run = function(ctx, args)
    args = args or {}
    local w, err = rex.session.new_window {
      layout = rex.layout.block {
        flavor = "richy.attention.note",
        options = {
          kind = args.kind or "done",
          message = args.message or "",
        },
      },
    }
    if err ~= nil then error(err, 0) end
    return { window_id = w.window_id }
  end,
}
