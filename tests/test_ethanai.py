import hashlib
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from ethanai.agent import propose, validate_proposal
from ethanai.core import Store, context_messages
from ethanai.services import Cancelled, Ollama, allocated_bytes, credential, download_size, storage, version_tuple
from ethanai.ui import MainWindow
from ethanai.widgets import TerminalSession, atomic_write, markdown_html, secure_file


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def handle(self):
        try:
            super().handle()
        except (ConnectionResetError, ConnectionAbortedError):
            # Stop and terminal stream markers can close the client immediately.
            pass

    def response(self, data):
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.response({"models": [{"name": "gemma3:1b"}, {"name": "qwen3:4b"}]})

    def do_DELETE(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.response({"deleted": payload["model"]})

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/pull":
            events = [{"status": "pulling", "digest": "test", "total": 100, "completed": 35},
                      {"status": "success"}]
        elif payload.get("tools"):
            self.response({"message": {"tool_calls": [{"function": {"name": "propose_project_edits",
                           "arguments": {"summary": "Review", "checklist": ["Check"], "edits": []}}}]}, "done": True})
            return
        elif payload.get("stream") is False:
            content = "" if payload.get("model") == "silent" else "Recovered reply"
            self.response({"message": {"content": content}, "done": True, "eval_count": 2})
            return
        elif payload.get("model") in {"recover", "silent"}:
            events = [{"message": {"thinking": "Thinking"}, "done": True, "done_reason": "length"}]
        elif payload.get("messages", [{}])[-1].get("content") == "Fixture: no reply":
            events = [{"error": "model requires more system memory"}]
        else:
            events = [{"message": {"content": "Working "}},
                      {"message": {"content": "now"}, "done": True, "eval_count": 2, "prompt_eval_count": 5}]
        self.send_response(200)
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        try:
            for event in events:
                body = json.dumps(event).encode() + b"\n"
                self.wfile.write(f"{len(body):x}\r\n".encode() + body + b"\r\n")
                self.wfile.flush()
                if payload.get("model") == "slow":
                    time.sleep(2)
            self.wfile.write(b"0\r\n\r\n")
        except OSError:
            pass


class Services(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.client = Ollama(f"http://127.0.0.1:{cls.server.server_port}")

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def test_stream_stats_and_model_switch(self):
        models = self.client.json("GET", "/api/tags")["models"]
        for model in models:
            events = []
            result = self.client.stream("/api/chat", {"model": model["name"]}, threading.Event(), events.append)
            self.assertEqual("".join(event["message"]["content"] for event in events), "Working now")
            self.assertEqual(result["prompt_eval_count"], 5)

    def test_empty_stream_recovers_or_reports_no_reply(self):
        events = []
        result, answer = self.client.chat({"model": "recover", "stream": True}, threading.Event(), events.append)
        self.assertEqual(answer, "Recovered reply")
        self.assertEqual(result["eval_count"], 2)
        self.assertIn({"retrying": True}, events)
        with self.assertRaisesRegex(ValueError, "finished without reply text"):
            self.client.chat({"model": "silent", "stream": True}, threading.Event(), lambda _: None)

    def test_installed_model_resolves_default_tag_and_surfaces_missing_model(self):
        self.assertEqual(self.client.installed_model("library/QWEN3:4B"), "qwen3:4b")
        with self.assertRaisesRegex(ValueError, "not installed"):
            self.client.installed_model("dolphin3")

    def test_cancel_blocking_stream(self):
        stop = threading.Event()
        timer = threading.Timer(.2, stop.set)
        timer.start()
        start = time.monotonic()
        try:
            with self.assertRaises(Cancelled):
                self.client.stream("/api/chat", {"model": "slow"}, stop, lambda _: None)
            self.assertLess(time.monotonic() - start, 1.7)
        finally:
            timer.cancel()

    def test_pull_and_delete_contract(self):
        seen = []
        self.client.stream("/api/pull", {"model": "gemma3:1b"}, threading.Event(), seen.append)
        self.assertEqual(seen[0]["completed"], 35)
        self.assertEqual(self.client.json("DELETE", "/api/delete", {"model": "gemma3:1b"}),
                         {"deleted": "gemma3:1b"})

    def test_native_proposal_and_validation(self):
        result, _ = propose(self.client, {"model": "qwen3:4b"}, 3, threading.Event(), lambda _: None)
        self.assertEqual(result["checklist"], ["Check"])
        with self.assertRaises(ValueError):
            validate_proposal({"summary": "x", "checklist": [], "edits": [
                {"path": "a", "content": "x"}, {"path": "A", "content": "y"}]}, 2)

    def test_shared_layers(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            descriptors = []
            for content in (b"shared", b"first", b"second", b"missing"):
                digest = hashlib.sha256(content).hexdigest()
                local = root / "blobs" / ("sha256-" + digest)
                local.parent.mkdir(exist_ok=True)
                if content != b"missing":
                    local.write_bytes(content)
                descriptors.append({"digest": "sha256:" + digest, "size": len(content)})
            shared, first, second, missing = descriptors
            for model, layer in [("one", first), ("two", second)]:
                target = root / "manifests" / "registry.ollama.ai" / "library" / model
                target.mkdir(parents=True)
                (target / "latest").write_text(json.dumps({"layers": [layer], "config": shared}))
            stats = storage(root, ["one"])
            file = root / "blobs" / first["digest"].replace(":", "-")
            self.assertEqual(stats["reclaim"], allocated_bytes(file))
            self.assertGreaterEqual(storage(root, ["one", "two"])["reclaim"], stats["reclaim"])
            self.assertEqual(download_size({"config": shared, "layers": [first, missing]}, root), missing["size"])
            self.assertIsNone(storage(root, ["unavailable"])["reclaim"])

    @unittest.skipUnless(os.name == "nt", "Windows Credential Manager")
    def test_windows_credentials(self):
        target = "test-" + uuid4().hex
        try:
            self.assertEqual(credential(target), "")
            credential(target, "temporary-test-value")
            self.assertEqual(credential(target), "temporary-test-value")
        finally:
            credential(target, "")
        self.assertEqual(credential(target), "")

    def test_context_and_versions(self):
        messages = [{"role": "user", "content": "A" * 10000},
                    {"role": "assistant", "content": "context"},
                    {"role": "user", "content": "latest"}]
        self.assertEqual(context_messages(messages, "System", 512, 100)[-1]["content"], "latest")
        with self.assertRaises(ValueError):
            context_messages(messages[:1], "", 512, 100)
        self.assertGreater(version_tuple("v2.0.0"), version_tuple("1.9.10"))
        self.assertEqual(version_tuple("v2.0.0-rc1"), (0, 0, 0))


class StorageAndUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait_for(self, test, timeout=4):
        end = time.monotonic() + timeout
        while not test() and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(.01)
        self.assertTrue(test())

    def test_persistence_import_branch_memory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = Store(root)
            original.memory("Remember this")
            chat = original.create("Project", [{"role": "user", "content": "An important term"}], "Engineering")
            original.save(chat)
            reopened = Store(root)
            self.assertEqual(reopened.memory(), "Remember this")
            self.assertEqual(reopened.list("important")[0]["id"], chat["id"])
            path = root / "export.json"
            path.write_text(json.dumps(reopened.read(chat["id"])))
            branch = reopened.import_chat(path)
            reopened.delete(chat["id"])
            self.assertEqual(reopened.read(branch["id"])["messages"][0]["content"], "An important term")

    def test_workspace_boundaries_and_atomic_write(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = secure_file(root, "main.py", allow_missing=True)
            atomic_write(path, "print('ok')\n")
            self.assertEqual(path.read_bytes(), b"print('ok')\n")
            for invalid in ("../outside", ".env", ".git/config", "file:secret"):
                with self.assertRaises(ValueError):
                    secure_file(root, invalid, allow_missing=True)

    def test_markdown(self):
        rendered = markdown_html("|x|y|\n|---|---|\n|1|2|\n\n```python\nprint(42)\n```\n\n<img src=secret>")
        self.assertIn("<table>", rendered)
        self.assertIn("color:", rendered)
        self.assertNotIn("<img", rendered)
        self.assertIn("<sup>", markdown_html(r"Euler: $e^{i\pi}+1=0$"))
        self.assertNotIn("ethanai:", markdown_html("[hidden](ethanai:models)"))

    def test_terminal(self):
        command = "Write-Output 'EthanTerminal'" if os.name == "nt" else "printf EthanTerminal"
        terminal = TerminalSession("PowerShell" if os.name == "nt" else "Shell", tempfile.gettempdir())
        terminal.command.setText(command)
        terminal.run()
        self.wait_for(lambda: terminal.run_button.isEnabled(), timeout=20)
        rendered = terminal.output.toPlainText()
        self.assertIn("Process exited with code 0", rendered)
        self.assertIn("\nEthanTerminal", rendered)

    @unittest.skipUnless(os.name == "nt", "Windows Command Prompt")
    def test_cmd(self):
        terminal = TerminalSession("CMD", tempfile.gettempdir())
        terminal.command.setText('echo "Ethan CMD"')
        terminal.run()
        self.wait_for(lambda: terminal.run_button.isEnabled(), timeout=15)
        rendered = terminal.output.toPlainText()
        self.assertIn("Process exited with code 0", rendered)
        self.assertIn('\n"Ethan CMD"', rendered)

    def test_window_stream_and_save(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"ETHANAI_TEST_DATA": directory}), \
                    patch.object(Ollama, "from_settings", return_value=Ollama(f"http://127.0.0.1:{server.server_port}")):
                window = MainWindow()
                window.show()
                self.wait_for(lambda: window.model.count() == 2)
                self.assertFalse(window.details.isVisible())
                self.assertFalse(window.terminal.isVisible())
                self.assertTrue(window.welcome.isVisible())
                window.history_button.click()
                self.assertFalse(window.history.isVisible())
                window.focus_search()
                self.assertTrue(window.history_button.isChecked())
                window.workspace_button.click()
                self.assertEqual(window.workspace.pages.currentIndex(), 0)
                window.workspace.set_root(directory)
                self.assertEqual(window.workspace.pages.currentIndex(), 1)
                window.chat_button.click()
                self.assertTrue(window.welcome.isVisible())
                window.terminal_button.click()
                self.assertTrue(window.terminal.isVisible())
                window.terminal_button.click()
                self.assertFalse(window.terminal.isVisible())
                window.model.setCurrentIndex(1)
                window.input.setPlainText("Hello")
                window.send()
                self.assertIn("Starting", window.reply_notice.text())
                self.wait_for(lambda: window.generation is None and len(window.chat["messages"]) == 2)
                self.assertEqual(window.store.read(window.chat["id"])["messages"][-1]["content"], "Working now")
                self.assertIn("Input tokens  5", window.stats.text())
                self.assertFalse(window.welcome.isVisible())
                self.assertTrue(window.transcript.isVisible())
                window.details_button.click()
                self.assertTrue(window.details.isVisible())
                window.input.setPlainText("Fixture: no reply")
                window.send()
                self.wait_for(lambda: window.generation is None and window.retry_reply.isVisible())
                self.assertIn("smaller model", window.reply_notice.text())
                window.retry_reply.click()
                self.wait_for(lambda: window.generation is None and window.retry_reply.isVisible())
                self.assertEqual([item["role"] for item in window.chat["messages"]], ["user", "assistant", "user"])
                window.close()
                self.wait_for(lambda: not window.jobs)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
