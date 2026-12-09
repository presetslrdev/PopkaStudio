"""Antigravity & Codex live state detector for PopkaStudio's Agent layer (agent.h).

Reads local Antigravity transcript logs (~/.gemini/antigravity/brain/*/.system_generated/logs/transcript.jsonl)
and local Codex rollout session logs (~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl) with zero external
dependencies, mapping live activity to PopkaWatch `agent <mood>` states:
  think | search | speak | done | error | idle | sleep
"""
import json
import os
import time

# Priority when combining Antigravity + Codex states (higher wins)
MOOD_PRIORITY = {
    "sleep": 0,
    "idle": 1,
    "done": 2,
    "speak": 3,
    "think": 4,
    "search": 4,
    "error": 5,
}

SEARCH_HINTS = ("read", "search", "grep", "find", "list", "inspect", "view", "fetch", "web", "browser")


def _tail_jsonl(path, max_bytes=16384):
    """Read the last few JSON objects from a JSONL file without loading the whole file."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
                f.readline()  # discard partial first line
            raw = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    out = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                out.append(obj)
        except json.JSONDecodeError:
            continue
    return out


def _newest_file(paths):
    best_path, best_mt = None, -1.0
    for p in paths:
        try:
            mt = os.path.getmtime(p)
        except OSError:
            continue
        if mt > best_mt:
            best_path, best_mt = p, mt
    return best_path, best_mt


def _is_search_name(name):
    s = str(name or "").lower()
    return any(h in s for h in SEARCH_HINTS)


def probe_antigravity(brain_dir=None, now=None):
    """Inspect the most recently updated Antigravity transcript.jsonl."""
    now = time.time() if now is None else float(now)
    root = brain_dir or os.path.join(os.path.expanduser("~"), ".gemini", "antigravity", "brain")
    if not os.path.isdir(root):
        return {"mood": "sleep", "detail": "not found", "age": None, "mtime": 0.0}
    candidates = []
    try:
        for entry in os.scandir(root):
            if not entry.is_dir():
                continue
            p = os.path.join(entry.path, ".system_generated", "logs", "transcript.jsonl")
            if os.path.isfile(p):
                candidates.append(p)
    except OSError:
        return {"mood": "sleep", "detail": "unreadable", "age": None, "mtime": 0.0}
    path, mt = _newest_file(candidates)
    if not path:
        return {"mood": "sleep", "detail": "no sessions", "age": None, "mtime": 0.0}
    age = max(0.0, now - mt)
    events = _tail_jsonl(path)
    last = events[-1] if events else {}
    ev_type = str(last.get("type") or "").upper()
    ev_status = str(last.get("status") or "").upper()
    tool_calls = last.get("tool_calls") if isinstance(last.get("tool_calls"), list) else []

    if ev_status == "ERROR" and age < 60:
        return {"mood": "error", "detail": "error", "age": round(age, 1), "mtime": mt}

    # Final response with no pending tool calls -> done briefly, then idle/sleep
    is_final_reply = ev_type == "PLANNER_RESPONSE" and ev_status == "DONE" and not tool_calls
    if ev_status == "RUNNING" or (age < 12 and not is_final_reply):
        if tool_calls:
            names = [tc.get("name", "") for tc in tool_calls if isinstance(tc, dict)]
            mood = "search" if any(_is_search_name(n) for n in names) else "think"
            return {"mood": mood, "detail": f"running ({names[-1] or 'tool'})", "age": round(age, 1), "mtime": mt}
        if ev_type == "PLANNER_RESPONSE":
            return {"mood": "speak", "detail": "responding", "age": round(age, 1), "mtime": mt}
        return {"mood": "think", "detail": "working", "age": round(age, 1), "mtime": mt}

    if age < 15:
        return {"mood": "done", "detail": "done", "age": round(age, 1), "mtime": mt}
    if age < 300:
        return {"mood": "idle", "detail": "idle", "age": round(age, 1), "mtime": mt}
    return {"mood": "sleep", "detail": "sleeping", "age": round(age, 1), "mtime": mt}


def probe_codex(codex_dir=None, now=None):
    """Inspect the most recently updated Codex rollout-*.jsonl session."""
    now = time.time() if now is None else float(now)
    root = os.path.join(codex_dir or os.path.join(os.path.expanduser("~"), ".codex"), "sessions")
    if not os.path.isdir(root):
        return {"mood": "sleep", "detail": "not found", "age": None, "mtime": 0.0}

    # Walk newest YYYY/MM/DD subdirectories first to stay fast even with hundreds of sessions
    candidates = []
    try:
        years = sorted((e for e in os.scandir(root) if e.is_dir()), key=lambda e: e.name, reverse=True)[:2]
        for y in years:
            months = sorted((e for e in os.scandir(y.path) if e.is_dir()), key=lambda e: e.name, reverse=True)[:2]
            for m in months:
                days = sorted((e for e in os.scandir(m.path) if e.is_dir()), key=lambda e: e.name, reverse=True)[:3]
                for d in days:
                    for f in os.scandir(d.path):
                        if f.is_file() and f.name.endswith(".jsonl"):
                            candidates.append(f.path)
    except OSError:
        return {"mood": "sleep", "detail": "unreadable", "age": None, "mtime": 0.0}

    path, mt = _newest_file(candidates)
    if not path:
        return {"mood": "sleep", "detail": "no sessions", "age": None, "mtime": 0.0}
    age = max(0.0, now - mt)
    events = _tail_jsonl(path)
    last = events[-1] if events else {}
    payload = last.get("payload") if isinstance(last.get("payload"), dict) else {}
    ptype = str(payload.get("type") or "").lower()
    item = payload.get("item") if isinstance(payload.get("item"), dict) else {}
    itype = str(item.get("type") or "").lower()

    if ptype in ("error", "turn_aborted") and age < 60:
        return {"mood": "error", "detail": ptype, "age": round(age, 1), "mtime": mt}

    if ptype == "task_complete":
        if age < 15:
            return {"mood": "done", "detail": "done", "age": round(age, 1), "mtime": mt}
        if age < 300:
            return {"mood": "idle", "detail": "idle", "age": round(age, 1), "mtime": mt}
        return {"mood": "sleep", "detail": "sleeping", "age": round(age, 1), "mtime": mt}

    if age < 20:
        if ptype in ("function_call", "custom_tool_call"):
            name = payload.get("name", "")
            mood = "search" if _is_search_name(name) else "think"
            return {"mood": mood, "detail": f"tool ({name or 'call'})", "age": round(age, 1), "mtime": mt}
        if ptype in ("agent_message", "message") or itype == "agentmessage":
            return {"mood": "speak", "detail": "responding", "age": round(age, 1), "mtime": mt}
        return {"mood": "think", "detail": "thinking", "age": round(age, 1), "mtime": mt}

    if age < 300:
        return {"mood": "idle", "detail": "idle", "age": round(age, 1), "mtime": mt}
    return {"mood": "sleep", "detail": "sleeping", "age": round(age, 1), "mtime": mt}


def combine_states(ag, cx, source="both"):
    """Pick the winning Agent mood across Antigravity and Codex."""
    src = source if source in ("both", "antigravity", "codex") else "both"
    if src == "antigravity":
        return {"mood": ag["mood"], "active": "antigravity", "detail": f"Antigravity: {ag['detail']}", "antigravity": ag, "codex": cx}
    if src == "codex":
        return {"mood": cx["mood"], "active": "codex", "detail": f"Codex: {cx['detail']}", "antigravity": ag, "codex": cx}
    pa = MOOD_PRIORITY.get(ag["mood"], 0)
    pc = MOOD_PRIORITY.get(cx["mood"], 0)
    if pa > pc or (pa == pc and (ag.get("mtime", 0) >= cx.get("mtime", 0))):
        win, name = ag, "antigravity"
    else:
        win, name = cx, "codex"
    label = "Antigravity" if name == "antigravity" else "Codex"
    return {"mood": win["mood"], "active": name, "detail": f"{label}: {win['detail']}", "antigravity": ag, "codex": cx}


def sample_agents(source="both", brain_dir=None, codex_dir=None, now=None):
    ag = probe_antigravity(brain_dir=brain_dir, now=now)
    cx = probe_codex(codex_dir=codex_dir, now=now)
    return combine_states(ag, cx, source=source)
