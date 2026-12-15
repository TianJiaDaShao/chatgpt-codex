"""One-shot delivery of explicitly requested exports via a logged-in Ego browser."""
import base64
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
import subprocess
import tempfile
import time
import uuid

import scheduler


def prepare(state, prompt):
    token = "CX" + uuid.uuid4().hex
    folder = state / "outbox" / token
    folder.mkdir(mode=0o700, parents=True)
    instruction = (
        f"\n[回传] 将用户要求交付的附件副本放入 {folder} 。仅放本任务明确要求分享的文件，"
        "最多四个，合计不超过 20 MiB，支持 PNG、JPEG、WebP、PDF、DOCX、XLSX、PPTX、TXT、CSV。"
        "最终回复写给用户，简洁总结，不包含内部路径。不要自行发送。"
    )
    return token, prompt + instruction


def receipt(result):
    if result.get("delivery_token"):
        result["delivery_instruction"] = (
            "请立即在你的最终回复中单独一行原样显示以下回执码，供本机定位本对话，"
            "不要加格式或调用更多工具。完成后会尝试通过浏览器回传。\n" + result["delivery_token"]
        )
    return result


def stage(folder, temp):
    files = []
    remaining = 20 * 1024 * 1024
    if folder.is_symlink() or folder.parent.is_symlink():
        raise ValueError("unsafe directory")
    for path in sorted(folder.iterdir()):
        if path.name == ".DS_Store":
            continue
        if len(files) >= 4 or path.suffix.lower() not in {
            ".png", ".jpg", ".jpeg", ".webp", ".pdf", ".docx", ".xlsx", ".pptx", ".txt", ".csv"
        }:
            raise ValueError("unsupported export")
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
                raise ValueError("unsafe export")
            data = source.read(remaining + 1)
        remaining -= len(data)
        if not data or remaining < 0:
            raise ValueError("invalid size")
        dest = temp / path.name
        dest.write_bytes(data)
        files.append(str(dest))
    return files


def browser_status(proc):
    # Ego may route console.log to stderr when reading a script from stdin.
    statuses = {line.strip() for output in (proc.stdout, proc.stderr)
                for line in output.splitlines()
                if line.strip() in {"sent", "retry", "blocked", "uncertain"}}
    if proc.returncode or len(statuses) != 1:
        return "uncertain"
    return statuses.pop()


def run(state, ego):
    scheduler.LEDGER = state / "tasks.sqlite3"
    bindings = state / "bindings.sqlite"
    if not bindings.exists():
        return
    with sqlite3.connect(bindings, timeout=10) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='requests'").fetchone():
            return
        db.execute("""CREATE TABLE IF NOT EXISTS deliveries(
            task TEXT PRIMARY KEY, status TEXT, updated INTEGER, attempts INTEGER)""")
        rows = db.execute("""SELECT r.task, json_extract(r.result,'$.delivery_token')
            FROM requests r LEFT JOIN deliveries d ON d.task=r.task
            WHERE r.task IS NOT NULL AND json_extract(r.result,'$.delivery_token') IS NOT NULL
            AND (d.task IS NULL OR (d.status='retry' AND d.attempts<20
            AND d.updated < strftime('%s','now')-45))""").fetchall()
        for task, token in rows:
            if not re.fullmatch(r"CX[a-f0-9]{32}", token):
                continue
            data = scheduler.get_task_result(task)
            result = data.get("result") or {}
            if data["status"] != "completed" or result.get("attribution") != "single_task_turn":
                continue
            reply = result.get("final_reply")
            if not reply:
                continue
            now = int(time.time())
            changed = db.execute("""INSERT INTO deliveries VALUES (?, 'sending', ?, 1)
                ON CONFLICT(task) DO UPDATE SET status='sending',updated=excluded.updated,
                attempts=attempts+1 WHERE status='retry' AND updated < excluded.updated-45""",
                (task, now)).rowcount
            db.commit()
            if not changed:
                continue
            status = "uncertain"
            try:
                with tempfile.TemporaryDirectory() as tmp:
                    files = stage(state / "outbox" / token, Path(tmp))
                    payload = {"token": token, "files": files, "reply": reply[:12000]}
                    encoded = base64.b64encode(json.dumps(payload).encode()).decode()
                    script = Path(__file__).with_name("deliver.js").read_text()
                    proc = subprocess.run([ego, "nodejs"], text=True, capture_output=True,
                                          input=script.replace("__PAYLOAD__", encoded), timeout=480)
                    status = browser_status(proc)
                    if status != "sent":
                        error = re.search(r"\[error\] (\w+)", proc.stderr)
                        reason = error.group(1) if error else "unconfirmed"
                        phase = re.search(r"(?m)^delivery_phase=([a-z_]+)$", proc.stdout + "\n" + proc.stderr)
                        step = phase.group(1) if phase else "startup"
                        print(f"delivery {task} {status} {step} {reason}", file=sys.stderr)
            except (ValueError, OSError):
                status = "blocked"
            except subprocess.TimeoutExpired:
                status = "uncertain"
            db.execute("UPDATE deliveries SET status=?, updated=? WHERE task=?",
                       (status, int(time.time()), task))
            db.commit()


if __name__ == "__main__":
    os.umask(0o077)
    root = Path(__file__).resolve().parent
    config = json.loads((root / "config.json").read_text())
    if config.get("ego_delivery") is True:
        run(Path(config["state_dir"]), str(Path.home() / ".local/bin/ego-browser"))
