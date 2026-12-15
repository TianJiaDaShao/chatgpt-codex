"""MCP adapter for user-controlled local Codex conversations."""
import argparse
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
import uuid

import scheduler
import delivery
from protocol import Probe, serve_stdio


def string(description):
    return {"type": "string", "description": description, "minLength": 1}


def tool(name, description, properties, required, read_only=False):
    return {
        "name": name, "description": description,
        "inputSchema": {"type": "object", "properties": properties,
                        "required": required, "additionalProperties": False},
        "annotations": {"readOnlyHint": read_only, "destructiveHint": not read_only,
                        "openWorldHint": not read_only, "idempotentHint": True},
    }


HANDLE = string("Opaque binding_id returned by this tool. Never reuse IDs from another ChatGPT conversation.")
REQUEST = string("Unique ID for this user request. Reuse the same ID when retrying that request.")
TITLE = string("Existing Codex conversation title supplied by the user.")
RESULT_WAIT_SECONDS = 6
ACTIVE_TASK_STATUSES = {"queued", "running", "unknown"}

THREAD_REF = string("Internal reference returned by title search; only use it after the user disambiguates by title, directory or time. Never ask the user for an ID.")
TOOLS = [
    tool("send_to_codex", "Send an explicit user task. New threads are standalone; never ask the user to select a project. "
         "If delivery_token is returned, print it verbatim on its own line in your final response and wait for delivery. "
         "Keep the returned binding_id in this conversation. Set new_thread only when explicitly requested. "
         "When the user names an existing conversation, pass title. Never create a new thread as a fallback "
         "for an unmatched or ambiguous title. A successful title handoff rebinds this ChatGPT conversation. "
         "The service creates and opens the thread automatically. If the result is available, use it and continue the user’s task. "
         "If the task is queued, running, or unknown with a task_id, call codex_task with the returned IDs before replying "
         "whenever the user needs its result or a later step depends on it. Report desktop_thread_unavailable or "
         "creation_unconfirmed as failure to submit; never silently retry with a new request_id.",
         {"request_id": REQUEST, "prompt": string("The actual user-authorized Codex task"),
          "binding_id": HANDLE, "new_thread": {"type": "boolean"}, "title": TITLE,
          "thread_ref": THREAD_REF}, ["request_id", "prompt"]),
    tool("find_codex_sessions", "Search local Codex conversations by title. When several match, ask the user "
         "to choose by title, folder or activity time; never ask for a Thread ID.",
         {"title": TITLE}, ["title"], True),
    tool("read_codex_session", "Read up to three recent replies and turn statuses in an existing local "
         "Codex conversation. For progress queries use this read-only tool, never dispatch a new task. "
         "If a title is ambiguous, use its returned candidates to ask the user which conversation they mean.",
         {"title": TITLE, "thread_ref": THREAD_REF}, ["title"], True),
    tool("codex_task", "Look up the status and result of the Task ID from this conversation. "
         "Waits briefly while Codex is working. Use the returned result to continue any requested next steps. "
         "If still queued or running and the user needs the result, check again while this turn is active. "
         "If the task needs user action, the status is unknown, or it was interrupted, report that; never silently resubmit.",
         {"binding_id": HANDLE, "task_id": string("Task ID returned by send_to_codex")},
         ["binding_id", "task_id"], True),
]


class Service:
    def __init__(self, state, native=scheduler, opener=None, *, new_thread_full_access=False, ego_delivery=False):
        self.state = state
        self.native = native
        self.ego_delivery = ego_delivery
        self.new_thread_full_access = new_thread_full_access
        self.opener = opener or (lambda url: subprocess.run(["/usr/bin/open", url],
                                                             check=True, timeout=10))
        self.state.mkdir(mode=0o700, parents=True, exist_ok=True)

    @contextmanager
    def write(self):
        with closing(sqlite3.connect(self.state / "bindings.sqlite", timeout=30)) as db, db:
            db.row_factory = sqlite3.Row
            db.executescript("""
                CREATE TABLE IF NOT EXISTS bindings (
                    id TEXT PRIMARY KEY, project TEXT NOT NULL, thread TEXT, pending TEXT
                );
                CREATE TABLE IF NOT EXISTS requests (
                    id TEXT PRIMARY KEY, binding TEXT NOT NULL, task TEXT, result TEXT NOT NULL
                );
            """)
            db.execute("BEGIN IMMEDIATE")
            yield db

    def refresh(self, db, row):
        if not row["pending"]:
            return row
        marker = "[codex-task:" + row["pending"] + "] "
        candidates = self.native.read("state_5.sqlite", """
            SELECT id,cwd,COALESCE(NULLIF(first_user_message,''), preview) AS initial
            FROM threads WHERE archived=0 AND attached_thread_parent_id IS NULL
            AND (instr(first_user_message,?)=1 OR instr(preview,?)=1)
            """, (marker, marker))
        matches = [c for c in candidates if str(Path(c["cwd"]).resolve()) == row["project"]]
        if len(matches) > 1:
            raise ValueError("检测到多个相同的首次任务草稿。请先在桌面处理重复的测试线程。")
        if not matches:
            return row
        task = row["pending"]
        thread = matches[0]["id"]
        self.native.ledger(
            "INSERT OR IGNORE INTO tasks VALUES (?, ?, ?, 'accepted', NULL, NULL)",
            (task, thread, self.native.now()))
        db.execute("UPDATE bindings SET thread=?, pending=NULL WHERE id=?", (thread, row["id"]))
        return db.execute("SELECT * FROM bindings WHERE id=?", (row["id"],)).fetchone()

    def save_request(self, db, request_id, result):
        db.execute("UPDATE requests SET task=?,result=? WHERE id=?",
                   (result.get("task_id"), json.dumps(result), request_id))

    def attach(self, thread):
        if thread in {item["thread_id"] for item in self.native.list_sessions()}:
            return True
        try:
            self.opener("codex://threads/" + thread)
        except (OSError, subprocess.SubprocessError):
            return False
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if thread in {item["thread_id"] for item in self.native.list_sessions()}:
                return True
            time.sleep(0.5)
        return False

    def find(self, title):
        rows = self.native.find_titled_sessions(title)
        return {"status": "found" if rows else "not_found", "matches": rows[:20],
                "has_more": len(rows) > 20}

    def resolve_title(self, title, thread_ref=None):
        rows = self.native.find_titled_sessions(title, exact=True)
        if thread_ref:
            rows = [row for row in rows if row["thread_id"] == thread_ref]
        if len(rows) != 1:
            return None, {"status": "ambiguous_title" if rows else "title_not_found",
                          "matches": rows[:20], "has_more": len(rows) > 20}
        return rows[0], None

    def read_session(self, title, thread_ref=None):
        row, issue = self.resolve_title(title, thread_ref)
        if issue:
            return issue
        turns = self.native.recent_thread_replies(row["thread_id"])
        return {"status": "found" if turns else "history_unavailable",
                "session": row, "turns": turns}

    def send(self, request_id, prompt, new_thread=False, binding_id=None, title=None, thread_ref=None, *, wait=False):
        if not prompt.strip() or len(prompt.encode()) > 7000:
            raise ValueError("指令需为非空且不超过 7000 个 UTF-8 字节。")
        with self.write() as db:
            old = db.execute("SELECT * FROM requests WHERE id=?", (request_id,)).fetchone()
            if old:
                if binding_id and binding_id != old["binding"]:
                    raise ValueError("此 request_id 已属于另一条对话。")
                return json.loads(old["result"])
            row = None
            if binding_id:
                row = db.execute("SELECT * FROM bindings WHERE id=?", (binding_id,)).fetchone()
                if not row:
                    raise ValueError("找不到对话绑定。请从本对话之前的工具结果恢复 binding_id。")
                if row["pending"]:
                    row = self.refresh(db, row)
                creating = db.execute("""SELECT 1 FROM requests WHERE binding=?
                    AND json_extract(result,'$.status')='provisioning_thread' LIMIT 1""",
                    (binding_id,)).fetchone()
                if creating:
                    return {"status": "provisioning_thread", "binding_id": binding_id}
            if (title and new_thread) or (thread_ref and not title):
                raise ValueError("指定已有标题与新建线程不能同时使用。")
            target = None
            if title:
                target, issue = self.resolve_title(title, thread_ref)
                if issue:
                    return issue
                if target["archived"]:
                    return {"status": "archived_thread", "session": target}
            create = not target and (not row or new_thread or not row["thread"])
            binding_id = binding_id or str(uuid.uuid4())
            # Keep the historical project column as the bootstrap cwd for existing ledgers.
            if target:
                thread, root = target["thread_id"], target["cwd"]
                db.execute("""INSERT INTO bindings VALUES (?,?,?,NULL)
                    ON CONFLICT(id) DO UPDATE SET project=excluded.project,
                    thread=excluded.thread,pending=NULL""", (binding_id, root, thread))
            else:
                root = str(self.state / "workspaces" / str(uuid.uuid4())) if create else row["project"]
                if not row:
                    db.execute("INSERT INTO bindings VALUES (?,?,NULL,NULL)", (binding_id, root))
                thread = None if create else row["thread"]
            result = {"status": "provisioning_thread" if create else "submission_unknown",
                      "binding_id": binding_id}
            db.execute("INSERT INTO requests VALUES (?,?,NULL,?)",
                       (request_id, binding_id, json.dumps(result)))
        if create:
            try:
                Path(root).mkdir(mode=0o700, parents=True)
                thread = self.native.bootstrap_thread(root, full_access=self.new_thread_full_access)
            except (RuntimeError, OSError, subprocess.SubprocessError):
                result["status"] = "creation_unconfirmed"
                with self.write() as db:
                    self.save_request(db, request_id, result)
                return result
            with self.write() as db:
                db.execute("UPDATE bindings SET thread=?,project=?,pending=NULL WHERE id=?",
                           (thread, root, binding_id))
                result.update(status="submission_unknown", thread_id=thread)
                self.save_request(db, request_id, result)
        result.update(thread_id=thread, desktop_url="codex://threads/" + thread)
        if not self.attach(thread):
            result["status"] = "desktop_thread_unavailable"
        else:
            if self.ego_delivery:
                result["delivery_token"], prompt = delivery.prepare(self.state, prompt)
                delivery.receipt(result)
            task = self.native.dispatch_task(thread, prompt)
            result.update(status=task["status"], task_id=task["task_id"], queue_id=task.get("queue_id"))
        with self.write() as db:
            self.save_request(db, request_id, result)
        if wait and not result.get("delivery_token") and result.get("task_id") and result["status"] in ACTIVE_TASK_STATUSES | {"completed"}:
            observed = self.wait_for_result(result["task_id"])
            result["status"] = observed["status"]
            if observed["status"] not in ACTIVE_TASK_STATUSES:
                result["result"] = observed.get("result")
        return result

    def wait_for_result(self, task_id):
        deadline = time.monotonic() + RESULT_WAIT_SECONDS
        data = self.native.get_task_result(task_id)
        while data["status"] in ACTIVE_TASK_STATUSES:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(0.5, remaining))
            data = self.native.get_task_result(task_id)
        return data

    def status(self, binding_id, task_id, *, wait=False):
        with self.write() as db:
            owned = db.execute("SELECT 1 FROM requests WHERE binding=? AND task=?",
                               (binding_id, task_id)).fetchone()
            if not owned:
                raise ValueError("此任务不属于当前对话绑定。")
            row = db.execute("SELECT * FROM bindings WHERE id=?", (binding_id,)).fetchone()
            row = self.refresh(db, row)
            if row["pending"] == task_id:
                return {"status": "awaiting_desktop_send", "task_id": task_id}
        data = self.wait_for_result(task_id) if wait else self.native.get_task_result(task_id)
        return {key: data.get(key) for key in ("task_id", "thread_id", "turn_id", "status", "result")}


class Server(Probe):
    def __init__(self, service):
        super().__init__(None, "stdio")
        self.service = service

    def receive(self, request):
        if not isinstance(request, dict) or request.get("jsonrpc") != "2.0" or "id" not in request:
            return super().receive(request)
        method = request.get("method")
        if method not in ("tools/list", "tools/call"):
            return super().receive(request)
        envelope = {"jsonrpc": "2.0", "id": request["id"]}
        if method == "tools/list":
            return {**envelope, "result": {"tools": TOOLS}}
        try:
            params = request["params"]
            item = next(t for t in TOOLS if t["name"] == params["name"])
            args = params.get("arguments", {})
            schema = item["inputSchema"]
            if not isinstance(args, dict) or set(args) - set(schema["properties"]) or set(schema["required"]) - set(args):
                raise ValueError("工具参数无效。")
            for key, value in args.items():
                expected = schema["properties"][key]["type"]
                if (expected == "string" and (not isinstance(value, str) or not value.strip())) or (expected == "boolean" and type(value) is not bool):
                    raise ValueError(f"参数 {key} 格式无效。")
            handler = getattr(self.service, {"send_to_codex": "send", "codex_task": "status",
                              "find_codex_sessions": "find", "read_codex_session": "read_session"}[params["name"]])
            result = handler(**args, wait=True) if params["name"] in {"codex_task", "send_to_codex"} else handler(**args)
            content = {"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}
        except (StopIteration, KeyError, TypeError, ValueError) as error:
            content = {"isError": True, "content": [{"type": "text", "text": str(error) or "工具参数无效。"}]}
        except (OSError, RuntimeError, sqlite3.Error):
            content = {"isError": True, "content": [{"type": "text", "text": "本机 Codex 当前不可用。"}]}
        return {**envelope, "result": content}


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True, type=Path)
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    state = Path(config.get("state_dir", str(Path.home() / ".local/share/chatgpt-codex"))).expanduser().resolve()
    if state == scheduler.CODEX_HOME or scheduler.CODEX_HOME in state.parents:
        sys.exit("State directory must be outside the official Codex home.")
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    scheduler.LEDGER = state / "tasks.sqlite3"
    full_access = config.get("new_thread_full_access", False)
    if type(full_access) is not bool:
        sys.exit("new_thread_full_access must be a boolean.")
    serve_stdio(Server(Service(state, new_thread_full_access=full_access,
                               ego_delivery=config.get("ego_delivery") is True)))
