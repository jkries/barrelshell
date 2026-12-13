"""Long-term topic summaries from the local turn log (not the raw transcript).

Gather stages a window; only save advances the cursor. Pruning is a separate
human command: it removes summaries, never the source log or the gather cursor.
"""
from collections import Counter
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import re
from secrets import token_hex
from time import monotonic

import barrel_v1 as core
from pulse_tasks import atomic_write, save_json

ARCHIVE_FILE = "archives.md"
STATE_FILE = "archive_state.json"
MAX_GATHER_CHARS = 6000
MAX_GATHER_ITEMS = 150
MAX_LIST_CHARS = 3000
PREVIEW_SECONDS = 300

_ENTRY_START = re.compile(r"^(- \[\d{4}-\d{2}-\d{2}\])(?=\s|$)", re.M)
_PREVIEWS: dict[int, tuple[str, float, bytes, tuple[int, ...]]] = {}
_PRUNE_USAGE = ("Use /archive prune <phrase> to preview matching topic summaries. "
                "Nothing is removed until you use the confirmation command in the preview.")
_COMMAND_USAGE = "Read with /archive recent [N] or /archive search <phrase>. " + _PRUNE_USAGE
_TOOL_USAGE = "use gather, save | summary, recent [N], or search | words"


def _load_state() -> dict:
    try:
        state = json.loads(Path(STATE_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(state, dict):
        raise ValueError("Expected an archive state object")
    return state


def _gather() -> str:
    state = _load_state()
    since = state.get("last_archived_ts", "")
    # Older state tracked only a timestamp; keep its inclusive cutoff until
    # the next successful save, when we can record an exact position.
    since_count = state.get("last_archived_count")
    counts: Counter = Counter()
    items = []
    try:
        with open(core.LOG_FILE, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if (not isinstance(entry, dict) or entry.get("event") != "user_msg"
                        or entry.get("kind") == "pulse"):
                    continue
                ts, text = entry.get("ts"), entry.get("text")
                if not isinstance(ts, str) or not ts or not isinstance(text, str) or not text.strip():
                    continue
                if ts < since or (ts == since and since_count is None):
                    continue
                counts[ts] += 1
                if ts == since and counts[ts] <= since_count:
                    continue
                items.append((ts, counts[ts], text.strip()))
    except FileNotFoundError:
        pass
    except OSError as e:
        return f"(couldn't read the activity log: {e.__class__.__name__})"

    if not items:
        if "pending_ts" in state:
            state.pop("pending_ts")
            state.pop("pending_count", None)
            save_json(STATE_FILE, state)
        return ("(nothing new since the last archive — don't call "
                "<archive>save</archive>, there is nothing to save. "
                "If this is a check-in, reply PULSE_OK.)")

    items.sort(key=lambda item: item[:2])
    kept, chars = [], 0
    for ts, count, text in items[:MAX_GATHER_ITEMS]:
        line = f"[{ts}] {text}"
        cost = len(line) + bool(kept)
        if chars + cost > MAX_GATHER_CHARS:
            if not kept:  # Take a bounded excerpt of an oversized first message.
                kept.append((ts, count, line[:MAX_GATHER_CHARS]))
            break
        kept.append((ts, count, line))
        chars += cost

    state["pending_ts"], state["pending_count"] = kept[-1][:2]
    save_json(STATE_FILE, state)
    body = "\n".join(line for _, _, line in kept)
    note = "\n(more remain — they'll be included next time)" if len(kept) < len(items) else ""
    return (f"{len(kept)} message(s) since the last archive:\n{body}{note}\n\n"
            "Write 1-3 short lines naming the TOPICS covered — not a transcript, "
            "not direct quotes — then commit it with <archive>save | your summary</archive>.")


def _archive_text() -> str:
    try:
        return Path(ARCHIVE_FILE).read_bytes().decode("utf-8")
    except FileNotFoundError:
        return ""


def _split_archive(text: str) -> tuple[str, list[str]]:
    # Keep original bytes (including CRLF and a possible BOM) on rewrite.
    start = 1 if text.startswith("\ufeff") else 0
    starts = [start + m.start() for m in _ENTRY_START.finditer(text[start:])]
    if not starts:
        return text, []
    return text[:starts[0]], [text[a:b] for a, b in zip(starts, starts[1:] + [len(text)])]


def _save(summary: str) -> str:
    summary = summary.strip()
    if not summary:
        return "(nothing to save — use: save | your topic summary)"
    state = _load_state()
    pending = state.pop("pending_ts", None)
    if pending is None:
        return ("(no pending window to save — call <archive>gather</archive> "
                "first, then save what you found)")
    count = state.pop("pending_count", None)
    prior = _archive_text()
    lines = summary.splitlines()
    # Indent continuations so a model-written dated bullet can't start a new entry.
    entry = "\n".join([f"- [{date.today().isoformat()}] {lines[0]}",
                       *("  " + line for line in lines[1:])])
    with open(ARCHIVE_FILE, "a", encoding="utf-8") as f:
        if prior and not prior.endswith("\n") and prior != "\ufeff":
            f.write("\n")
        f.write(entry + "\n")
    state["last_archived_ts"] = pending
    if count is None:  # A pending window made by the older skill.
        state.pop("last_archived_count", None)
    else:
        state["last_archived_count"] = count
    save_json(STATE_FILE, state)
    core.log_event("archive_saved", summary=summary[:300])
    return f"(saved — {len(_split_archive(prior)[1]) + 1} entries now in {ARCHIVE_FILE})"


def _listed(entries: list[str]) -> str:
    # Prefer complete recent entries over beginning halfway through one.
    shown, chars = [], 0
    for entry in reversed(entries):
        item = entry.rstrip()
        cost = len(item) + bool(shown)
        if chars + cost > MAX_LIST_CHARS:
            if not shown:
                return item[:MAX_LIST_CHARS - 15] + "\n… (truncated)"
            break
        shown.append(item)
        chars += cost
    return "\n".join(reversed(shown))


def _recent(n_str: str) -> str:
    try:
        n = max(1, min(int(n_str), 50)) if n_str else 10
    except ValueError:
        n = 10
    _, entries = _split_archive(_archive_text())
    return _listed(entries[-n:]) if entries else "(the archive is empty so far)"


def _search(query: str) -> str:
    if not query:
        return "(use: search | words to look for)"
    _, entries = _split_archive(_archive_text())
    matches = [entry for entry in entries if query.casefold() in entry.casefold()]
    return _listed(matches) if matches else f"(no archive entries mention '{query}')"


def archive_command(arg: str, chat_id: int) -> str:
    """Human-only slash command. Never exposed through the skill handler."""
    verb, _, value = arg.strip().partition(" ")
    verb, value = verb.lower(), value.strip()
    # Share the same lock as tool turns: save cannot race a read or confirmation.
    with core.agent_lock:
        try:
            if verb == "recent":
                return _recent(value)
            if verb == "search":
                return _search(value) if value else "Use /archive search <phrase>."
            if verb == "prune":
                _PREVIEWS.pop(chat_id, None)
                if not value:
                    return _PRUNE_USAGE
                text = _archive_text()
                _, entries = _split_archive(text)
                phrase = value.casefold()
                matches = tuple(i for i, entry in enumerate(entries) if phrase in entry.casefold())
                if not matches:
                    return "No archive entries match that phrase. Nothing was removed."
                preview = "\n\n".join(entries[i].rstrip() for i in matches)
                # Never confirm a list that the human could not see in full.
                if len(preview) > MAX_LIST_CHARS:
                    return ("The matching entries are too long to preview in full. "
                            "Nothing was removed. Try a narrower phrase.")
                code = token_hex(4)
                _PREVIEWS[chat_id] = (code, monotonic() + PREVIEW_SECONDS,
                                      sha256(text.encode("utf-8")).digest(), matches)
                return (f"Preview: {len(matches)} archive entr{'y' if len(matches) == 1 else 'ies'} "
                        f"would be removed. The raw transcript will not change.\n\n{preview}\n\n"
                        f"To remove these entries, send /archive confirm {code} within 5 minutes.")
            if verb == "confirm":
                pending = _PREVIEWS.get(chat_id)
                if not pending or pending[0] != value:
                    return "No matching archive preview in this chat. Nothing was removed. " + _PRUNE_USAGE
                _, deadline, snapshot, matches = _PREVIEWS.pop(chat_id)
                if monotonic() >= deadline:
                    return "That archive preview expired. Nothing was removed; run /archive prune again."
                text = _archive_text()
                if sha256(text.encode("utf-8")).digest() != snapshot:
                    return "The archive changed since the preview. Nothing was removed; run /archive prune again."
                prefix, entries = _split_archive(text)
                removed = set(matches)
                atomic_write(ARCHIVE_FILE, prefix + "".join(e for i, e in enumerate(entries) if i not in removed))
                core.log_event("archive_pruned", chat_id=chat_id, count=len(removed))
                return (f"Removed {len(removed)} archive entr{'y' if len(removed) == 1 else 'ies'}. "
                        "The raw transcript and archive progress were not changed.")
        except (OSError, UnicodeError) as exc:
            return core._failure_reply("archive_command_error", chat_id, exc, "I couldn't finish the archive command.")
    return _COMMAND_USAGE


def archive(arg: str, chat_id: int) -> str:
    verb, _, rest = arg.strip().partition(" ")
    verb, rest = verb.lower(), rest.strip()
    if verb == "gather":
        return _gather()
    if verb == "save":
        return _save(rest.lstrip("|").strip())
    if verb == "recent":
        return _recent(rest)
    if verb == "search":
        return _search(rest.lstrip("|").strip())
    if verb in {"prune", "confirm", "delete", "remove"}:
        return ("(the archive tool cannot delete entries. In 1.01, ask the human "
                "to use /archive prune <phrase> and confirm the preview themselves.)")
    return f"(archive {'needs a command' if not verb else 'command not recognized'} — {_TOOL_USAGE})"


SKILL = {
    "name": "archive",
    "desc": "A long-term log of TOPICS discussed over time (distinct from the <remember> facts). "
            "<archive>gather</archive> returns new conversation; summarize its topics in "
            "1-3 lines, then commit with <archive>save | your summary</archive>. "
            "Read with <archive>recent</archive>, <archive>recent 20</archive>, or "
            "<archive>search | word</archive>. Pruning is not a tool action. In 1.01 the "
            "human can use /archive prune <phrase> and confirm the preview themselves.",
    "handler": archive,
}
