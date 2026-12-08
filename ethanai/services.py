import collections
import ctypes
import html
import json
import os
import queue
import socket
import re
import shutil
import subprocess
import threading
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote, urlparse

import psutil
import requests
from PySide6.QtCore import QObject, Signal

from .core import MODEL_NAME, setting

LOCAL = "http://127.0.0.1:11434"
CLOUD = "https://ollama.com"
REGISTRY = "https://registry.ollama.ai"
SEED_MODELS = {
    "qwen2.5-coder": ("Code generation and programming", "coding", "0.5b", "1.5b", "3b", "7b", "14b", "32b"),
    "gemma3": ("General assistance and multimodal variants", "general vision", "270m", "1b", "4b", "12b", "27b"),
    "qwen3": ("General assistance and reasoning", "general reasoning", "0.6b", "1.7b", "4b", "8b", "14b", "32b"),
    "deepseek-r1": ("Reasoning models and distilled variants", "reasoning", "1.5b", "7b", "8b", "14b", "32b", "70b"),
    "llama3.2": ("Compact general-purpose models", "general", "1b", "3b"),
    "llama3.2-vision": ("Image understanding", "vision", "11b", "90b"),
    "dolphin3": ("Dolphin instruction-following model", "general", "8b"),
    "dolphin-mistral": ("Dolphin fine-tune of Mistral", "general", "7b"),
}
PUBLISHER_LABELS = {
    "dolphin3": "Ollama library description explicitly identifies the Dolphin model as uncensored.",
    "dolphin-mistral": "Ollama library description identifies this model as uncensored.",
}


class Cancelled(Exception):
    pass


class Job(QObject):
    item = Signal(object)
    done = Signal(object)
    failed = Signal(str)
    settled = Signal()

    def __init__(self, task, parent=None):
        super().__init__(parent)
        self.cancel = threading.Event()
        self.task = task
        self.thread = threading.Thread(target=self.run, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def run(self):
        try:
            self.done.emit(self.task(self.cancel, self.item.emit))
        except Cancelled:
            self.failed.emit("Cancelled.")
        except (requests.RequestException, OSError, ValueError, RuntimeError) as error:
            self.failed.emit(str(error))
        except Exception as error:
            self.failed.emit(f"{type(error).__name__}: {error}")
        finally:
            self.settled.emit()


class Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", ctypes.c_uint32), ("Type", ctypes.c_uint32), ("TargetName", ctypes.c_wchar_p),
        ("Comment", ctypes.c_wchar_p), ("LastWritten", ctypes.c_uint64),
        ("CredentialBlobSize", ctypes.c_uint32), ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", ctypes.c_uint32), ("AttributeCount", ctypes.c_uint32), ("Attributes", ctypes.c_void_p),
        ("TargetAlias", ctypes.c_wchar_p), ("UserName", ctypes.c_wchar_p),
    ]


_session_credentials = {}


def credential(target, value=None):
    if os.name != "nt":
        if value is not None:
            _session_credentials[target] = value
        return _session_credentials.get(target, "")
    api = ctypes.WinDLL("Advapi32", use_last_error=True)
    ptr = ctypes.POINTER(Credential)
    api.CredReadW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.POINTER(ptr)]
    api.CredWriteW.argtypes = [ptr, ctypes.c_uint32]
    api.CredDeleteW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32]
    api.CredFree.argtypes = [ctypes.c_void_p]
    api.CredFree.restype = None
    name = f"EthanAI/{target}"
    if value is None:
        pointer = ptr()
        if not api.CredReadW(name, 1, 0, ctypes.byref(pointer)):
            error = ctypes.get_last_error()
            if error == 1168:
                return ""
            raise ctypes.WinError(error)
        try:
            item = pointer.contents
            return ctypes.string_at(item.CredentialBlob, item.CredentialBlobSize).decode("utf-8")
        finally:
            api.CredFree(pointer)
    if not value:
        if not api.CredDeleteW(name, 1, 0) and ctypes.get_last_error() != 1168:
            raise ctypes.WinError(ctypes.get_last_error())
        return ""
    blob = value.encode("utf-8")
    buf = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
    item = Credential(Type=1, TargetName=name, CredentialBlobSize=len(blob), CredentialBlob=buf,
                      Persist=2, UserName="EthanAI")
    if not api.CredWriteW(ctypes.byref(item), 0):
        raise ctypes.WinError(ctypes.get_last_error())
    return value


def session():
    client = requests.Session()
    client.trust_env = False
    return client


class Ollama:
    def __init__(self, base=LOCAL, token="", timeout=120):
        self.base = base.rstrip("/")
        parsed = urlparse(self.base)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("Enter a valid Ollama HTTP or HTTPS server address.")
        if token and parsed.scheme != "https" and parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("Use HTTPS to send credentials to a remote server.")
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.timeout = timeout

    @classmethod
    def from_settings(cls, pref):
        mode = setting(pref, "provider")
        if mode == "LOCAL":
            return cls()
        if mode == "CLOUD":
            return cls(CLOUD, credential("cloud"))
        remote = setting(pref, "remote")
        return cls(remote, credential("remote/" + remote.rstrip("/")))

    @contextmanager
    def request(self, method, path, data=None, stream=False, timeout=None):
        with session() as client, client.request(
            method, self.base + path, json=data, headers=self.headers, stream=stream,
            timeout=timeout or (4, self.timeout), allow_redirects=False,
        ) as response:
            if not 200 <= response.status_code < 300:
                detail = response.text[:400]
                try:
                    detail = json.loads(detail).get("error", detail)
                except (ValueError, AttributeError):
                    pass
                raise ValueError(f"Ollama returned HTTP {response.status_code}: {detail}")
            yield response

    def json(self, method, path, data=None, timeout=None):
        with self.request(method, path, data, timeout=timeout) as response:
            return response.json() if response.content else {}

    def stream(self, path, payload, stop, emit):
        if stop.is_set():
            raise Cancelled()
        updates = queue.SimpleQueue()
        connection = [None]

        def receive():
            try:
                with self.request("POST", path, payload, stream=True) as response:
                    connection[0] = response
                    if stop.is_set():
                        return
                    if payload.get("stream") is False:
                        updates.put(("item", response.json()))
                        return
                    for line in response.iter_lines(chunk_size=512):
                        if stop.is_set():
                            return
                        if not line:
                            continue
                        event = json.loads(line)
                        updates.put(("item", event))
                        if event.get("done") or event.get("status") == "success" or event.get("error"):
                            return
            except Exception as error:
                updates.put(("error", error))
            finally:
                connection[0] = None
                updates.put(("end", None))

        def interrupt():
            response = connection[0]
            if response is None:
                return
            transport = getattr(response.raw, "_connection", None)
            sock = getattr(transport, "sock", None)
            if sock is None:
                try:
                    sock = response.raw._fp.fp.raw._sock
                except AttributeError:
                    return
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        threading.Thread(target=receive, daemon=True).start()
        result = {}
        while True:
            if stop.is_set():
                interrupt()
                raise Cancelled()
            try:
                kind, event = updates.get(timeout=0.08)
            except queue.Empty:
                continue
            if kind == "end":
                break
            if kind == "error":
                raise event
            result = event
            if result.get("error"):
                raise ValueError(result["error"])
            emit(result)
        if not result.get("done") and result.get("status") != "success":
            raise ValueError("Ollama closed the stream before completion.")
        return result

    def installed_model(self, requested):
        def normalize(name):
            family, _, tag = name.lower().removeprefix("library/").partition(":")
            return family, tag or "latest"

        models = self.json("GET", "/api/tags", timeout=(4, 8)).get("models", [])
        for entry in models:
            name = entry.get("name") or entry.get("model") or ""
            if normalize(name) != normalize(requested):
                continue
            if entry.get("remote_model") or entry.get("remote_host") or re.search(r"(?:[:/-])cloud(?:[:/-]|$)", name, re.I):
                raise ValueError("Select a local model or switch to Cloud mode.")
            return name
        raise ValueError(f"{requested} is not installed in the running Ollama. Open Models to check your installed models.")

    def chat(self, payload, stop, emit):
        parts = []
        thought = False

        def event_received(event):
            nonlocal thought
            message = event.get("message") or {}
            parts.append(message.get("content") or "")
            thought = thought or bool(message.get("thinking"))
            emit(event)

        result = self.stream("/api/chat", payload, stop, event_received)
        answer = "".join(parts)
        if not answer.strip() and (payload.get("stream") or thought):
            emit({"retrying": True})
            fallback = {**payload, "stream": False}
            if thought:
                fallback["think"] = False
            parts.clear()
            result = self.stream("/api/chat", fallback, stop, event_received)
            answer = "".join(parts)
        if not answer.strip():
            raise ValueError("Ollama finished without reply text. Retry, increase the output limit, or try a smaller model.")
        return result, answer


def model_path(override=""):
    if override:
        return Path(override).expanduser()
    value = os.environ.get("OLLAMA_MODELS")
    if not value and os.name == "nt":
        import winreg
        for key, location in ((winreg.HKEY_CURRENT_USER, "Environment"),
                              (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
            try:
                with winreg.OpenKey(key, location) as env:
                    value, _ = winreg.QueryValueEx(env, "OLLAMA_MODELS")
                break
            except OSError:
                continue
    return Path(os.path.expandvars(value)).expanduser() if value else Path.home() / ".ollama" / "models"


def model_parts(name):
    if not MODEL_NAME.fullmatch(name):
        raise ValueError("Use a valid Ollama model name, optionally followed by a tag.")
    model, _, tag = name.partition(":")
    if "/" not in model:
        model = f"library/{model}"
    return model, tag or "latest"


def layer_sizes(manifest):
    descriptors = [*manifest["layers"], manifest["config"]]
    return {entry["digest"]: entry["size"] for entry in descriptors
            if re.fullmatch(r"sha256:[0-9a-f]{64}", entry["digest"])
            and type(entry["size"]) is int and entry["size"] >= 0}


def model_manifest(name):
    model, tag = model_parts(name)
    with session() as client:
        response = client.get(f"{REGISTRY}/v2/{quote(model)}/manifests/{quote(tag)}", timeout=(5, 12),
                              headers={"Accept": "application/vnd.docker.distribution.manifest.v2+json, application/vnd.oci.image.manifest.v1+json"})
        response.raise_for_status()
        return response.json()


def registry_config(name, manifest):
    model, _ = model_parts(name)
    descriptor = manifest["config"]
    digest = descriptor["digest"]
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest) or not 0 <= descriptor["size"] <= 65536:
        return {}
    with session() as client, client.get(f"{REGISTRY}/v2/{quote(model)}/blobs/{digest}",
                                         timeout=(5, 12), stream=True) as response:
        response.raise_for_status()
        data = response.raw.read(65537)
    return json.loads(data) if len(data) <= 65536 else {}


def download_size(manifest, directory):
    layers = layer_sizes(manifest)
    if not layers:
        return None
    blobs = directory / "blobs"
    return sum(size for digest, size in layers.items()
               if not blob_matches(blobs / digest.replace(":", "-"), size))


def blob_matches(path, size):
    try:
        return path.is_file() and path.stat().st_size == size
    except OSError:
        return False


def allocated_bytes(path):
    if os.name != "nt":
        stat = path.stat()
        return stat.st_blocks * 512 if hasattr(stat, "st_blocks") else stat.st_size
    import msvcrt

    class StandardInfo(ctypes.Structure):
        _fields_ = [("allocation", ctypes.c_int64), ("size", ctypes.c_int64), ("links", ctypes.c_uint32),
                    ("delete_pending", ctypes.c_ubyte), ("directory", ctypes.c_ubyte)]

    api = ctypes.WinDLL("kernel32", use_last_error=True).GetFileInformationByHandleEx
    api.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    api.restype = ctypes.c_int
    info = StandardInfo()
    with path.open("rb") as file:
        if not api(msvcrt.get_osfhandle(file.fileno()), 1, ctypes.byref(info), ctypes.sizeof(info)):
            raise ctypes.WinError(ctypes.get_last_error())
    return info.allocation


def free_disk(directory):
    ancestor = next((p for p in (directory, *directory.parents) if p.exists()), None)
    try:
        return shutil.disk_usage(ancestor) if ancestor else None
    except OSError:
        return None


def storage(directory, targets=()):
    targets = {model_parts(name) for name in targets}
    blobs = directory / "blobs"
    manifests = directory / "manifests"
    counts = collections.Counter()
    removed = collections.Counter()
    matched = set()
    valid = directory.is_dir()
    if valid:
        try:
            for path in manifests.glob("*/*/*/*"):
                registry, namespace, model, tag = path.relative_to(manifests).parts
                layers = layer_sizes(json.loads(path.read_text(encoding="utf-8")))
                if not layers:
                    valid = False
                counts.update(layers.keys())
                key = (f"{namespace}/{model}", tag)
                if registry == "registry.ollama.ai" and key in targets:
                    matched.add(key)
                    removed.update(layers.keys())
            files = [*blobs.glob("sha256-*"), *manifests.glob("*/*/*/*")]
            physical = {}
            for path in files:
                if path.is_file():
                    physical[path] = allocated_bytes(path)
            total = sum(physical.values())
            reclaim = sum(physical.get(blobs / digest.replace(":", "-"), 0)
                          for digest, count in removed.items() if count == counts[digest])
        except (OSError, ValueError, KeyError, TypeError):
            total, reclaim, valid = None, None, False
    else:
        total, reclaim = None, None
    return {"total": total, "reclaim": reclaim if valid and targets == matched else None, "disk": free_disk(directory)}


def official_library(query=""):
    with session() as client:
        response = client.get(f"{CLOUD}/search", params={"q": query} if query else None, timeout=(5, 12))
        response.raise_for_status()
    models = {}
    for chunk in re.split(r"(?=<a[^>]+href=[\"']/library/)", response.text)[1:]:
        name_match = re.match(r"<a[^>]+href=[\"']/library/([\w.-]+)[\"']", chunk)
        if not name_match:
            continue
        block = chunk.split("</a>", 1)[0]
        description = re.search(r"<p\b[^>]*>(.*?)</p>", block, re.S)
        summary = html.unescape(re.sub(r"<[^>]+>", "", description.group(1))).strip() if description else ""
        caps = " ".join(cap for cap in ("vision", "tools", "thinking", "embedding") if re.search(rf">\s*{cap}\s*<", block, re.I))
        caps = " ".join((caps, "coding" if re.search(r"cod(e|er|ing)", name_match[1] + " " + summary, re.I) else "",
                         "reasoning" if "thinking" in caps or re.search(r"reason", summary, re.I) else "general"))
        variants = tuple(dict.fromkeys(re.findall(r">\s*(\d+(?:\.\d+)?[bm])\s*<", block, re.I)))
        models[name_match[1]] = (summary, caps, *variants)
    if not models and not query:
        raise ValueError("The Ollama library returned no readable listings.")
    return models


def label(pref, name):
    family = name.lower().partition(":")[0].removeprefix("library/")
    override = str(pref.value("classification/" + family, "publisher"))
    if override == "unrestricted":
        return "User-defined UNRESTRICTED label. Model behavior varies."
    if override == "standard":
        return ""
    if family in PUBLISHER_LABELS:
        return PUBLISHER_LABELS[family] + " Model behavior varies."
    return ""


def gpu_resources():
    command = shutil.which("nvidia-smi")
    if not command and os.name == "nt":
        candidate = Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32" / "nvidia-smi.exe"
        command = str(candidate) if candidate.exists() else None
    if not command:
        return ""
    try:
        result = subprocess.run([command, "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                                 "--format=csv,noheader,nounits"], capture_output=True, text=True,
                                timeout=3, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        rows = [line.rsplit(",", 3) for line in result.stdout.splitlines()]
        return "\n".join(f"{name.strip()} · {use.strip()}% · {mem.strip()} / {total.strip()} MiB"
                         for name, use, mem, total in (row for row in rows if len(row) == 4))
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return ""


def resources(directory):
    return {"cpu": psutil.cpu_percent(interval=.12), "ram": psutil.virtual_memory(),
            "disk": free_disk(directory), "gpu": gpu_resources()}


def version_tuple(value):
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", value)
    return tuple(map(int, match.groups())) if match else (0, 0, 0)
