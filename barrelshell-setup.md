# BarrelShell — Setup & Deployment Guide

**BarrelShell** (barrelshell.com): the **Shell** is the platform —
self-hosted Ollama, the Python core, and the settings and skills
around it. A running bot instance is a **Barrel**.

Deployment of the agentic Telegram bot (**v5 script**: identity + history +
tools + pulse scheduler + logging) with a Python virtual environment
and automatic start/crash recovery.

Covers **Ubuntu/Linux** (systemd) and **Windows 10/11** (Task
Scheduler). The script itself is plain cross-platform Python — only
the service wrapper differs.

**Ollama location:** the guide assumes Ollama runs on the same
machine. To use an Ollama instance on another device, uncomment the
`OLLAMA_HOST` lines in step 5 and see the "Remote Ollama" note there.

---

## Recommended first run: dashboard setup wizard

After installing dependencies (step 1) and Ollama, run `python barrel_v1.py`
from the project directory with **no Telegram environment variables set**.
Open **http://127.0.0.1:8787/setup**. The wizard creates your identity,
tests Ollama with a real generation, lets you preview the personality without
saving memories, and optionally links Telegram using a one-time pairing link.
You do not need to copy the example files or look up your Telegram numeric ID.

Telegram credentials are saved in `secrets.local.json` and become active after
a process restart. This file is unencrypted: protect the project directory and
never commit it. Environment variables take precedence over wizard settings;
keep using them for an existing deployment, or remove them before pairing in
the wizard. A configured Ollama address is saved as `ollama_host` in
`config.json`, with `OLLAMA_HOST` still taking precedence.

Existing setups are preserved unless you explicitly save replacements. Use
**Setup / Settings** to reopen the wizard, or **Save & finish later** to resume.
The detailed manual/service-deployment steps below remain supported.
See [ONBOARDING.md](ONBOARDING.md) for acceptance tests and recovery steps.

## 1. Get the files and set up a virtual environment

**Linux:**

```bash
sudo apt update && sudo apt install -y git python3-venv

git clone https://github.com/jkries/barrelshell.git ~/barrelshell
cd ~/barrelshell

python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

readlink -f .venv/bin/python   # note this absolute path for systemd
```

**Windows (PowerShell):** install Python from python.org (check "Add
to PATH"), then:

```powershell
git clone https://github.com/jkries/barrelshell.git C:\barrelshell
cd C:\barrelshell

py -3 -m venv .venv
.venv\Scripts\Activate.ps1
# If activation is blocked:
#   Set-ExecutionPolicy -Scope CurrentUser RemoteSigned

python -m pip install --upgrade pip
pip install -r requirements.txt
```

The venv's interpreter is `C:\barrelshell\.venv\Scripts\python.exe` —
services run it directly, no activation needed.

PDF reading is included. For optional JavaScript-page rendering, install
`requirements-browser.txt`, run `python -m playwright install chromium`,
and set `fetch_browser_enabled` to `true`. See [FETCHING.md](FETCHING.md)
for upgrade and test instructions. Install Chromium as the same OS user
that runs the bot service.

> No git? Download the ZIP from
> https://github.com/jkries/barrelshell and extract it to that folder
> instead — the rest of the guide is identical. To update later,
> `git pull` (or re-download); your `config.json`, `identity.md`,
> `pulse.md`, `skills/`, and all runtime state are yours and are never
> overwritten.

## 2. Project files

The clone gives you the first group below. Copy the three `.example`
files to their real names — those copies are yours, and updates never
overwrite them:

**Linux:**

```bash
cp config.example.json config.json
cp identity.example.md identity.md
cp pulse.example.md pulse.md
```

**Windows:**

```powershell
copy config.example.json config.json
copy identity.example.md identity.md
copy pulse.example.md pulse.md
copy run_barrel.example.bat run_barrel.bat
```

```
Ships with the repo:
  barrel_v1.py          the core
  dashboard.html        the dashboard UI — edit and refresh to restyle
  bundled/              BarrelShell's own tools, as skills — updates with the platform
  config.example.json   copy to config.json and edit
  identity.example.md   copy to identity.md — your Barrel's persona
  pulse.example.md      copy to pulse.md — scheduled tasks (cron syntax)
  run_barrel.example.bat  Windows: copy to run_barrel.bat (holds settings + restart loop)

Yours, never touched by updates:
  config.json           your tunables, merged over built-in defaults
  identity.md           persona
  pulse.md              scheduled tasks
  sidebars.md           named sub-agents for /sidebar (optional)
  skills/               your own drop-in skills
  .env / run_barrel.bat your credentials (see step 5)

Created automatically:
  history.md            durable facts your Barrel saves
  web_chat.json         dashboard chat transcript
  archives.md           the archive skill's dated log of topics discussed over time
  archive_state.json    tracks how far the archive has caught up (don't hand-edit)
  messages.db            the transcript skill's permanent backup — every message,
                         structured and searchable (run backfill_transcript.py once
                         to pull in history from before this skill was installed)
  pulse_state.json      pulse last-run tracking
  pulse_pending.json    tasks awaiting /approve
  reminders.json        pending one-shot reminders
  token_usage.json      lifetime + per-day token counts
  agent_log.jsonl       full turn/tool log
  workspace/            the ONLY folder the file skill can touch
```

**Pruning topic summaries (1.01 test build).** In Telegram or the dashboard,
use `/archive prune project name` to preview every summary containing that
phrase (case-insensitive). To delete exactly those entries, send the displayed
`/archive confirm CODE` in the same chat within five minutes. If the archive
has changed, preview again. This removes summaries from `archives.md` only;
it does not delete conversations or reset archive progress. Kit and scheduled
tasks cannot confirm the deletion for you.

## 2b. Configuration and drop-in skills

Two things survive every update to the main script because they live
outside it:

**config.json** — copy `config.example.json` to `config.json` and
edit. It's merged over built-in defaults, so any key you omit (or any
new setting a future version adds) just uses the default; an old
config never breaks a new script. Change the model here instead of
editing the script: `"model": "gemma3:12b"`. Secrets never go in this
file — they stay in `.env` / `run_barrel.bat`.

**Photo understanding (optional)** — set `"vision_model"` in
config.json to a vision-capable model you've pulled (e.g.
`gemma3:4b`, `qwen2.5vl:3b`, `minicpm-v`) and restart. Incoming
Telegram photos are then described by that model and the description
feeds the normal conversation — your main model stays whatever you
chose. Leave it empty and photos get the polite "text only" reply.
Note the honest limit of this design: the bot works from a
*description* of your photo, not the pixels, so fine detail
questions can exceed what the description captured.

**skills/** — every `.py` file in this folder defining a `SKILL`
dict (`name`, `desc`, `handler`) is merged into the tool registry at
startup; the console lists what loaded. `skills/example_roll.py`
shows the contract and is safe to delete. A skill file may override a
built-in tool by using its name — the console says so loudly.

> **Skills are code.** They execute with the bot's full permissions
> the moment the bot starts. Read any skill you didn't write before
> putting it in this folder — this is the same trust decision as
> running any downloaded script.

## 3. Choosing a model for your hardware

What matters for this project is **instruction-following and protocol
discipline** (the model must use the tool tags and `PULSE_OK`
correctly), not encyclopedic knowledge. Bigger models follow the
protocol more reliably; below ~4B expect regular tag mistakes and
persona drift.

All sizes assume Ollama's default Q4_K_M quantization. Rough guide:

| Host hardware | Suggested models | Notes |
|---|---|---|
| CPU-only or ≤6 GB VRAM, 8–16 GB RAM | `qwen3:4b`, `llama3.2:3b`, `gemma3:4b` | Works, but slow on CPU and flaky on protocol — fine for development, frustrating as a daily bot |
| 8 GB VRAM (RTX 3060/4060 class) | `qwen3:8b`, `llama3.1:8b` | The sweet spot for this project; script default |
| 12–16 GB VRAM (RTX 4070 Ti/4080), or Mac 16–32 GB unified | `qwen3:14b`, `gemma3:12b`, `phi4:14b` | Noticeably better protocol adherence and search-result synthesis |
| 24 GB VRAM (RTX 3090/4090), or Mac 32–48 GB unified | `qwen3:32b`, `gemma3:27b` | Very reliable tag discipline; comfortable headroom for larger `NUM_CTX` |
| 64 GB+ unified (Mac Studio, DGX Spark / GX10 class) | `qwen3:32b` at high context, `llama3.3:70b` | 70B-class models are dramatically better at knowing *when* to use a tool vs. answer |

Two model-specific notes:

- **Context costs memory.** `NUM_CTX` grows the KV cache, which
  competes with model weights for VRAM. If a model that fits suddenly
  crawls or spills to CPU after raising `NUM_CTX`, that's why.
- **Thinking models.** Use `/think` in Telegram or dashboard chat to toggle
  Ollama thinking requests. The first toggle requests OFF; subsequent toggles
  alternate ON/OFF. `/think on` and `/think off` set an explicit preference,
  `/think status` reports it, and `/think default` restores the model default.
  Until changed, no override is sent. This is per-chat, session-only, takes
  effect next turn, and also applies to `/ask`, `/sidebar`, and scheduled turns
  using that chat. It does not change setup previews or the separate vision
  description model, and it does not display reasoning traces. Models must
  support the requested mode; some always-think or level-based models cannot
  disable reasoning via a boolean switch. Use current Ollama and run
  `pip install -r requirements.txt` to ensure the Python client supports `think`.

Switch models with `ollama pull <model>`, edit the `MODEL` constant,
restart the service.

## 3b. Local-only mode (skipping Telegram)

Telegram is optional. If you provide no `TELEGRAM_BOT_TOKEN` and no
`TELEGRAM_ALLOWED_IDS`, your Barrel starts in **local-only mode**: the
dashboard becomes its only interface, and scheduled tasks, reminders,
and task proposals are delivered to the dashboard's chat panel instead
of Telegram. The startup banner says which mode it chose.

In local-only mode the web conversation is saved to `web_chat.json`,
so the transcript survives a restart or a page reload — with no
Telegram, that file is the only record of your chats.

To use it, skip step 4 entirely and start your Barrel (step 6); open
http://127.0.0.1:8787 and talk to it there. Telegram remains the
recommended interface — it's the easier phone experience, and it can
push messages to you rather than waiting for a browser tab to poll.

> **Viewing the dashboard from another device.** By default it binds
> to `127.0.0.1` and has no login. If you change `dashboard_host`,
> your Barrel will **refuse to start the dashboard** unless you also
> set `"dashboard_token"` in config.json — then open
> `http://host:8787/?token=YOUR_TOKEN` once and a cookie keeps you
> signed in. SSH-tunnelling the port stays the safer option.

## 4. Telegram setup

**Create the bot.** Message **@BotFather** on Telegram → `/newbot` →
choose a display name and a unique username ending in `bot`. BotFather
returns the API token (format `123456789:AAF...`). Treat it like a
password.

While in BotFather, also send `/setprivacy` → your bot → **Enable**.

**Get your numeric user ID** (for the whitelist). Message
**@userinfobot** — or start your bot, send it a message, and read the
ID from the raw API:

```bash
# Linux
curl -s "https://api.telegram.org/bot<TOKEN>/getUpdates" | python3 -m json.tool
```
```powershell
# Windows
Invoke-RestMethod "https://api.telegram.org/bot<TOKEN>/getUpdates" | ConvertTo-Json -Depth 8
```

Look for `"from": { "id": 123456789, ... }`.

## 5. Secrets and configuration

Never put the token in the script.

**Linux** — create `~/barrelshell/.env`:

```ini
TELEGRAM_BOT_TOKEN=123456789:AAF...your-token...
TELEGRAM_ALLOWED_IDS=123456789

# Optional: where pulse messages/reminders default to.
# Defaults to the first allowed ID.
#PULSE_CHAT_ID=123456789

# Optional: Ollama running on ANOTHER machine — uncomment and edit.
# Leave commented when Ollama is local.
#OLLAMA_HOST=http://192.168.1.50:11434
```

```bash
chmod 600 ~/barrelshell/.env
```

**Windows** — create `C:\barrelshell\run_barrel.bat`. This wrapper holds the
configuration AND the crash recovery — the `:loop` at the bottom
restarts the bot 5 seconds after any crash, so no service manager is
needed:

```bat
@echo off
set TELEGRAM_BOT_TOKEN=123456789:AAF...your-token...
set TELEGRAM_ALLOWED_IDS=123456789

REM Optional: pulse/reminder delivery target (defaults to first allowed ID)
REM set PULSE_CHAT_ID=123456789

REM Optional: Ollama running on ANOTHER machine — remove REM and edit.
REM set OLLAMA_HOST=http://192.168.1.50:11434

REM %~dp0 = the folder this bat lives in, so the path never
REM needs editing — keep the bat in the project folder.
cd /d %~dp0
if not exist ".venv\Scripts\python.exe" (
  echo [%date% %time%] ERROR: no venv at %cd%\.venv — run: py -3 -m venv .venv >> service.log
)
:loop
.venv\Scripts\python.exe barrel_v1.py >> service.log 2>&1
echo [%date% %time%] Barrel exited (code %errorlevel%), restarting in 5s >> service.log
timeout /t 5 /nobreak >nul
goto loop
```

This file contains your token — keep it out of synced/shared folders,
and restrict it to your account (file Properties → Security).

> **Remote Ollama note.** `OLLAMA_HOST` on the bot side is half the
> job. On the machine *hosting* Ollama, the server must listen beyond
> localhost: set the environment variable `OLLAMA_HOST=0.0.0.0` there
> (on Linux, a systemd override for ollama.service; on Windows, a
> system environment variable) and restart Ollama. **Ollama's API has
> no authentication** — firewall that port (11434) so only the bot
> machine can reach it, and never expose it toward the internet.

## 6. First run (manual test)

**Linux:**

```bash
cd ~/barrelshell
set -a; source .env; set +a
.venv/bin/python barrel_v1.py
```

**Windows:** run `run_barrel.bat` from a terminal. Output goes to
`service.log` — watch it live from a second PowerShell window:

```powershell
Get-Content C:\barrelshell\service.log -Tail 20 -Wait
```

To stop it, press Ctrl+C and answer `Y` to "Terminate batch job?" —
just closing python would trigger the restart loop.

Test from Telegram:

1. Any message → reply (first one is slow while the model loads).
2. A current-events question → console/log shows a search round.
3. Tell it a fact about yourself → `/history` shows it saved.
4. "Remind me in 5 minutes to stretch" → `/reminders` lists it; the
   ⏰ message arrives within ~30s of the due minute.
5. `/pulse` → lists tasks parsed from pulse.md. Then set one task's
   schedule 2–3 minutes out (hot-reloads, no restart), watch it fire
   or log `PULSE_OK`, and revert.
6. Message the bot from a non-whitelisted account → rejection.
7. (If `vision_model` is set) send the bot a photo with a caption
   asking something about it — the reply should reflect actual image
   content, and the log gains a `vision_reply` entry.
8. On the host machine, open **http://127.0.0.1:8787** — the
   dashboard should show status, uptime, the model actually loaded in
   Ollama, and your last message. `/status.json` serves the same data
   as JSON.

Stop it (Ctrl+C) before moving on. If it's broken here, the service
wrapper will just restart a broken script forever.

## 7. Run automatically with crash recovery

### Linux — systemd

Create `/etc/systemd/system/barrelshell.service`:

```ini
[Unit]
Description=BarrelShell Barrel (Telegram agent)
After=network-online.target ollama.service
Wants=network-online.target
# Remote Ollama? Remove "ollama.service" from After= above —
# this machine doesn't run it.

[Service]
Type=simple
User=jay
WorkingDirectory=/home/jay/barrelshell
EnvironmentFile=/home/jay/barrelshell/.env
ExecStart=/home/jay/barrelshell/.venv/bin/python barrel_v1.py

# Crash recovery: always restart, wait 5s between attempts,
# give up after 5 crashes in 2 minutes (a real bug — read the
# logs instead of loop-restarting).
Restart=always
RestartSec=5
StartLimitIntervalSec=120
StartLimitBurst=5

NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
```

Adjust `User=` and paths, then:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now barrelshell
sudo systemctl status barrelshell
```

### Windows — Task Scheduler (built-in, nothing to install)

Crash recovery already lives in `run_barrel.bat`'s restart loop, so
Task Scheduler has exactly one job: launch the bat at boot. None of
its finicky restart settings are needed.

Task Scheduler → Create Task:

- **General:** name it `Barrel`; check "Run whether user is logged on
  or not" (this also hides the console window).
- **Triggers:** At startup, with a 30-second delay so networking is up.
- **Actions:** Start a program → `C:\barrelshell\run_barrel.bat`.
- **Settings:** uncheck "Stop the task if it runs longer than."

Test it now rather than at next reboot: right-click the task → Run,
then message the bot.

(If you ever want a true Windows service instead — proper Services
panel entry, cleaner process management — the third-party tool NSSM
does that, but it's not needed for this setup.)

## 8. Day-to-day operations

**Linux:**

```bash
journalctl -u barrelshell -f            # live logs (incl. pulse fires)
sudo systemctl restart barrelshell      # after editing the script
sudo systemctl reset-failed barrelshell # if it hit the crash limit
```

**Windows:**

```powershell
Get-Content C:\barrelshell\service.log -Tail 50 -Wait   # live logs
schtasks /end /tn Barrel                            # full stop
schtasks /run /tn Barrel                            # start again
```

A handy side effect of the restart loop: after editing the script,
you don't need to touch Task Scheduler — just end the python process
in Task Manager, and the loop relaunches it with your changes five
seconds later.

**Managing scheduled tasks.** `/pulse list` shows exact task names and
expiration dates. Remove one with `/pulse remove NAME` (the older
`/pulse_remove NAME` alias still works). `/pulse cleanup` removes expired
or completed tasks immediately; cleanup also runs automatically each cycle.
Use an `expires:` field directly below a task's `schedule:` for an explicit
cutoff, or `schedule: @once YYYY-MM-DD HH:MM` for work that removes itself
after one successful run. Deploy `pulse_tasks.py` with the updated core and
restart after code updates; do not overwrite your personal `pulse.md`.
See [pulse-guide.md](pulse-guide.md) for examples and retry/cancellation limitations.

**Seeing what your Barrel is doing.** Send `/trace` in any chat to
switch on a live debugging view: each skill as it fires, which file it
came from, a preview of what it returned, and a round/token summary at
the end. `/trace` again turns it off. It's per-chat and off by
default, so tracing in the dashboard won't spam Telegram. (`/train`
and `/debug` are aliases — nothing is being trained; this only shows
what the machinery is doing.)

**Long-running work.** For genuinely big builds (a website, a
larger game), two things matter: `max_tool_rounds` (how many tool
calls one turn can chain) and `num_ctx` (how much the model can hold
in mind at once) both default conservatively for broad hardware
compatibility. On a high-end machine, raising `max_tool_rounds` to
6+ and `num_ctx` to 32768 (both live via `/reload`) lets a single
turn get much further before stopping. Past a certain round count on
Telegram, you'll also start seeing interim "still working" messages
so a long build doesn't look like it's hung.

For work too big for one sitting even with generous limits, the
`project` skill tracks a to-do note across pulse cycles — start a
project, and a background task picks it up in small chunks over
time. Send `/progress` any time to see what's actively running right
now plus any longer projects waiting on their next cycle.

**Asking with a clean slate.** `/ask <question>` puts a question to
the model directly, with none of your saved history, none of the
current conversation, no persona and no tools — just the question.
It's dramatically faster (a couple of hundred characters of prompt
instead of thousands) and the answer isn't shaped by everything your
Barrel knows about you, which is what you want when you're after a
neutral read rather than a personalised one. Follow-up `/ask` calls
keep continuity with each other but never with the main thread;
`/ask clear` resets that.

**Sidebar mode.** `/sidebar` routes *every* message down that same
clean path until you send `/sidebar` again — handy for a run of
questions where the Barrel's memory of you would only get in the way.
An optional argument sets who it should be for the duration, e.g.
`/sidebar Answer as an expert on American History`. Sidebar replies
are marked with a blue diamond so a mode left on is never mistaken
for your Barrel losing its memory, it's per-chat (a sidebar on
Telegram doesn't change the dashboard), it switches itself off after
4 hours of silence, and scheduled pulse tasks always keep their full
memory and tools regardless.

**Answer length.** `/detail brief`, `/detail balanced`, and `/detail full`
set a response-style preference for this chat. Brief answers lead with the
answer and offer more detail only when useful; balanced answers include
relevant explanation; full removes general brevity constraints without forcing
verbosity. `/detail status` (or `/detail` alone) shows the preference;
`/detail default` removes it and restores the personality's usual style.

The preference is session-only, resets on restart, and applies from the next
turn to normal chat, `/ask`, `/sidebar`, and scheduled turns for that chat.
It is separate from `/think`, changes no files, and adds no token cutoff.
Explicit user requests for an answer's detail take precedence, and essential
warnings, commands, code, and required steps should not be dropped to save
space. The model still determines exact length. Setup previews and the vision
description model are unaffected; the normal answer about an image follows
the chat's preference.

**Named sub-agents.** Define them in `sidebars.md` next to
barrel_v1.py — a `##` heading with a one-word name, an optional
`model:` line, then the system prompt — and call one with `/sidebar
coder`. `/sidebar list` shows what's defined. Each gets a clean slate,
and giving a `model:` lets a sub-agent run a different model entirely
(a coder model for programming questions, say); the reply is tagged
with the model name so asking the same question of several models
gives you attributable answers. A model that isn't pulled is caught
when you activate the sidebar, with the `ollama pull` line you need.
The file is re-read on every use, so edits apply immediately.

**Rich text on Telegram.** `"rich_text": true` (the default) turns
the markdown your Barrel naturally writes into Telegram's formatting:
**bold**, `inline code`, and fenced code blocks with syntax
highlighting. Markdown headings become bold, since Telegram has no
headings. Underscore italics are deliberately left alone — filenames
like `barrel_v1.py` are far too common here to treat underscores as
markup. Any real HTML in a reply is escaped, so a message about an
`<html>` file still sends; and if Telegram ever refuses the
formatting anyway, the message is resent as plain text rather than
being lost. Set it to `false` for plain text everywhere.

**Applying changes without a restart.** Send `/reload` to re-read
config.json and rescan bundled/ and skills/ — new or edited skill
files show up immediately, deleted ones disappear, and most config
values (model, num_ctx, max_tool_rounds, vision_model, and the rest
except dashboard_host/dashboard_port) apply live. The reply tells you
exactly what changed and names anything that still needs a restart.
Send `/restart` to restart the whole process in place — it sends a
goodbye first and, on Telegram, acknowledges the update that
triggered it so the restart command itself is never redelivered and
re-triggered on boot.

**Dashboard.** `http://127.0.0.1:8787` on the host machine shows live
runtime info: status/uptime, configured model and context size, what
Ollama actually has loaded (and how much VRAM it's using — a quick
check for CPU spillover), turn/tool/error counters, the last message
and reply, pulse tasks with last-run times, and pending reminders.
Token usage appears at three scopes: this session, the last turn
(including its context size vs `NUM_CTX` and generation speed), and
lifetime/today totals persisted in `token_usage.json` — one compact
entry per day, so it tracks the whole life of the install without
growing meaningfully.
The agent can also report all of this about itself in chat — ask it
"what model are you?" or "how many tokens have you used?" and its
status skill answers from live data instead of guessing.
It auto-refreshes every 5 seconds; `/status.json` returns the same
data for scripting (`curl` it from a health-check if you like). The
port is the `DASHBOARD_PORT` constant.

It binds to **localhost only, on purpose** — the page displays your
private conversation content. To view it from another device, tunnel
it over SSH rather than binding wider:

```bash
ssh -L 8787:127.0.0.1:8787 user@barrel-host   # then browse localhost:8787
```

On both platforms, `agent_log.jsonl` in the project directory is the
detailed record — every raw model reply, tool call, history save, and
reminder. That's where to look when the bot *behaves* oddly;
service logs are for when it *crashes*.

Restart is only needed for changes to the **script**. `identity.md`,
`history.md`, and `pulse.md` are re-read continuously — persona and
schedule edits take effect within seconds, no restart.

Schedules can be cron (`0 15 * * *`), `@reboot`, `@every 30m`, or
`@idle 4h` — the last fires once after that long with no contact from
you, then stays quiet until you speak to your Barrel again. Durations
use `m`, `h`, or `d`.

If a pulse task misbehaves, check `pulse_state.json` for its last-run
timestamp; a brand-new task arms from when it's first seen rather
than back-firing missed runs.

Crash-test recovery once — kill the process (`sudo kill -9 <PID>` /
end task in Task Manager) and confirm it's back within ~10 seconds.

## 9. Known first-iteration limits

The active conversation lives in RAM, so every restart wipes it —
only `history.md` (the long-term fact store), reminders, and pulse
state survive. Persisting the conversation is a natural next-version
item. `agent_log.jsonl`
grows without bound — fine for a beta; add logrotate (or dated files)
later. The DuckDuckGo search backend rate-limits heavy use; the
upgrade path is self-hosted SearXNG. And `getUpdates` polling means
only one running instance — Telegram rejects a second poller with a
409, a handy safeguard against accidentally running it twice.
