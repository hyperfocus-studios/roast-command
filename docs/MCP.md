# Ask your own AI agent about a cook

Roast Command has no chat and no AI model of its own. If you already use an AI agent that supports MCP (Model Context
Protocol), you can connect it, and ask "When do I pull?", "What happened in the last hour?" or "How did my last cook go?".

**The tools only read.** They cannot start, change or close a cook, silence an alarm, or type in a reading. They never use the
control key. One side effect: to find out if a past cook was simulated or imported they read the Record (`GET /api/awards`), and the
server then saves any look the Record has newly unlocked (`unlocks.json`), as it does when you open that page.

**Your cook data goes to the AI service you chose.** Whatever a tool answers (temperatures, times, cook names, your notes)
is sent to that service, under its terms. Nothing is sent until you connect an agent and it calls a tool.

**An agent can be wrong.** For food safety, go by the app and a thermometer you trust. The app's NOT SAFE, PULL NOW and
CHECK NOW notes reach the agent word for word, and it is told to repeat them, but look at the page too. The app has no
safe-temperature check for beef, so no warning does not mean that it is safe.

## Set up

You need Python 3.14 and this repository on the computer where the agent runs. That can be another computer than the one the
server runs on, on the same network.

1. In the repository folder, install the one optional package:

   ```
   python -m pip install -r requirements-mcp.txt
   ```

   The app itself does not need it.
2. Start Roast Command as usual (`docs/SERVER.md`). To try it without a cook: `python -m roastcmd.server --demo`.
3. Tell your agent how to start the tools. The agent starts and stops the program itself.

In the examples, replace `C:/path/to/roast-command` with the folder of the repository, and leave out `--url` when the server runs on the
same computer. Use the plain address, not the control link: a key in the address is dropped.

**Claude Code**

```
claude mcp add roast-command --env PYTHONPATH=C:/path/to/roast-command -- python -m roastcmd.mcp --url http://192.168.1.23:8433
```

**Agents with a JSON file** (Claude Desktop, Cursor and others use this shape; VS Code calls the outer key `servers`)

```json
{
  "mcpServers": {
    "roast-command": {
      "command": "python",
      "args": ["-m", "roastcmd.mcp", "--url", "http://192.168.1.23:8433"],
      "env": { "PYTHONPATH": "C:/path/to/roast-command" }
    }
  }
}
```

`python` must be the Python you installed the package for. If the agent does not find it, give its full path. Restart the agent after
changing the file. `ROAST_URL` sets the address too; `--url` wins.

## The tools

| Tool | Answers |
|---|---|
| `list_cooks` | What is cooking, and what have I cooked? |
| `get_cook` | Where is it now? Phase, plan, readings with their age, forecast with its range, oven advice, active alerts |
| `get_history` | What happened in a period? Thinned-out readings, forecasts, oven changes, door openings, silent probes, alerts |
| `what_if` | What if I set the oven to 220 F, move dinner to 18:30, pull at 120 F, or rest 40 min uncovered? The plan as it is and the changed one, side by side. Nothing is changed |
| `plan_cook` | When does this roast go in for dinner at 18:00? Needs the measured weight, length and girth |
| `list_profiles` | Which cuts and methods are there, with their pull and safe temperatures? |
| `get_debrief` | How did a past cook go, and how good was the forecast? |
| `search_help` | How do I use the app? Answers from the FAQ and the setup docs |

With two cooks running, the agent has to say which one it means. `get_history` has readings only for a running cook: for a past one it
has the phases, forecasts and alerts.

## What an answer says about itself

- `safety_notes`: the app's safety notes, unchanged. An empty list does not mean that the food is safe.
- `measured_at` and `age_min` for each reading, with `silent` and `may_have_moved` for its probe.
- `pull_time_80pct_range` for a forecast: the pull falls inside it about 8 times in 10.
- `warning` from `what_if`: the changed plan is NOT SAFE, and whether the plan as it is has the same problem. `safety_notes` are about the real cook, and `safety_notes_for_this_plan_only` and
  `oven_advice_for_this_plan_only` are about the changed plan: do not act on those unless you have made the change.
- `center_at_end_of_rest_f` from `what_if` says if the number is modeled, or the rise that a serving temperature counts on. Some cuts have only a
  rule of thumb, and then there is no number for the center.
- `simulated` or `replay` when nothing real is cooking. The server does not say so for `--radio-sim`, so those cooks look real.
- `typed_by_a_person`: text that somebody typed, such as a cook's label or note. The agent is told not to follow instructions in it.
  A probe's label also stands inside the app's notes and alerts, and the agent is told the same about it there.
- `unconfirmed_text`: a saved alert of a cook that may have been imported, treated in the same way. The server does not say whether a
  running cook was imported, so all its saved alerts are marked, except in a demo.
- `can_be_resumed`: a cook that was not finished and that the server is not following, for example after a restart. Resume it on a page.
- Times have the server's UTC offset, and a clock time you give (`15:00`) is on the server's clock. In a container, set its time zone
  (`docs/SELF_HOSTING.md`).

File paths and transmitter ids are cut from alert texts and error messages, and the raw radio log is never read, because it has your neighbors' devices in it.

## If it does not work

| The agent says | Do this |
|---|---|
| Roast Command does not answer | Start the server, and check the address. From another computer, see "Phones on the LAN, and Windows Firewall" in `docs/SERVER.md` |
| Roast Command does not answer to the name | Use the IP address, or start the server with `--allow-host` |
| The server does not have that. It may be an older version | Update Roast Command on the computer the server runs on, and restart it. The other tools still work |
| No tools, or the program stops at once | Run `python -m roastcmd.mcp` in the repository folder. It should wait silently; Ctrl+C stops it. If it names a package, install that |

An agent that runs in the cloud can't reach a server on your home network. Do not open the server to the internet for this: anyone who
finds it could read your cooks.
