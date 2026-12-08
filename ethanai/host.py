"""Serve a single local Ollama model to EthanAI receivers."""

import hmac
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

from .core import context_messages
from .services import Cancelled, Ollama


class ChatHandler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(10)
        super().setup()

    def log_message(self, *_args):
        # The request URL contains the connection token.
        pass

    def do_POST(self):
        server = self.server
        if not hmac.compare_digest(self.path.encode("utf-8"), server.chat_path):
            self.error(404, "Chat endpoint not found. Copy the current address from EthanAI.")
            return
        try:
            messages = self.read_messages()
            options = server.options
            messages = context_messages(messages, "", options["num_ctx"], options["num_predict"])
        except (ValueError, OSError, RecursionError) as error:
            self.error(400, str(error))
            return

        if not server.generation.acquire(blocking=False):
            self.error(503, "The hosted model is busy. Try again after the current reply.")
            return
        try:
            self.chat(messages)
        except OSError:
            # The receiver may close its connection during a reply.
            pass
        finally:
            server.generation.release()

    def read_messages(self):
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 < size <= 1024 * 1024 or self.headers.get("Transfer-Encoding"):
            raise ValueError("Send a JSON request under 1 MiB.")
        data = json.loads(self.rfile.read(size))
        if not isinstance(data, dict) or data.get("model") != self.server.model:
            raise ValueError(f"Enter {self.server.model} as the model name in receive.py.")
        messages = data.get("messages")
        if not isinstance(messages, list) or not messages:
            raise ValueError("Send at least one message.")
        for index, message in enumerate(messages):
            role = "assistant" if index % 2 else "user"
            if (not isinstance(message, dict) or message.get("role") != role
                    or not isinstance(message.get("content"), str)):
                raise ValueError("Send alternating user and assistant text messages.")
        if len(messages) % 2 == 0 or not messages[-1]["content"].strip():
            raise ValueError("End the conversation with a user message.")
        return [{"role": message["role"], "content": message["content"]} for message in messages]

    def chat(self, messages):
        server = self.server
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()

        def forward(event):
            content = (event.get("message") or {}).get("content")
            if content:
                self.write_event({"message": {"role": "assistant", "content": content}, "done": False})

        try:
            local = Ollama(timeout=150)
            model = local.installed_model(server.model)
            local.chat({"model": model, "messages": messages, "options": server.options, "stream": True},
                       server.stopping, forward)
            self.write_event({"done": True})
        except Cancelled:
            self.write_event({"error": "The EthanAI host server stopped."})
        except (requests.RequestException, ValueError) as error:
            self.write_event({"error": str(error)})

    def write_event(self, event):
        self.wfile.write(json.dumps(event).encode("utf-8") + b"\n")
        self.wfile.flush()

    def error(self, status, message):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.write_event({"error": message})


class HostServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, port, model, options):
        self.model = model
        self.options = dict(options)
        self.stopping = threading.Event()
        self.generation = threading.Lock()
        token = secrets.token_urlsafe(24)
        self.chat_path = f"/{token}/api/chat".encode("ascii")
        super().__init__((address, port), ChatHandler)
        self.url = f"http://{address}:{self.server_port}/{token}"
        self.thread = threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self.thread.start()

    def stop(self):
        self.stopping.set()
        self.shutdown()
        self.server_close()
