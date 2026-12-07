"""Exercise the public registry and a disposable local Ollama server."""

import os
import threading
import time
from pathlib import Path

import requests

from ethanai.services import Ollama, download_size, model_manifest, official_library, storage

MODEL = "smollm2:135m"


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

    tokens = []
    response = client.stream("/api/chat", {"model": MODEL, "messages": [
        {"role": "user", "content": "Reply with a short greeting."}], "stream": True,
        "options": {"num_predict": 12, "num_ctx": 512, "num_gpu": 0}}, threading.Event(),
        lambda event: tokens.append(event.get("message", {}).get("content", "")))
    assert "".join(tokens).strip(), "The real model response was empty."
    assert response["eval_count"] > 0
    running = client.json("GET", "/api/ps")["models"]
    assert any(item["name"] == MODEL for item in running)
    client.json("POST", "/api/generate", {"model": MODEL, "stream": False, "keep_alive": 0})
    client.json("DELETE", "/api/delete", {"model": MODEL})
    assert not client.json("GET", "/api/tags")["models"]
    assert storage(directory)["total"] < stats["total"]
    print("Verified real registry discovery, download, disk use, CPU chat, token metadata, unloading, and deletion.")


if __name__ == "__main__":
    main()
