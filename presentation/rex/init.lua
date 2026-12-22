-- Richy experiment: server-rendered blocks for the Richy workspace,
-- shown by the patched Rex Rune client (blocks-preview fork).
rex.plugin {
  name = "richy",
  module = "richy.plugin",
}

-- Raise the selected agent's terminal. Currently the Richy Terminal
-- (org.richy.Terminal*, started via its user service) - same focus path
-- Richy's attention daemon uses, minus the tmux popup machinery.
local AGENT_CLASS = "^org[.]richy[.]Terminal([.]Startup)?$"

local function agent_focus_once()
  local h = rex.exec.start { "omarchy", "hyprland", "focus", "app", AGENT_CLASS }
  local res = h:wait()
  return type(res) == "table" and res.ok and true or false
end

local function agent_open()
  if agent_focus_once() then return "focused" end
  local h = rex.exec.start { "systemctl", "--user", "start", "richy-terminal.service" }
  h:wait()
  for i = 1, 10 do
    rex.sleep(0.2)
    if agent_focus_once() then return "started+focused" end
  end
  return "not found"
end

rex.action {
  name = "richy_agent_open",
  title = "Open Richy Agent",
  description = "Raises the selected agent terminal (Richy Terminal), starting it if needed.",
  run = function(ctx, args)
    return { status = agent_open() }
  end,
}

-- Client chords (apply after `rex config reload`):
--   ctrl+alt+r  raise the Richy Terminal (selected agent)
--   ctrl+alt+o  open the latest handoff INSIDE the current tab
-- Chords must be validated by physical press: Omarchy's shell emoji-completion
-- plugin hijacked ctrl+alt+h via a layer-shell intercept invisible to hyprctl.
rex.bind("ctrl+alt+r", function(ctx, ev)
  agent_open()
end)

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
  if type(sid) ~= "string" then return end
  local anchor = ctx and ctx.block_id
  if type(anchor) == "string" then
    -- Split the focused block in place: no context switch, no new tab.
    -- Attach first: session-scoped calls 409 on an unattached stream.
    rex.call("session.attach", { session_id = sid })
    local _, serr = rex.session.new_split {
      session_id = sid,
      anchor_id = anchor,
      layout = rex.layout.block {
        flavor = "richy.status.handoff",
        options = { session_id = sid },
      },
      direction = "horizontal",
      side = "after",
      ratio = 0.38,
      focus = true,
    }
    if serr == nil then return end
    local g = io.open("/tmp/opencode/rex-plugin-dump.txt", "a")
    if g then g:write("bind split ERR: ", tostring(serr), "\n") g:close() end
  end
  rex.session.new_window {
    session_id = sid,
    layout = rex.layout.block {
      flavor = "richy.status.handoff",
      options = { session_id = sid },
    },
  }
end)

-- Open the latest Richy handoff in a new window, from any chat or shell:
--   rex do richy_handoff_show
rex.action {
  name = "richy_handoff_show",
  title = "Show Richy Handoff",
  description = "Opens the latest Richy handoff record, rendered server-side by the richy plugin.",
  run = function(ctx, args)
    local w, err = rex.session.new_window {
      layout = rex.layout.block {
        flavor = "richy.status.handoff",
        options = { session_id = ctx and ctx.session_id },
      },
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
          session_id = ctx and ctx.session_id,
        },
      },
    }
    if err ~= nil then error(err, 0) end
    return { window_id = w.window_id }
  end,
}
