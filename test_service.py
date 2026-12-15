"""Focused regression checks for first dispatch, explicit new threads and retry safety."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from service import Server, Service


class FakeNative:
    def __init__(self):
        self.threads = []
        self.tasks = {}
        self.loaded = set()
        self.roots = []
        self.named = []

    def bootstrap_thread(self, root, *, full_access=False):
        self.roots.append(Path(root))
        thread = f"native-{len(self.threads) + 1}"
        self.threads.append(thread)
        return thread

    def now(self):
        return "fake-time"

    def ledger(self, sql, params):
        task, thread, _ = params
        self.tasks[task] = {"status": "completed", "task_id": task, "thread_id": thread}

    def list_sessions(self):
        return [{"thread_id": thread} for thread in self.loaded]

    def find_titled_sessions(self, title, *, exact=False):
        return [row for row in self.named if
                (row["title"] == title if exact else title in row["title"])]

    def recent_thread_replies(self, thread_id):
        return [{"turn_id": thread_id + "-turn", "status": "completed", "latest_reply": "recent"}]

    def dispatch_task(self, thread, prompt):
        task = {"status": "queued", "task_id": f"queued-{len(self.tasks)}", "thread_id": thread}
        self.tasks[task["task_id"]] = task
        return task

    def get_task_result(self, task_id):
        return self.tasks[task_id]


class ProductTest(unittest.TestCase):
    def test_plain_text_delivery_without_keywords(self):
        with TemporaryDirectory() as tmp:
            native = FakeNative()
            app = Service(Path(tmp), native, lambda url: native.loaded.add(url.split("/")[-1]),
                          ego_delivery=True)
            first = app.send("one", "核实当前进度", wait=True)
            again = app.send("one", "核实当前进度", wait=True)
            self.assertEqual(first, again)
            follow = app.send("two", "继续", binding_id=first["binding_id"], wait=True)
            self.assertEqual(first["thread_id"], follow["thread_id"])
            self.assertNotEqual(first["delivery_token"], follow["delivery_token"])
            for task in (first, follow):
                token = task["delivery_token"]
                self.assertIn(token, task["delivery_instruction"])
                self.assertTrue((Path(tmp) / "outbox" / token).is_dir())

    def test_first_followup_retry_and_explicit_new(self):
        with TemporaryDirectory() as tmp:
            project = Path(tmp)
            native = FakeNative()
            opened = []
            def open_thread(url):
                opened.append(url)
                native.loaded.add(url.rsplit("/", 1)[1])

            app = Service(project / "state", native, open_thread)
            first = app.send("1", "first")
            binding = first["binding_id"]
            self.assertEqual(first, app.send("1", "first"))
            self.assertEqual(len(opened), 1)
            self.assertEqual(app.status(binding, first["task_id"])["thread_id"], "native-1")
            self.assertEqual(opened, ["codex://threads/native-1"])
            follow = app.send("2", "follow", binding_id=binding)
            self.assertEqual(follow["thread_id"], "native-1")
            self.assertEqual(follow, app.send("2", "follow", binding_id=binding))
            self.assertEqual(len(opened), 1)
            created = app.send("3", "new", binding_id=binding, new_thread=True)
            self.assertNotEqual(created["task_id"], first["task_id"])
            self.assertEqual(created["thread_id"], "native-2")
            self.assertEqual(len(opened), 2)
            self.assertEqual(len(set(native.roots)), 2)
            self.assertTrue(all(root.parent == project / "state" / "workspaces"
                                and not list(root.iterdir()) for root in native.roots))
            self.assertEqual(app.status(binding, first["task_id"])["thread_id"], "native-1")
            with self.assertRaises(ValueError):
                app.status("other-binding", first["task_id"])

    def test_no_dispatch_if_desktop_cannot_open(self):
        with TemporaryDirectory() as tmp:
            project = Path(tmp)
            native = FakeNative()

            def unavailable(url):
                raise OSError("desktop unavailable")

            app = Service(project / "state", native, unavailable)
            result = app.send("unavailable", "test")
            self.assertEqual(result["status"], "desktop_thread_unavailable")
            self.assertEqual(native.tasks, {})
            self.assertEqual(result, app.send("unavailable", "test", binding_id=result["binding_id"]))
            self.assertEqual(len(native.threads), 1)

    def test_title_handoff_and_ambiguity(self):
        with TemporaryDirectory() as tmp:
            native = FakeNative()
            native.named = [
                {"thread_id": "old-a", "title": "剧一打工仔", "cwd": tmp, "archived": 0},
                {"thread_id": "old-b", "title": "剧一打工仔", "cwd": tmp, "archived": 0},
                {"thread_id": "archived", "title": "老任务", "cwd": tmp, "archived": 1},
            ]
            native.loaded.add("old-b")
            app = Service(Path(tmp) / "state", native)
            self.assertEqual(len(app.find("剧一")["matches"]), 2)
            self.assertEqual(app.send("missing", "do work", title="不存在")["status"], "title_not_found")
            self.assertEqual(app.send("pending", "do work", title="剧一打工仔")["status"], "ambiguous_title")
            self.assertEqual(app.send("archived", "do work", title="老任务")["status"], "archived_thread")
            self.assertEqual(native.tasks, {})
            self.assertEqual(app.read_session("剧一打工仔", "old-b")["turns"][0]["latest_reply"], "recent")
            self.assertEqual(app.read_session("剧一打工仔", "archived")["status"], "title_not_found")
            sent = app.send("pending", "do work", title="剧一打工仔", thread_ref="old-b")
            self.assertEqual(sent["thread_id"], "old-b")
            self.assertEqual(app.send("continue", "continue", binding_id=sent["binding_id"])["thread_id"], "old-b")
            self.assertEqual(native.threads, [])

    def test_mcp_lists_only_product_tools(self):
        tools = Server(None).receive({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        self.assertNotIn("project", tools["result"]["tools"][0]["inputSchema"]["properties"])
        self.assertEqual([item["name"] for item in tools["result"]["tools"]],
                         ["send_to_codex", "find_codex_sessions", "read_codex_session", "codex_task"])


if __name__ == "__main__":
    unittest.main()
