import time
from collections import deque
from pathlib import Path

import psutil
import requests
from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QProgressBar, QTabWidget, QVBoxLayout, QWidget,
)

from .core import byte_size, setting
from .services import (
    Job, Ollama, SEED_MODELS, download_size, free_disk, label as classification, model_manifest,
    model_parts, model_path, official_library, registry_config, storage,
)
from .widgets import button, label, row


class Models(QDialog):
    selected = Signal(str)
    changed = Signal()

    def __init__(self, pref, parent):
        super().__init__(parent)
        self.pref = pref
        self.setWindowTitle("EthanAI · Model manager")
        self.resize(870, 570)
        self.catalog = dict(SEED_MODELS)
        self.catalog_queries = set()
        self.queue = deque()
        self.current = None
        self.last_failed = ""
        self.available = {}
        self.running = {}
        self.lookup = 0
        self.last_scan = False
        self.tabs = QTabWidget()
        self.note = label("Model management uses this computer’s Ollama service.", "hint", True)
        layout = QVBoxLayout(self)
        layout.addWidget(label("Model manager", "hero"))
        layout.addWidget(self.note)
        layout.addWidget(self.tabs, 1)
        self.make_discover()
        self.make_installed()
        self.make_downloads()
        self.make_running()
        self.tabs.currentChanged.connect(self.load_tab)
        self.render_catalog()

    def job(self, task, done, error=None, event=None):
        job = Job(task, self)
        job.done.connect(done)
        job.failed.connect(error or self.note.setText)
        if event:
            job.item.connect(event)
        job.settled.connect(job.deleteLater)
        return job.start()

    def directory(self):
        return model_path(setting(self.pref, "models_dir"))

    def make_discover(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.query = QLineEdit(placeholderText="Search model library")
        self.query.textChanged.connect(self.render_catalog)
        self.search_timer = QTimer(self, singleShot=True, interval=450)
        self.search_timer.timeout.connect(self.refresh_catalog)
        self.query.textChanged.connect(self.query_changed)
        self.filter = QComboBox()
        self.filter.addItems(["All", "Coding", "Reasoning", "Vision", "General", "Unrestricted", "Up to 4B", "Over 4B"])
        self.filter.currentIndexChanged.connect(self.render_catalog)
        layout.addLayout(row(self.query, self.filter, button("Search official library", self.refresh_catalog)))
        self.discover = QListWidget()
        self.discover.currentItemChanged.connect(self.pick_catalog)
        layout.addWidget(self.discover, 1)
        self.manual = QLineEdit(placeholderText="Model name, e.g. gemma3:4b")
        self.manual.returnPressed.connect(self.inspect)
        self.variant = QComboBox()
        self.variant.activated.connect(self.choose_variant)
        self.add = button("Inspect download", self.inspect, "primary")
        layout.addLayout(row(self.manual, self.variant, self.add))
        self.info = label("Select a model and variant to check download storage.", "hint", True)
        layout.addWidget(self.info)
        self.tabs.addTab(page, "Discover")

    def query_changed(self, text):
        if len(text.strip()) >= 2 and text.strip().casefold() not in self.catalog_queries:
            self.search_timer.start()
        else:
            self.search_timer.stop()

    def refresh_catalog(self):
        query = self.query.text().strip()
        self.note.setText("Loading the official Ollama library…")
        self.job(lambda stop, emit: official_library(query), lambda result: self.catalog_loaded(query, result))

    def catalog_loaded(self, query, result):
        self.catalog_queries.add(query.casefold())
        for name, values in result.items():
            if name in self.catalog and len(values) < 3:
                values = values[:2] + self.catalog[name][2:]
            self.catalog[name] = values
        if self.query.text().strip() == query:
            count = f"{len(result)} official matches" if query else f"{len(result)} official listings"
            self.note.setText(f"Ollama library · {count}")
        self.render_catalog()

    def draw_model(self, target, name, info):
        item = QListWidgetItem()
        item.setData(Qt.ItemDataRole.UserRole, name)
        item.setToolTip(name + "\n" + info)
        cell = QWidget()
        cell.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        content = QHBoxLayout(cell)
        content.setContentsMargins(10, 6, 8, 6)
        left = QVBoxLayout()
        left.setSpacing(2)
        left.addWidget(label(name))
        left.addWidget(label(info[:125], "hint"))
        content.addLayout(left, 1)
        detail = classification(self.pref, name)
        if detail:
            badge = label("★ UNRESTRICTED", "badge")
            badge.setToolTip(detail)
            content.addWidget(badge)
            item.setToolTip(item.toolTip() + "\n" + detail)
        item.setSizeHint(cell.sizeHint())
        target.addItem(item)
        target.setItemWidget(item, cell)

    def render_catalog(self, *_):
        self.discover.clear()
        query = self.query.text().casefold()
        selected = self.filter.currentText().lower()
        for name, (description, caps, *variants) in sorted(self.catalog.items()):
            if query not in f"{name} {description} {caps}".casefold():
                continue
            sizes = [float(tag[:-1]) / (1000 if tag[-1] == "m" else 1)
                     for tag in variants if tag[-1:] in {"m", "b"} and tag[:-1].replace(".", "", 1).isdigit()]
            if selected == "unrestricted" and not classification(self.pref, name):
                continue
            if selected == "up to 4b" and not any(size <= 4 for size in sizes):
                continue
            if selected == "over 4b" and not any(size > 4 for size in sizes):
                continue
            if selected in {"coding", "reasoning", "vision", "general"} and selected not in caps:
                continue
            self.draw_model(self.discover, name, description or caps.strip() or "Ollama model")

    def pick_catalog(self, item, _previous):
        if not item:
            return
        name = item.data(Qt.ItemDataRole.UserRole)
        self.variant.clear()
        self.variant.addItems(["latest", *self.catalog[name][2:]])
        self.manual.setText(name)

    def choose_variant(self, _):
        if self.discover.currentItem():
            name = self.discover.currentItem().data(Qt.ItemDataRole.UserRole)
            self.manual.setText(f"{name}:{self.variant.currentText()}")

    def inspect(self):
        self.inspect_model(self.manual.text().strip())

    def inspect_model(self, name):
        try:
            model_parts(name)
        except ValueError as error:
            self.info.setText(str(error))
            return
        self.lookup += 1
        request = self.lookup
        directory = self.directory()
        self.info.setText(f"Checking registry metadata for {name}…")

        def inspect_worker(stop, emit):
            manifest = model_manifest(name)
            try:
                config = registry_config(name, manifest)
            except (requests.RequestException, OSError, ValueError, KeyError):
                config = {}
            required = download_size(manifest, directory)
            disk = free_disk(directory)
            ram = psutil.virtual_memory().available
            from .services import layer_sizes
            weights = sum(layer_sizes(manifest).values())
            return required, disk, ram, int(weights * 1.3), config

        self.job(inspect_worker, lambda result: self.confirm_download(request, name, result),
                 lambda error: self.info.setText(f"Registry size could not be verified. {error}") if self.lookup == request else None)

    def confirm_download(self, request, name, result):
        if self.lookup != request:
            return
        required, disk, ram, estimate, config = result
        parts = [f"Additional download: {byte_size(required)}",
                 f"Disk free: {byte_size(disk.free if disk else None)}",
                 f"Estimated working RAM: {byte_size(estimate)} · Available: {byte_size(ram)}"]
        details = [str(config[key]) for key in ("model_format", "model_type", "file_type") if config.get(key)]
        if details:
            parts.insert(0, " · ".join(details))
        if required is None or disk is None or required > disk.free:
            self.info.setText(" · ".join(parts) + " · Download needs verified storage and enough free disk space.")
            return
        if estimate > ram:
            parts.append("Available RAM is below the estimated recommendation. GPU offload and context size affect actual usage.")
        self.info.setText(" · ".join(parts))
        if QMessageBox.question(self, f"Download {name}", "\n".join(parts)) == QMessageBox.StandardButton.Yes:
            self.enqueue(name)
            self.tabs.setCurrentIndex(2)

    def make_installed(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.disk = label("Storage information pending", "hint", True)
        layout.addWidget(self.disk)
        self.installed = QListWidget()
        self.installed.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.installed.itemDoubleClicked.connect(lambda item: self.select_installed())
        layout.addWidget(self.installed, 1)
        layout.addLayout(row(button("Refresh", self.refresh_installed), button("Use model", self.select_installed),
                             button("Update", lambda: self.for_one(self.inspect_model)),
                             button("Load", lambda: self.for_one(lambda n: self.keepalive(n, "5m"))),
                             button("Classification", lambda: self.for_one(self.classify)),
                             button("Storage folder", self.open_storage), None, button("Delete selected", self.confirm_delete)))
        self.tabs.addTab(page, "Installed")

    def load_tab(self, index):
        if index == 0 and not self.last_scan:
            self.last_scan = True
            self.refresh_catalog()
        elif index == 1:
            self.refresh_installed()
        elif index == 3:
            self.refresh_running()

    def refresh_installed(self):
        directory = self.directory()

        def load(stop, emit):
            result = storage(directory)
            try:
                result["models"] = Ollama().json("GET", "/api/tags", timeout=(2, 6)).get("models", [])
            except (requests.RequestException, ValueError) as error:
                result["error"] = str(error)
            return result

        self.job(load, self.install_list)

    def install_list(self, result):
        self.available = {}
        self.installed.clear()
        if result.get("error"):
            self.note.setText(f"Local Ollama unavailable · {result['error']}")
        else:
            self.note.setText("Local Ollama · Installed models")
        for entry in result.get("models", []):
            name = entry.get("name") or entry.get("model")
            if name:
                self.available[name] = entry
                details = entry.get("details", {})
                suffix = " · ".join(details[key] for key in ("parameter_size", "quantization_level") if details.get(key))
                self.draw_model(self.installed, name, f"{byte_size(entry.get('size'))} logical size  {suffix}")
        disk = result["disk"]
        self.disk.setText(f"Model files: {byte_size(result['total'])} · Disk available: {byte_size(disk.free if disk else None)}\n{self.directory()}")

    def for_one(self, callback):
        items = self.installed.selectedItems()
        if len(items) != 1:
            self.note.setText("Select one installed model.")
            return
        callback(items[0].data(Qt.ItemDataRole.UserRole))

    def select_installed(self):
        def select(name):
            self.selected.emit(name)
            self.hide()
        self.for_one(select)

    def classify(self, name):
        options = ["Publisher metadata", "User-defined unrestricted", "User-defined standard"]
        from PySide6.QtWidgets import QInputDialog
        value, ok = QInputDialog.getItem(self, "Model classification", name, options, 0, False)
        if ok:
            family = name.lower().partition(":")[0].removeprefix("library/")
            self.pref.setValue("classification/" + family, ["publisher", "unrestricted", "standard"][options.index(value)])
            self.render_catalog()
            self.refresh_installed()
            self.changed.emit()

    def open_storage(self):
        directory = self.directory()
        if directory.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory)))
        else:
            self.note.setText("Model storage folder was not found. Set its location in Settings if Ollama uses a custom folder.")

    def confirm_delete(self):
        names = [item.data(Qt.ItemDataRole.UserRole) for item in self.installed.selectedItems()]
        if not names:
            return
        directory = self.directory()
        self.job(lambda stop, emit: storage(directory, names), lambda result: self.delete_models(names, result["reclaim"]))

    def delete_models(self, names, reclaim):
        prompt = f"Delete {', '.join(names)} from local Ollama?\nEstimated reclaimable storage: {byte_size(reclaim)}\nShared layers and chat history are preserved."
        if QMessageBox.question(self, "Delete local models", prompt) != QMessageBox.StandardButton.Yes:
            return
        def remove(stop, emit):
            errors = []
            for name in names:
                try:
                    Ollama().json("DELETE", "/api/delete", {"model": name})
                except (requests.RequestException, OSError, ValueError) as error:
                    errors.append(f"{name}: {error}")
            return errors

        def finish(errors):
            self.refresh_installed()
            self.changed.emit()
            if errors:
                QMessageBox.warning(self, "Model deletion", "\n".join(errors))

        self.job(remove, finish)

    def make_downloads(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.download_text = label("No downloads queued.", wrap=True)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.download_queue = QListWidget()
        layout.addWidget(self.download_text)
        layout.addWidget(self.progress)
        layout.addWidget(self.download_queue, 1)
        layout.addLayout(row(button("Cancel current", self.cancel), button("Remove queued", self.remove_queued),
                             button("Retry last", self.retry), None))
        self.tabs.addTab(page, "Downloads")

    def enqueue(self, name):
        if name not in self.queue and (not self.current or self.current[0] != name):
            self.queue.append(name)
        self.queue_rows()
        self.next_download()

    def queue_rows(self):
        self.download_queue.clear()
        self.download_queue.addItems(list(self.queue))

    def cancel(self):
        if self.current:
            self.current[1].cancel.set()
            self.download_text.setText("Cancelling transfer…")

    def remove_queued(self):
        item = self.download_queue.currentItem()
        if item and item.text() in self.queue:
            self.queue.remove(item.text())
            self.queue_rows()

    def retry(self):
        if self.last_failed:
            self.inspect_model(self.last_failed)

    def next_download(self):
        if self.current or not self.queue:
            return
        name = self.queue.popleft()
        self.queue_rows()
        self.progress.setRange(0, 0)
        self.download_text.setText(f"Preparing {name}…")
        samples = {}
        started = time.monotonic()
        last = [0.0]
        directory = self.directory()

        def update(event):
            now = time.monotonic()
            key = event.get("digest")
            if key:
                complete = event.get("completed", 0)
                total = event.get("total", 0)
                previous = samples.get(key, (complete, total, complete))
                samples[key] = (complete, total, previous[2])
            if now - last[0] < 0.15 and event.get("status") != "success":
                return
            last[0] = now
            done = sum(s[0] for s in samples.values())
            total = sum(s[1] for s in samples.values())
            speed = sum(max(0, s[0] - s[2]) for s in samples.values()) / max(.1, now - started)
            remaining = int(max(0, total - done) / speed) if speed else None
            self.progress.setRange(0, 1000 if total else 0)
            if total:
                self.progress.setValue(min(1000, round(1000 * done / total)))
            eta = f" · ETA {remaining // 60}m {remaining % 60}s" if remaining is not None else ""
            self.download_text.setText(f"{name} · {event.get('status', '')}\n{byte_size(done)} / {byte_size(total or None)} · {byte_size(speed)}/s{eta} (reported layers)")

        def finished(result=None, error=None):
            self.current = None
            self.progress.setRange(0, 1000)
            self.progress.setValue(0 if error else 1000)
            self.download_text.setText(f"{name} · {error or 'Download complete'}")
            if error:
                self.last_failed = name
            else:
                self.changed.emit()
            self.next_download()

        def pull(stop, emit):
            required = download_size(model_manifest(name), directory)
            disk = free_disk(directory)
            if required is None or disk is None or required > disk.free:
                raise ValueError("Insufficient verified disk space for this download.")
            return Ollama().stream("/api/pull", {"model": name, "stream": True}, stop, emit)

        self.current = (name, self.job(pull, finished, lambda error: finished(error=error), update))

    def make_running(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        self.live = QListWidget()
        layout.addWidget(self.live, 1)
        layout.addLayout(row(button("Refresh", self.refresh_running), None, button("Unload selected", self.unload)))
        self.tabs.addTab(page, "Running")

    def refresh_running(self):
        def render(result):
            self.live.clear()
            for entry in result.get("models", []):
                name = entry.get("name") or entry.get("model")
                allocated, vram = entry.get("size"), entry.get("size_vram")
                ram = max(0, allocated - vram) if allocated is not None and vram is not None else None
                self.draw_model(self.live, name, f"Estimated host RAM {byte_size(ram)} · VRAM {byte_size(vram)} · Context {entry.get('context_length', 'Unavailable')}")
        self.job(lambda stop, emit: Ollama().json("GET", "/api/ps", timeout=(2, 6)), render)

    def unload(self):
        item = self.live.currentItem()
        if item:
            self.keepalive(item.data(Qt.ItemDataRole.UserRole), 0)

    def keepalive(self, name, duration):
        self.job(lambda stop, emit: Ollama().json("POST", "/api/generate",
                 {"model": name, "stream": False, "keep_alive": duration}),
                 lambda result: self.refresh_running())
