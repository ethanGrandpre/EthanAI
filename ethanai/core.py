import base64
import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QSettings

DEFAULTS = {
    "provider": "LOCAL", "remote": "https://", "model_LOCAL": "", "model_CLOUD": "",
    "model_REMOTE": "", "system": "", "temperature": "0.7", "top_p": "0.9",
    "top_k": "40", "context": "4096", "output": "1024", "seed": "-1",
    "gpu": "-1", "stream": "true", "keepalive": "5m", "theme": "Midnight",
    "accent": "#549aff", "font": "14", "storage": "", "updates": "true",
    "memory": "false", "agent_reads": "false", "agent_iterations": "3",
    "agent_timeout": "60", "models_dir": "",
}
MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*(?:/[A-Za-z0-9][A-Za-z0-9_.-]*)?(?::[A-Za-z0-9][A-Za-z0-9_.-]*)?\Z")
CODE = re.compile(r"^([ 	]*)(`{3,}|~{3,})[^\n]*\n(.*?)^\1\2[ 	]*$", re.M | re.S)
TEXT_LIMIT = 256 * 1024
IMAGE_LIMIT = 8 * 1024 * 1024


def asset_path(name):
    return Path(getattr(sys, "_MEIPASS", Path(__file__).parent.parent)) / "ethanai" / "assets" / name


def data_path():
    override = os.environ.get("ETHANAI_TEST_DATA")
    if override:
        return Path(override)
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "EthanAI"


def settings():
    base = data_path()
    base.mkdir(parents=True, exist_ok=True)
    return QSettings(str(base / "settings.ini"), QSettings.Format.IniFormat)


def setting(pref, name):
    return str(pref.value(name, DEFAULTS.get(name, "")))


def is_true(value):
    return str(value).lower() == "true"


def byte_size(n):
    if n is None:
        return "Unavailable"
    v = float(n)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(v) < 1024 or unit == "TiB":
            return f"{v:.0f} {unit}" if unit == "B" else f"{v:.1f} {unit}"
        v /= 1024


class Store:
    def __init__(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "conversations.sqlite3"
        with closing(self.connect()) as db, db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, folder TEXT NOT NULL DEFAULT '',
                    messages TEXT NOT NULL, updated TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS memory (
                    id INTEGER PRIMARY KEY CHECK(id=1), content TEXT NOT NULL
                );
            """)

    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    def list(self, search=""):
        with closing(self.connect()) as db:
            pattern = f"%{search.strip()}%"
            return db.execute(
                "SELECT id,title,folder FROM conversations WHERE title LIKE ? OR folder LIKE ? OR "
                "messages LIKE ? ORDER BY updated DESC, rowid DESC", (pattern,) * 3
            ).fetchall()

    def read(self, identifier):
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM conversations WHERE id=?", (identifier,)).fetchone()
        if row is None:
            return None
        return {**dict(row), "messages": json.loads(row["messages"])}

    def save(self, item):
        with closing(self.connect()) as db, db:
            db.execute(
                "INSERT INTO conversations(id,title,folder,messages) VALUES (?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET title=excluded.title,folder=excluded.folder,"
                "messages=excluded.messages,updated=CURRENT_TIMESTAMP",
                (item["id"], item["title"], item.get("folder", ""), json.dumps(item["messages"], ensure_ascii=False)),
            )

    def create(self, title="New conversation", messages=None, folder=""):
        return {"id": uuid4().hex, "title": title, "messages": messages or [], "folder": folder}

    def delete(self, identifier):
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM conversations WHERE id=?", (identifier,))

    def memory(self, content=None):
        with closing(self.connect()) as db, db:
            if content is not None:
                db.execute("INSERT OR REPLACE INTO memory VALUES(1,?)", (content,))
            row = db.execute("SELECT content FROM memory WHERE id=1").fetchone()
            return row["content"] if row else ""

    def import_chat(self, path):
        if path.stat().st_size > 48 * 1024 * 1024:
            raise ValueError("Conversation file exceeds 48 MiB.")
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or not isinstance(payload.get("messages"), list):
            raise ValueError("Use an EthanAI conversation JSON file.")
        messages = []
        for message in payload["messages"]:
            if (not isinstance(message, dict) or message.get("role") not in {"user", "assistant"}
                    or not isinstance(message.get("content"), str)):
                raise ValueError("A message has an invalid role or content.")
            images = message.get("images", [])
            if not isinstance(images, list) or len(images) > 4:
                raise ValueError("Invalid image attachments.")
            for image in images:
                if not isinstance(image, str) or len(image) > (IMAGE_LIMIT * 4 // 3 + 4):
                    raise ValueError("Invalid image attachment.")
                base64.b64decode(image, validate=True)
            messages.append({"role": message["role"], "content": message["content"], "images": images})
        item = self.create(str(payload.get("title", "Imported conversation"))[:160], messages,
                           str(payload.get("folder", ""))[:120])
        self.save(item)
        return item


def attachment(path):
    suffix = path.suffix.lower()
    if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
        if path.stat().st_size > IMAGE_LIMIT:
            raise ValueError("Image attachment exceeds 8 MiB.")
        return {"name": path.name, "image": base64.b64encode(path.read_bytes()).decode("ascii")}
    if path.stat().st_size > TEXT_LIMIT:
        raise ValueError("Text attachment exceeds 256 KiB.")
    body = path.read_text(encoding="utf-8-sig")
    if "\x00" in body:
        raise ValueError("Choose a UTF-8 text/code file or a compatible image.")
    fence = "`" * max(3, 1 + max((len(m.group()) for m in re.finditer(r"`+", body)), default=0))
    return {"name": path.name, "text": f"Attached file: {path.name}\n{fence}\n{body}\n{fence}"}


def context_messages(messages, system, context, output):
    budget = max(128, context - max(0, output) - 96)
    system = system[:max(0, budget // 2) * 3]
    budget -= (len(system) + 2) // 3
    selected = []
    for msg in reversed(messages):
        clean = {k: msg[k] for k in ("role", "content", "images") if k in msg}
        cost = (len(clean["content"]) + 2) // 3 + 16 + 768 * len(clean.get("images", []))
        if cost > budget:
            if not selected:
                raise ValueError("The latest message exceeds the estimated context budget. Increase the context window or shorten the message.")
            break
        budget -= cost
        selected.append(clean)
    while selected and selected[-1]["role"] != "user":
        selected.pop()
    return ([{"role": "system", "content": system}] if system else []) + list(reversed(selected))
