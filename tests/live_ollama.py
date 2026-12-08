"""Exercise the public registry and a disposable local Ollama server."""

import os
import tempfile
import threading
import time
from pathlib import Path

import requests

from ethanai.services import Ollama, download_size, model_manifest, official_library, storage

MODEL = os.environ.get("ETHANAI_LIVE_TEST_MODEL") or "smollm2:135m"


def main():
    client = Ollama()
    directory = Path(os.environ["ETHANAI_LIVE_TEST_MODELS"])
    for _ in range(30):
        try:
            print("Running Ollama", client.json("GET", "/api/version", timeout=(2, 2)), flush=True)
            break
        except (requests.RequestException, ValueError):
            time.sleep(1)
    else:
        raise RuntimeError("Ollama did not start.")

    featured = official_library()
    models = official_library("gemma3")
    assert "gemma3" in models, f"Official search did not return Gemma 3: {list(models)[:30]}"
    print(f"Official library returned {len(featured)} featured entries and {len(models)} Gemma 3 search entries.", flush=True)
    manifest = model_manifest(MODEL)
    required = download_size(manifest, directory)
    assert required and required > 0, "The clean store should need a download."
    events = []
    client.stream("/api/pull", {"model": MODEL, "stream": True}, threading.Event(), events.append)
    assert events[-1]["status"] == "success"
    assert any(event.get("completed", 0) > 0 for event in events)
    assert download_size(manifest, directory) == 0
    installed = client.json("GET", "/api/tags")["models"]
    assert any(item["name"] == MODEL for item in installed)
    stats = storage(directory, [MODEL])
    assert stats["total"] and stats["reclaim"], stats
    print(f"Pulled {MODEL}. Registry required {required:,} bytes, local files use {stats['total']:,} bytes.", flush=True)

    # Exercise the desktop Send action, the actual local runner, and transcript persistence.
    from PySide6.QtWidgets import QApplication
    from ethanai.ui import MainWindow

    app = QApplication([])
    with tempfile.TemporaryDirectory() as data:
        os.environ["ETHANAI_TEST_DATA"] = data
        window = MainWindow()
        window.pref.setValue("gpu", "0")
        window.pref.setValue("context", "2048")
        window.pref.setValue("output", "32")
        window.show()
        window.select_local(MODEL)
        window.input.setPlainText("Reply with a short greeting.")
        window.send()
        limit = time.monotonic() + 240
        while window.generation and time.monotonic() < limit:
            app.processEvents()
            time.sleep(.02)
        assert not window.generation, f"Desktop inference timed out: {window.reply_notice.text()}"
        messages = window.store.read(window.chat["id"])["messages"]
        assert len(messages) == 2 and messages[-1]["role"] == "assistant", window.reply_notice.text()
        assert messages[-1]["content"].strip()
        assert "Output tokens" in window.stats.text() and "Output tokens  Unavailable" not in window.stats.text()
        assert messages[-1]["content"].strip()[:15] in window.transcript.toPlainText()
        window.close()
        print(f"{MODEL} produced a visible reply through the desktop Send action.", flush=True)

    running = client.json("GET", "/api/ps")["models"]
    assert any(item["name"] == MODEL for item in running)
    client.json("POST", "/api/generate", {"model": MODEL, "stream": False, "keep_alive": 0})
    client.json("DELETE", "/api/delete", {"model": MODEL})
    assert not client.json("GET", "/api/tags")["models"]
    assert storage(directory)["total"] < stats["total"]
    print("Verified real registry discovery, download, disk use, CPU chat, token metadata, unloading, and deletion.")


if __name__ == "__main__":
    main()
