"""Local scheduler CLI backed by the desktop Codex queue and read-only observations."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import uuid


BINARY = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
CHATGPT = "/Applications/ChatGPT.app/Contents/MacOS/ChatGPT"
CODEX_HOME = Path.home() / ".codex"
LEDGER = Path(__file__).resolve().parent / "tasks.sqlite3"


def now():
    return datetime.now(timezone.utc).isoformat()


def read(db, sql, params=()):
    uri = (CODEX_HOME / db).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute(sql, params)]


def find_titled_sessions(title, *, exact=False):
    """Only enumerate account-tagged local top-level conversations for the active account."""
    try:
        account = (json.loads((CODEX_HOME / "auth.json").read_text()).get("tokens") or {}).get("account_id")
    except (OSError, ValueError):
        account = None
    if not isinstance(account, str) or not account:
        raise RuntimeError("无法确认当前 Codex 登录账号。")
    compare = "display_title = ? COLLATE NOCASE" if exact else "instr(lower(display_title), lower(?)) > 0"
    return read("state_5.sqlite", f"""
        WITH named AS (
            SELECT id AS thread_id, COALESCE(NULLIF(trim(name),''),trim(title)) AS display_title,
                   cwd, updated_at, archived
            FROM threads
            WHERE creator_account_id=? AND attached_thread_parent_id IS NULL
              AND (agent_role IS NULL OR agent_role='')
        )
        SELECT thread_id, display_title AS title, cwd, updated_at, archived
        FROM named
        WHERE {compare}
        ORDER BY archived, updated_at DESC, thread_id
        LIMIT 21
    """, (account, title.strip()))


def recent_thread_replies(thread_id):
    turns = read("thread_history_1.sqlite", """
        SELECT turn_id, status, started_at, completed_at, final_agent_item_id
        FROM thread_turns WHERE thread_id=? ORDER BY rollout_ordinal DESC LIMIT 3
    """, (thread_id,))
    for turn in turns:
        replies = read("thread_history_1.sqlite", """
            SELECT item_id, item_json FROM thread_items
            WHERE thread_id=? AND turn_id=? AND item_type='agentMessage'
            ORDER BY rollout_ordinal DESC LIMIT 8
        """, (thread_id, turn["turn_id"]))
        final_id = turn.pop("final_agent_item_id")
        items = [(row["item_id"], json.loads(row["item_json"])) for row in replies]
        final = next((item for item_id, item in items
                      if item_id == final_id or item.get("phase") == "final_answer"), None)
        item = final or (items[0][1] if items else {})
        turn["latest_reply"] = str(item.get("text") or "")[:6000] or None
        turn["reply_kind"] = "final" if final else "progress" if items else None
    return turns


def desktop_writers():
    output = subprocess.check_output(["ps", "-axo", "pid=,ppid=,command="], text=True)
    processes = {}
    for line in output.splitlines():
        pid, parent, cmd = line.strip().split(None, 2)
        processes[int(pid)] = (int(parent), cmd)
    desktop_pids = {pid for pid, (_, cmd) in processes.items()
                    if cmd == CHATGPT or cmd.startswith(CHATGPT + " ")}
    server_pids = []
    for pid, (parent, cmd) in processes.items():
        if not cmd.startswith(BINARY + " ") or " app-server" not in cmd[len(BINARY):]:
            continue
        ancestors = set()
        while parent in processes and parent not in ancestors:
            ancestors.add(parent)
            parent = processes[parent][0]
        if desktop_pids & ancestors:
            server_pids.append(pid)
    if not server_pids:
        return set()
    observed = subprocess.run(
        ["lsof", "-nP", "-a", "-p", ",".join(map(str, server_pids)), "-Fn"],
        text=True, capture_output=True)
    if observed.returncode and observed.stderr:
        raise RuntimeError("lsof failed: " + observed.stderr.strip())
    pattern = re.compile(r"/thread-writer-locks/([0-9a-f-]{36})\.lock$")
    return {match[1] for line in observed.stdout.splitlines()
            if line.startswith("n") for match in [pattern.search(line)] if match}


def list_sessions():
    known = desktop_writers()
    if not known:
        return []
    placeholders = ", ".join("?" for _ in known)
    sessions = read("state_5.sqlite", f"""
        SELECT t.id AS thread_id, COALESCE(NULLIF(t.name,''), NULLIF(t.title,'')) AS title,
               t.cwd, t.project_id, p.name AS project_name,
               (SELECT json_group_array(path) FROM
                (SELECT r.path FROM project_roots AS r
                 WHERE r.project_id = t.project_id ORDER BY r.position)) AS roots
        FROM threads AS t LEFT JOIN projects AS p ON p.id = t.project_id
        WHERE t.id IN ({placeholders}) AND t.archived = 0
            AND t.attached_thread_parent_id IS NULL
        ORDER BY t.recency_at_ms DESC, t.id
    """, tuple(sorted(known)))
    for entry in sessions:
        entry["project_roots"] = json.loads(entry.pop("roots"))
        entry["project_path"] = (entry["project_roots"] or [entry["cwd"]])[0]
        entry["project_path_source"] = "registered_project" if entry["project_roots"] else "thread_cwd"
        entry["desktop_loaded"] = True
        entry["observed_at"] = now()
    return sessions


def ledger(sql, params=(), *, query=False):
    with closing(sqlite3.connect(LEDGER)) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("""CREATE TABLE IF NOT EXISTS tasks (
            id TEXT PRIMARY KEY, thread_id TEXT NOT NULL, created_at TEXT NOT NULL,
            submission TEXT NOT NULL, queue_id TEXT, detail TEXT
        )""")
        cursor = conn.execute(sql, params)
        return dict(row) if query and (row := cursor.fetchone()) else None


def bootstrap_thread(cwd, *, full_access=False):
    """Create a persistent thread with a fixed readiness turn, never the user task."""
    label = uuid.uuid4().hex[:6]
    prompt = (f"ChatGPT 派发会话 {label}。这是初始化标记。"
              "只回复 CODEX_THREAD_READY，不要调用工具、读取或更改文件。")
    argv = [BINARY, "-C", cwd]
    if full_access:
        argv.extend(["-c", 'approval_policy="never"', "-s", "danger-full-access"])
    argv.extend(["exec", "--skip-git-repo-check", "--json", prompt])
    result = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, timeout=45)
    events = []
    for line in result.stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    ids = [event.get("thread_id") for event in events if event.get("type") == "thread.started"]
    complete = any(event.get("type") == "turn.completed" for event in events)
    if (result.returncode or not complete or len(ids) != 1 or not isinstance(ids[0], str)
            or not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", ids[0])):
        raise RuntimeError("Codex 未确认初始化线程成功。")
    return ids[0]


def dispatch_task(thread_id, prompt):
    target = next((item for item in list_sessions() if item["thread_id"] == thread_id), None)
    if target is None:
        raise ValueError("Thread is not an observed unarchived desktop-loaded session")
    if not prompt.strip():
        raise ValueError("Task prompt is empty")
    task_id = str(uuid.uuid4())
    marker = f"[codex-task:{task_id}]"
    ledger("INSERT INTO tasks VALUES (?, ?, ?, 'submission_unknown', NULL, NULL)",
           (task_id, thread_id, now()))
    argv = [BINARY, "queue", "-C", target["cwd"], "--thread", thread_id,
            "--message", f"{marker} {prompt}"]
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as error:
        ledger("UPDATE tasks SET detail=? WHERE id=?", (str(error), task_id))
    else:
        match = re.search(r"Queued message ([0-9a-f-]+)", result.stdout)
        detail = (result.stderr or result.stdout).strip()
        state = ("accepted" if match and result.returncode == 0 else
                 "rejected" if result.returncode != 0 else "submission_unknown")
        ledger("UPDATE tasks SET submission=?, queue_id=?, detail=? WHERE id=?",
               (state, match[1] if match else None, detail, task_id))
    try:
        return get_task_status(task_id)
    except sqlite3.Error as error:
        receipt = ledger("SELECT * FROM tasks WHERE id=?", (task_id,), query=True)
        return {**receipt, "task_id": task_id, "status": "unknown",
                "observed_at": now(), "observation_error": str(error), "turn_id": None}


def input_text(item):
    return " ".join(part.get("text", "") for part in item.get("content", [])
                    if part.get("type") == "text")


def observe(task_id):
    record = ledger("SELECT * FROM tasks WHERE id=?", (task_id,), query=True)
    if record is None:
        raise ValueError("Unknown task ID")
    thread_id = record["thread_id"]
    marker = f"[codex-task:{task_id}] "
    queued = read("queue_1.sqlite", """
        SELECT id, queue_order FROM queued_items
        WHERE thread_id=? AND (id=? OR instr(payload_json, ?) > 0)
    """, (thread_id, record["queue_id"], marker))
    hits = read("thread_history_1.sqlite", """
        SELECT i.item_id, i.item_json, i.turn_id, t.status, t.error_json,
               t.started_at, t.completed_at, t.final_agent_item_id
        FROM thread_items AS i JOIN thread_turns AS t
          ON t.thread_id=i.thread_id AND t.turn_id=i.turn_id
        WHERE i.thread_id=? AND i.item_type='userMessage' AND instr(i.item_json,?)>0
        ORDER BY i.rollout_ordinal
    """, (thread_id, marker))
    hits = [turn for turn in hits if input_text(json.loads(turn["item_json"])).startswith(marker)]
    state = ("queued" if queued else "dispatch_failed" if record["submission"] == "rejected"
             else "unknown")
    turn = None
    if len(hits) == 1:
        turn = hits[0]
        state = {"inProgress": "running", "completed": "completed",
                 "failed": "failed", "interrupted": "interrupted"}.get(turn["status"], "unknown")
    elif hits:
        state = "ambiguous"
    data = {**record, "task_id": task_id, "status": state, "observed_at": now(),
            "turn_id": turn["turn_id"] if turn else None,
            "duplicate_matches": len(hits) if len(hits) > 1 else 0}
    if queued and not turn:
        latest = read("thread_history_1.sqlite", """
            SELECT turn_id, status FROM thread_turns WHERE thread_id=?
            ORDER BY rollout_ordinal DESC LIMIT 1
        """, (thread_id,))
        if latest:
            data["last_observed_turn"] = latest[0]
    return data, turn


def get_task_status(task_id):
    data, turn = observe(task_id)
    if turn:
        items = read("thread_history_1.sqlite", """
            SELECT item_type, json_extract(item_json, '$.status') AS status
            FROM thread_items WHERE thread_id=? AND turn_id=?
              AND item_type IN ('commandExecution', 'userMessage')
            ORDER BY rollout_ordinal
        """, (data["thread_id"], turn["turn_id"]))
        data["command_statuses"] = [row["status"] for row in items
                                    if row["item_type"] == "commandExecution"]
        data["user_message_count"] = sum(row["item_type"] == "userMessage" for row in items)
    return data


def get_task_result(task_id):
    data, turn = observe(task_id)
    if not turn:
        return {**data, "result": None}
    rows = read("thread_history_1.sqlite", """
        SELECT item_json FROM thread_items WHERE thread_id=? AND turn_id=? ORDER BY rollout_ordinal
    """, (data["thread_id"], turn["turn_id"]))
    items = [json.loads(row["item_json"]) for row in rows]
    messages = [item for item in items if item["type"] == "userMessage"]
    final = next((item["text"] for item in reversed(items)
                  if item["type"] == "agentMessage"
                  and (item["id"] == turn["final_agent_item_id"]
                       or item.get("phase") == "final_answer")), None)
    final_state = data["status"] in {"completed", "failed", "interrupted"}
    shared = len(messages) > 1
    return {**data, "result": {
        "attribution": "shared_turn" if shared else "single_task_turn",
        "final_reply": final if final_state and not shared else None,
        "turn_final_reply": final if final_state else None,
        "error": json.loads(turn["error_json"]) if turn["error_json"] else None,
        "command_results": [{key: item.get(key) for key in
                             ("id", "status", "command", "exitCode", "aggregatedOutput")}
                            for item in items if item["type"] == "commandExecution"],
        "user_message_ids": [item["id"] for item in messages],
        "started_at": turn["started_at"], "completed_at": turn["completed_at"],
    }}


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("list_sessions")
    dispatch = commands.add_parser("dispatch_task")
    dispatch.add_argument("thread_id")
    dispatch.add_argument("prompt")
    for action in ("get_task_status", "get_task_result"):
        commands.add_parser(action).add_argument("task_id")
    args = parser.parse_args()
    try:
        if args.action == "list_sessions":
            result = list_sessions()
        elif args.action == "dispatch_task":
            result = dispatch_task(args.thread_id, args.prompt)
        elif args.action == "get_task_status":
            result = get_task_status(args.task_id)
        else:
            result = get_task_result(args.task_id)
    except (ValueError, RuntimeError, OSError, sqlite3.Error) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
