import hashlib
import ipaddress
import re
import socket
from pathlib import Path

import psutil
from PySide6.QtCore import Qt, QUrl
from PySide6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QInputDialog, QLineEdit, QMessageBox, QPlainTextEdit, QScrollArea, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)
from PySide6.QtGui import QColor, QDesktopServices

from . import REPOSITORY, VERSION
from .core import DEFAULTS, MODEL_NAME, data_path, is_true, setting
from .host import HostServer
from .services import Cancelled, Ollama, credential, session, version_tuple
from .widgets import PALETTES, button, label, row


class HostDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("EthanAI · Host Server")
        self.setMinimumWidth(510)
        self.server = None
        self.model = ""
        layout = QVBoxLayout(self)
        notice = label("Share a local model over a trusted network. Anyone with the connection "
                       "address can send prompts. HTTP traffic is unencrypted.")
        notice.setWordWrap(True)
        layout.addWidget(notice)
        form = QFormLayout()
        layout.addLayout(form)
        self.model_name = QLineEdit(readOnly=True)
        self.network = QComboBox()
        self.port = QSpinBox(minimum=1024, maximum=65535, value=11435)
        self.address = QLineEdit(readOnly=True, placeholderText="Start the server to get an address")
        form.addRow("Model name", self.model_name)
        form.addRow("Host IP", self.network)
        form.addRow("Port", self.port)
        form.addRow("Address for receive.py", self.address)
        self.status = label("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        actions = row()
        layout.addLayout(actions)
        self.toggle = button("Start Server", self.toggle_server)
        self.copy = button("Copy Address", self.copy_address)
        actions.addWidget(self.toggle)
        actions.addWidget(self.copy)
        actions.addStretch()
        actions.addWidget(button("Close", self.close))
        self.update_controls()

    def open_for(self, model):
        if self.server is None:
            previous = self.network.currentData()
            self.network.clear()
            for interface, addresses in psutil.net_if_addrs().items():
                for address in addresses:
                    if address.family != socket.AF_INET:
                        continue
                    ip = ipaddress.IPv4Address(address.address)
                    if ip.is_private and not ip.is_loopback:
                        self.network.addItem(f"{address.address} ({interface})", address.address)
            self.network.addItem("127.0.0.1 (this computer only)", "127.0.0.1")
            index = self.network.findData(previous)
            if index != -1:
                self.network.setCurrentIndex(index)
            self.model = model
            self.model_name.setText(model)
            self.update_controls()
        self.show()
        self.raise_()
        self.activateWindow()

    def toggle_server(self):
        if self.server is not None:
            self.stop()
            return
        try:
            pref = self.parent().pref
            options = {
                "num_ctx": int(setting(pref, "context")),
                "num_predict": int(setting(pref, "output")),
                "temperature": float(setting(pref, "temperature")),
                "top_p": float(setting(pref, "top_p")),
                "top_k": int(setting(pref, "top_k")),
            }
            self.server = HostServer(self.network.currentData(), self.port.value(), self.model, options)
        except (OSError, ValueError) as error:
            self.status.setText(f"Could not start the server. {error}")
            return
        self.update_controls()
        self.address.setText(self.server.url)

    def update_controls(self):
        running = self.server is not None
        self.network.setEnabled(not running)
        self.port.setEnabled(not running)
        self.copy.setEnabled(running)
        self.toggle.setText("Stop Server" if running else "Start Server")
        self.toggle.setEnabled(running or bool(MODEL_NAME.fullmatch(self.model)))
        if running:
            self.status.setText("Server running. Paste the full address and model name into receive.py.")
        elif MODEL_NAME.fullmatch(self.model):
            self.status.setText("Keep Ollama running while you host this model.")
        else:
            self.status.setText("Choose an installed local model in EthanAI before starting the server.")

    def copy_address(self):
        self.address.selectAll()
        self.address.copy()

    def stop(self):
        if self.server is not None:
            self.server.stop()
            self.server = None
        self.address.clear()
        self.update_controls()


class Preferences(QDialog):
    def __init__(self, pref, parent):
        super().__init__(parent)
        self.setWindowTitle("EthanAI · Settings")
        self.resize(640, 580)
        self.pref = pref
        self.fields = {}
        layout = QVBoxLayout(self)
        layout.addWidget(label("Settings", "hero"))
        tabs = QTabWidget()
        layout.addWidget(tabs, 1)
        form = self.page(tabs, "Inference")
        self.add(form, "provider", "Inference location", ["LOCAL", "CLOUD", "REMOTE"])
        self.add(form, "remote", "Remote Ollama URL", tip="Use HTTPS for authenticated remote servers.")
        form.addRow(label(
            "1. Sign in at Ollama and create an API key.\n"
            "2. Paste it below, choose CLOUD as the inference location, and save.\n"
            "3. Choose a cloud model in the main window. If the model list is unavailable, "
            "enter its exact name from the Ollama Cloud catalog.", "hint", True))
        form.addRow(row(
            button("Get Ollama API key", lambda: QDesktopServices.openUrl(QUrl("https://ollama.com/settings/keys"))),
            button("Browse cloud models", lambda: QDesktopServices.openUrl(QUrl("https://ollama.com/search?c=cloud"))),
            None,
        ))
        self.cloud_token = self.token(form, "Ollama cloud API key")
        self.remote_token = self.token(form, "Remote API key")
        self.add(form, "model_LOCAL", "Default local model")
        self.add(form, "model_CLOUD", "Default cloud model")
        self.add(form, "model_REMOTE", "Default remote model")
        self.add(form, "system", "System prompt", "text")
        form = self.page(tabs, "Generation")
        for key, title, tip in [
            ("temperature", "Temperature", "Higher values favor more varied sampling; 0 is most deterministic."),
            ("top_p", "Top P", "Sampling probability mass, between 0 and 1."),
            ("top_k", "Top K", "Maximum candidate tokens considered per step. 0 uses Ollama defaults."),
            ("context", "Context window", "Maximum context tokens requested from Ollama. Model limits still apply."),
            ("output", "Maximum output tokens", "Generation cap in tokens."),
            ("seed", "Seed", "Use -1 for an unspecified seed."),
            ("gpu", "GPU layers", "Use -1 for Ollama’s default offloading, or 0 for CPU."),
            ("keepalive", "Keep alive", "Duration such as 30s, 5m, or 0 to unload after a request."),
        ]:
            self.add(form, key, title, tip=tip)
        self.add(form, "stream", "Stream responses", "check")
        form = self.page(tabs, "Appearance & data")
        self.add(form, "theme", "Theme", list(PALETTES))
        self.add(form, "accent", "Accent color")
        form.addRow("", button("Pick accent color", self.color))
        self.add(form, "font", "UI font size (px)")
        self.add(form, "storage", "Conversation storage folder")
        form.addRow("", button("Browse conversation storage", self.storage_folder))
        self.add(form, "models_dir", "Ollama models folder override")
        form.addRow("", button("Browse Ollama model folder", self.models_folder))
        self.add(form, "memory", "Include persistent memory in prompts", "check")
        self.add(form, "updates", "Check GitHub for updates on launch", "check")
        form = self.page(tabs, "Workspace")
        self.add(form, "agent_reads", "Allow the active editor file in local Agent requests", "check",
                 "Remote and cloud requests always ask before including the active file.")
        self.add(form, "agent_iterations", "Maximum proposed file changes per request")
        self.add(form, "agent_timeout", "Agent response timeout (seconds)")
        form.addRow(label("Agent proposals are reviewed before you apply them. Run commands in the terminal.", "hint", True))
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        controls.accepted.connect(self.save)
        controls.rejected.connect(self.reject)
        layout.addLayout(row(button("Reset defaults", self.reset), None, controls))
        self.fill()
        self.fields["provider"].currentTextChanged.connect(self.update_controls)
        self.update_controls()

    def page(self, tabs, name):
        body = QWidget()
        form = QFormLayout(body)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        form.setContentsMargins(14, 14, 14, 14)
        form.setHorizontalSpacing(20)
        form.setVerticalSpacing(12)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setWidget(body)
        tabs.addTab(scroll, name)
        return form

    def add(self, form, key, title, kind=None, tip=""):
        if isinstance(kind, list):
            widget = QComboBox()
            widget.addItems(kind)
        elif kind == "check":
            widget = QCheckBox()
        elif kind == "text":
            widget = QPlainTextEdit()
            widget.setMaximumHeight(100)
        else:
            widget = QLineEdit()
        widget.setToolTip(tip)
        self.fields[key] = widget
        form.addRow(title, widget)

    def token(self, form, title):
        edit = QLineEdit(placeholderText="Leave blank to keep the saved credential")
        edit.setEchoMode(QLineEdit.EchoMode.Password)
        clear = QCheckBox("Remove saved key")
        form.addRow(title, edit)
        form.addRow("", clear)
        return edit, clear

    def fill(self, defaults=False):
        for key, widget in self.fields.items():
            value = DEFAULTS[key] if defaults else setting(self.pref, key)
            if isinstance(widget, QComboBox):
                widget.setCurrentText(value)
            elif isinstance(widget, QCheckBox):
                widget.setChecked(is_true(value))
            elif isinstance(widget, QPlainTextEdit):
                widget.setPlainText(value)
            else:
                widget.setText(value)

    def update_controls(self):
        cloud = self.fields["provider"].currentText() == "CLOUD"
        for key in ("top_k", "seed", "gpu", "keepalive"):
            self.fields[key].setEnabled(not cloud)

    def reset(self):
        self.fill(True)

    def color(self):
        field = self.fields["accent"]
        color = QColorDialog.getColor(QColor(field.text()), self, "Select accent color")
        if color.isValid():
            field.setText(color.name())

    def browse(self, key):
        field = self.fields[key]
        directory = QFileDialog.getExistingDirectory(self, "Select folder", field.text() or str(data_path()))
        if directory:
            field.setText(directory)

    def storage_folder(self):
        self.browse("storage")

    def models_folder(self):
        self.browse("models_dir")

    def save(self):
        data = {}
        for key, widget in self.fields.items():
            if isinstance(widget, QComboBox):
                data[key] = widget.currentText()
            elif isinstance(widget, QCheckBox):
                data[key] = str(widget.isChecked()).lower()
            elif isinstance(widget, QPlainTextEdit):
                data[key] = widget.toPlainText()
            else:
                data[key] = widget.text().strip()
        try:
            bounds = {"temperature": (0, 2), "top_p": (0, 1), "top_k": (0, 1000),
                      "context": (512, 1048576), "output": (1, 1048576), "gpu": (-1, 4096),
                      "seed": (-1, 2**31 - 1), "font": (11, 23), "agent_timeout": (10, 900),
                      "agent_iterations": (1, 10)}
            for key, (low, high) in bounds.items():
                converter = float if key in {"temperature", "top_p"} else int
                try:
                    valid = low <= converter(data[key]) <= high
                except ValueError:
                    valid = False
                if not valid:
                    raise ValueError(f"{key.replace('_', ' ').title()} must be between {low} and {high}.")
            if int(data["output"]) >= int(data["context"]):
                raise ValueError("Maximum output tokens must be below the context window.")
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", data["accent"]):
                raise ValueError("Accent color must be a six-digit hex color.")
            if not re.fullmatch(r"0|-?\d+(?:ms|s|m|h)", data["keepalive"]):
                raise ValueError("Enter a keep-alive such as 0, 30s, or 5m.")
            if data["provider"] == "REMOTE" or data["remote"] != DEFAULTS["remote"]:
                Ollama(data["remote"], self.remote_token[0].text())
            if data["storage"]:
                from .core import Store
                Store(Path(data["storage"]))
            for target, (field, clear) in (("cloud", self.cloud_token),
                                            ("remote/" + data["remote"].rstrip("/"), self.remote_token)):
                if clear.isChecked() or field.text().strip():
                    credential(target, "" if clear.isChecked() else field.text().strip())
            for key, value in data.items():
                self.pref.setValue(key, value)
            self.pref.sync()
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Settings", str(error))
            return
        self.accept()


def latest_release(stop, emit):
    with session() as client:
        response = client.get(f"https://api.github.com/repos/{REPOSITORY}/releases/latest", timeout=(5, 15),
                              headers={"Accept": "application/vnd.github+json"})
        if response.status_code == 404:
            return None
        response.raise_for_status()
        release = response.json()
    return release if version_tuple(release["tag_name"]) > version_tuple(VERSION) else None


def verify_update(release, stop, emit):
    assets = {asset["name"]: asset for asset in release.get("assets", [])}
    filenames = ("EthanAI-Setup.exe", "SHA256SUMS.txt")
    prefix = f"https://github.com/{REPOSITORY}/releases/download/"
    urls = []
    for filename in filenames:
        url = assets.get(filename, {}).get("browser_download_url", "")
        if not url.startswith(prefix) or not url.endswith("/" + filename):
            raise ValueError(f"Release is missing a verified download URL for {filename}.")
        urls.append(url)
    folder = data_path() / "updates"
    folder.mkdir(parents=True, exist_ok=True)
    download = folder / f"EthanAI-{release['tag_name']}-Setup.exe"
    partial = download.with_suffix(".partial")
    with session() as client:
        checksum = client.get(urls[1], timeout=(5, 15))
        checksum.raise_for_status()
        expected = re.search(r"(?im)^([a-f0-9]{64})[ \t]+\*?EthanAI-Setup\.exe\s*$", checksum.text)
        if not expected:
            raise ValueError("The release checksum for the installer is missing.")
        digest = hashlib.sha256()
        try:
            with client.get(urls[0], timeout=(5, 30), stream=True) as response, partial.open("wb") as file:
                response.raise_for_status()
                for chunk in response.iter_content(chunk_size=256 * 1024):
                    if stop.is_set():
                        raise Cancelled()
                    digest.update(chunk)
                    file.write(chunk)
            if digest.hexdigest().casefold() != expected[1].casefold():
                raise ValueError("Installer SHA-256 did not match the published checksum.")
            partial.replace(download)
        finally:
            partial.unlink(missing_ok=True)
    return download
