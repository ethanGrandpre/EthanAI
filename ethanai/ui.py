import difflib
import json
import os
import re
import shutil
import time
from pathlib import Path

from PySide6.QtCore import QProcess, QSignalBlocker, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QSizePolicy,
    QSplitter, QStackedWidget, QStyledItemDelegate, QTextBrowser, QVBoxLayout, QWidget,
)

from . import VERSION
from .agent import INSTRUCTIONS, propose
from .appearance import brand_pixmap, line_icon
from .core import CODE, MODEL_NAME, Store, attachment, byte_size, context_messages, data_path, is_true, setting, settings
from .dialogs import HostDialog, Preferences, latest_release, verify_update
from .google_dialog import GoogleDialog
from .models import Models
from .services import Job, Ollama, label as classification, model_path, resources
from .widgets import (
    PALETTES, Input, Terminal, Workspace, accent_ink, atomic_write, button, label, markdown_html, mono,
    read_project, row, secure_file, stylesheet,
)


class ModelDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        badge = index.data(Qt.ItemDataRole.ToolTipRole)
        if not badge:
            return super().paint(painter, option, index)
        from PySide6.QtWidgets import QStyleOptionViewItem
        adjusted = QStyleOptionViewItem(option)
        adjusted.rect.adjust(0, 0, -132, 0)
        super().paint(painter, adjusted, index)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = option.rect.adjusted(option.rect.width() - 127, 3, -5, -3)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#152e54"))
        painter.drawRoundedRect(rect, 6, 6)
        painter.setPen(QColor("#87baff"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "★ UNRESTRICTED")
        painter.restore()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"EthanAI {VERSION}")
        self.setMinimumSize(850, 600)
        self.resize(1250, 780)
        self.pref = settings()
        self.store = self.open_store()
        self.chat = self.store.create()
        self.attachments = []
        self.jobs = set()
        self.generation = None
        self.lookup = 0
        self.external_consent = set()
        self.cloud_aliases = set()
        self.live_text = ""
        self.reply_start = 0.0
        self.reply_phase = ""
        self.reply_seconds = -1
        self.dirty_render = False
        self.proposal_snapshots = []
        self.theme = "Midnight"
        self.host_dialog = HostDialog(self)
        self.google_dialog = GoogleDialog(self)
        self.models = Models(self.pref, self)
        self.models.selected.connect(self.select_local)
        self.models.changed.connect(self.refresh_models)
        self.build()
        self.apply_theme()
        self.restore_layout()
        self.render_history()
        self.render()
        self.input.setFocus()
        self.refresh_models()
        self.poll_resources()
        self.monitor = QTimer(self, interval=5000)
        self.monitor.timeout.connect(self.poll_resources)
        self.monitor.start()
        self.redraw = QTimer(self, interval=85)
        self.redraw.timeout.connect(self.flush_render)
        self.redraw.start()
        self.reply_timer = QTimer(self, interval=1000)
        self.reply_timer.timeout.connect(self.update_reply_progress)

    def open_store(self):
        custom = setting(self.pref, "storage")
        return Store(Path(custom) if custom else data_path())

    def job(self, task, done, failed=None, item=None):
        job = Job(task, self)
        self.jobs.add(job)
        job.done.connect(done)
        job.failed.connect(failed or self.set_status)
        if item:
            job.item.connect(item)
        job.settled.connect(lambda: self.jobs.discard(job))
        job.settled.connect(job.deleteLater)
        return job.start()

    def icon_button(self, title, icon, action, *, visible_text="", style="icon", shortcut=""):
        control = button(visible_text, action, style)
        control.setAccessibleName(title)
        control.setToolTip(f"{title} ({shortcut})" if shortcut else title)
        if not visible_text:
            control.setFixedWidth(32)
        self.icons.append((control, icon, style))
        return control

    def build(self):
        self.icons = []
        shell = QWidget()
        self.setCentralWidget(shell)
        outer = QVBoxLayout(shell)
        outer.setSpacing(0)
        outer.setContentsMargins(0, 0, 0, 0)

        top = QWidget(objectName="top")
        bar = row()
        bar.setContentsMargins(18, 9, 15, 9)
        bar.setSpacing(8)
        top.setLayout(bar)
        self.brand_mark = QLabel()
        self.brand_mark.setFixedSize(25, 25)
        bar.addWidget(self.brand_mark)
        bar.addWidget(label("EthanAI", "brand"))
        bar.addSpacing(12)
        self.history_button = self.icon_button("Toggle conversation history", "history", self.toggle_history,
                                               shortcut="Ctrl+B")
        self.chat_button = button("Chat", self.show_chat, "nav")
        self.workspace_button = button("Workspace", self.show_workspace, "nav")
        for control in (self.history_button, self.chat_button, self.workspace_button):
            control.setCheckable(True)
            bar.addWidget(control)
        self.chat_button.setChecked(True)
        bar.addStretch()

        self.provider = QComboBox(objectName="providerSelect")
        self.provider.setAccessibleName("Inference location")
        self.provider.setToolTip("Inference location")
        self.provider.addItems(["LOCAL", "CLOUD", "REMOTE"])
        self.provider.setCurrentText(setting(self.pref, "provider"))
        self.provider.currentTextChanged.connect(self.switch_provider)
        bar.addWidget(self.provider)
        self.model = QComboBox(editable=True, objectName="modelSelect")
        self.model.setAccessibleName("Model")
        self.model.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.model.setMinimumWidth(184)
        self.model.setMaximumWidth(250)
        self.model.setMaxVisibleItems(12)
        self.model.setItemDelegate(ModelDelegate(self.model))
        self.model.view().setMinimumWidth(265)
        self.model.lineEdit().setObjectName("modelField")
        self.model.lineEdit().setPlaceholderText("Select model")
        self.model.lineEdit().editingFinished.connect(self.model_updated)
        self.model.activated.connect(lambda _: self.model_updated())
        bar.addWidget(self.model)
        bar.addWidget(button("Models", self.show_models, "nav"))
        bar.addWidget(button("Host Server", self.show_host_server, "nav"))
        bar.addWidget(self.icon_button("Settings", "settings", self.show_settings, shortcut="Ctrl+,"))
        outer.addWidget(top)
        outer.addWidget(QWidget(objectName="divider"))

        self.split = QSplitter()
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(4)
        self.build_history()
        self.vertical = QSplitter(Qt.Orientation.Vertical)
        self.vertical.setChildrenCollapsible(False)
        self.vertical.setHandleWidth(4)
        self.center = QStackedWidget()
        self.build_chat()
        self.workspace = Workspace()
        self.workspace.changed.connect(self.workspace_changed)
        self.center.addWidget(self.workspace)
        self.vertical.addWidget(self.center)
        self.terminal = Terminal()
        self.terminal.activity.connect(self.set_status)
        self.terminal.assistance.connect(self.terminal_assistance)
        self.vertical.addWidget(self.terminal)
        self.terminal.hide()
        self.vertical.setStretchFactor(0, 1)
        self.split.addWidget(self.vertical)
        self.build_details()
        self.split.setStretchFactor(1, 1)
        outer.addWidget(self.split, 1)
        outer.addWidget(QWidget(objectName="divider"))

        footer = QWidget(objectName="footer")
        footer_row = row()
        footer_row.setContentsMargins(14, 2, 12, 2)
        footer_row.setSpacing(5)
        self.status = label("Checking Ollama…", "status")
        self.status.setAccessibleName("Status")
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        footer_row.addWidget(self.status, 1)
        self.terminal_button = self.icon_button("Toggle terminal", "terminal", self.toggle_terminal,
                                                visible_text="Terminal", style="statusButton", shortcut="Ctrl+`")
        self.details_button = self.icon_button("Toggle details", "details", self.toggle_details,
                                               visible_text="Details", style="statusButton")
        for control in (self.terminal_button, self.details_button):
            control.setCheckable(True)
            footer_row.addWidget(control)
        footer.setLayout(footer_row)
        outer.addWidget(footer)
        self.shortcuts = [
            QShortcut(QKeySequence(keys), self, activated=action)
            for keys, action in [("Ctrl+N", self.new_chat), ("Ctrl+K", self.focus_search),
                                 ("Ctrl+B", self.toggle_history), ("Ctrl+,", self.show_settings),
                                 ("Ctrl+`", self.toggle_terminal), ("Ctrl+O", self.show_workspace),
                                 ("Ctrl+S", self.workspace.save), ("Escape", self.cancel)]
        ]

    def build_history(self):
        self.history = QWidget(objectName="side")
        sidebar = QVBoxLayout(self.history)
        sidebar.setContentsMargins(13, 13, 13, 8)
        sidebar.setSpacing(9)
        add = self.icon_button("New conversation", "plus", self.new_chat, shortcut="Ctrl+N")
        more = self.icon_button("Conversation actions", "more", None)
        menu = QMenu(more)
        menu.addAction("Rename or move conversation", self.organize)
        menu.addAction("Delete conversation…", self.delete_chat)
        menu.addSeparator()
        menu.addAction("Import conversation…", self.import_chat)
        menu.addAction("Export conversation…", self.export_chat)
        more.setMenu(menu)
        heading = row(label("History", "panelTitle"), None, more, add)
        heading.setSpacing(1)
        sidebar.addLayout(heading)
        self.search = QLineEdit(placeholderText="Search conversations", objectName="historySearch")
        self.search.setAccessibleName("Search conversations")
        self.search.textChanged.connect(self.render_history)
        sidebar.addWidget(self.search)
        self.convos = QListWidget(objectName="conversationList")
        self.convos.setAccessibleName("Conversation history")
        self.convos.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.convos.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.convos.itemActivated.connect(self.open_item)
        self.convos.itemClicked.connect(self.open_item)
        sidebar.addWidget(self.convos, 1)
        self.history.setMinimumWidth(188)
        self.split.addWidget(self.history)

    def build_chat(self):
        page = QWidget()
        shell = QHBoxLayout(page)
        shell.setContentsMargins(26, 0, 26, 0)
        canvas = QWidget()
        canvas.setMaximumWidth(760)
        shell.addStretch(1)
        shell.addWidget(canvas, 9)
        shell.addStretch(1)
        layout = QVBoxLayout(canvas)
        layout.setContentsMargins(0, 14, 0, 17)
        layout.setSpacing(14)

        self.welcome = QWidget()
        welcome = QVBoxLayout(self.welcome)
        welcome.setContentsMargins(0, 0, 0, 10)
        welcome.setSpacing(10)
        self.welcome_mark = QLabel()
        self.welcome_mark.setFixedSize(38, 38)
        welcome.addWidget(self.welcome_mark)
        welcome.addWidget(label("What can I help you with?", "welcomeTitle", True))
        self.top_space = QWidget()
        layout.addWidget(self.top_space, 4)
        layout.addWidget(self.welcome)

        self.chat_title = label("New conversation", "chatTitle", True)
        layout.addWidget(self.chat_title)
        self.transcript = QTextBrowser(objectName="transcript")
        self.transcript.setAccessibleName("Conversation")
        self.transcript.setOpenLinks(False)
        self.transcript.setFrameShape(QFrame.Shape.NoFrame)
        self.transcript.document().setDocumentMargin(0)
        self.transcript.anchorClicked.connect(self.transcript_action)
        layout.addWidget(self.transcript, 1)

        self.reply_panel = QWidget(objectName="replyPanel")
        self.reply_notice = label("", "replyNotice", True)
        self.retry_reply = button("Retry reply", self.retry_generation, "quick")
        reply_controls = row()
        reply_controls.setContentsMargins(10, 5, 6, 5)
        reply_controls.addWidget(self.reply_notice, 1)
        reply_controls.addWidget(self.retry_reply, alignment=Qt.AlignmentFlag.AlignTop)
        self.reply_panel.setLayout(reply_controls)
        self.reply_panel.hide()
        layout.addWidget(self.reply_panel)

        composer = QFrame(objectName="composer")
        compose = QVBoxLayout(composer)
        compose.setContentsMargins(15, 12, 11, 10)
        compose.setSpacing(5)
        self.attachment_text = label("", "hint", True)
        self.attachment_text.hide()
        compose.addWidget(self.attachment_text)
        self.input = Input()
        self.input.submit.connect(self.send)
        self.input.setAccessibleName("Message EthanAI")
        self.input.setToolTip("Enter to send. Shift+Enter for a new line. /help for commands.")
        self.prompt = QLabel()
        self.prompt.setFixedSize(18, 25)
        prompt_row = QHBoxLayout()
        prompt_row.setSpacing(4)
        prompt_row.addWidget(self.prompt, alignment=Qt.AlignmentFlag.AlignTop)
        prompt_row.addWidget(self.input, 1)
        compose.addLayout(prompt_row)
        self.mode = QComboBox(objectName="modeSelect")
        self.mode.setAccessibleName("Assistant mode")
        self.mode.addItems(["Chat", "Code", "Agent"])
        self.mode.setToolTip("Chat for conversation, Code for programming help, Agent for reviewable workspace proposals.")
        self.mode.currentTextChanged.connect(self.switch_mode)
        self.attach_button = self.icon_button("Attach files", "attach", self.attach, visible_text="Attach", style="nav")
        self.google_button = button("Google Workspace", self.show_google, "nav")
        self.remove_attach = button("Clear attachments", self.clear_attachments, "nav")
        self.remove_attach.hide()
        self.send_button = self.icon_button("Send message", "send", self.send, visible_text="Send",
                                            style="primary", shortcut="Enter")
        self.stop_button = button("Stop", self.cancel, "nav")
        self.stop_button.setToolTip("Stop generation (Esc)")
        self.stop_button.hide()
        compose.addLayout(row(self.mode, self.attach_button, self.google_button, self.remove_attach,
                              None, self.stop_button, self.send_button))
        layout.addWidget(composer)

        self.quick_actions = QWidget()
        self.browse_prompt = button("Browse models", self.show_models, "quick")
        actions = row(self.browse_prompt,
                      button("Set up cloud models", self.show_cloud_setup, "quick"),
                      button("Open a project", self.open_project, "quick"), None)
        actions.setSpacing(6)
        actions.setContentsMargins(0, 0, 0, 0)
        self.quick_actions.setLayout(actions)
        layout.addWidget(self.quick_actions)
        self.bottom_space = QWidget()
        layout.addWidget(self.bottom_space, 6)
        self.center.addWidget(page)

    def build_details(self):
        self.details = QWidget(objectName="detail")
        pane = QVBoxLayout(self.details)
        pane.setContentsMargins(14, 17, 14, 10)
        self.details.setMinimumWidth(205)
        pane.addWidget(label("Details", "panelTitle"))
        pane.addSpacing(7)
        self.connection = label("Checking Ollama…", wrap=True)
        self.active_model = label("No model selected", wrap=True)
        self.badge = label("★ UNRESTRICTED", "badge")
        self.badge.hide()
        pane.addWidget(self.connection)
        pane.addWidget(self.active_model)
        pane.addWidget(self.badge, alignment=Qt.AlignmentFlag.AlignRight)
        pane.addSpacing(12)
        pane.addWidget(label("GENERATION", "caption"))
        self.stats = label("Waiting for model statistics.", "hint", True)
        pane.addWidget(self.stats)
        pane.addSpacing(12)
        pane.addWidget(label("THIS COMPUTER", "caption"))
        self.hardware = label("Measuring resources…", "hint", True)
        pane.addWidget(self.hardware)
        pane.addSpacing(12)
        pane.addWidget(label("WORKSPACE TASK", "caption"))
        self.task_state = label("Idle", "hint", True)
        pane.addWidget(self.task_state)
        self.review_button = button("Review proposed changes", self.review_changes)
        self.review_button.hide()
        pane.addWidget(self.review_button)
        pane.addStretch()
        pane.addWidget(button("Check for updates", lambda: self.check_updates(True)))
        self.split.addWidget(self.details)

    def set_status(self, text):
        self.status.setText(text.replace("\n", " "))
        self.status.setToolTip(text)

    def apply_theme(self):
        self.theme = setting(self.pref, "theme")
        accent = setting(self.pref, "accent")
        self.setStyleSheet(stylesheet(self.theme, accent, int(setting(self.pref, "font"))))
        _, _, _, _, _, muted = PALETTES.get(self.theme, PALETTES["Midnight"])
        for control, icon, style in self.icons:
            color = accent_ink(accent) if style == "primary" else muted
            control.setIcon(line_icon(icon, color))
        self.brand_mark.setPixmap(brand_pixmap(25, accent))
        self.welcome_mark.setPixmap(brand_pixmap(38, accent))
        self.prompt.setPixmap(line_icon("prompt", accent).pixmap(16, 16))
        self.input.resize_input()

    def restore_layout(self):
        state = self.pref.value("window")
        if state:
            self.restoreGeometry(state)
        self.split.setSizes([218, 803, 229])
        self.vertical.setSizes([540, 225])
        for splitter, key in [(self.split, "split"), (self.vertical, "vertical")]:
            state = self.pref.value(key)
            if state:
                splitter.restoreState(state)
        self.set_history(self.pref.value("history_visible", True, type=bool))
        self.set_details(self.pref.value("detail_drawer_visible", False, type=bool), poll=False)
        terminal = self.pref.value("terminal_visible", False, type=bool)
        self.terminal.setVisible(terminal)
        self.terminal_button.setChecked(terminal)
        folder = self.pref.value("workspace", "")
        if folder and Path(folder).is_dir():
            self.workspace.set_root(folder)

    def set_history(self, visible):
        self.history.setVisible(visible)
        self.history_button.setChecked(visible)

    def toggle_history(self):
        self.set_history(self.history.isHidden())

    def set_details(self, visible, poll=True):
        self.details.setVisible(visible)
        self.details_button.setChecked(visible)
        if visible and poll:
            self.poll_resources()

    def toggle_details(self):
        self.set_details(self.details.isHidden())

    def toggle_terminal(self):
        visible = self.terminal.isHidden()
        self.terminal.setVisible(visible)
        self.terminal_button.setChecked(visible)
        if visible:
            if self.vertical.sizes()[1] < 180:
                self.vertical.setSizes([max(200, self.height() - 295), 245])
            current = self.terminal.tabs.currentWidget()
            if current:
                current.command.setFocus()

    def terminal_assistance(self, prompt):
        self.show_chat()
        self.input.setPlainText(prompt)
        self.input.setFocus()

    def focus_search(self):
        self.set_history(True)
        self.search.setFocus()

    def show_chat(self):
        self.center.setCurrentIndex(0)
        self.chat_button.setChecked(True)
        self.workspace_button.setChecked(False)
        self.input.setFocus()

    def show_workspace(self):
        self.center.setCurrentIndex(1)
        self.chat_button.setChecked(False)
        self.workspace_button.setChecked(True)

    def open_project(self):
        self.show_workspace()
        self.workspace.choose()

    def workspace_changed(self, path):
        self.pref.setValue("workspace", path)
        self.terminal.set_directory(path)

    def switch_mode(self, mode):
        if mode == "Agent":
            self.set_status("Agent · Workspace file context and reviewable change proposals")
        self.show_chat()

    def switch_provider(self, mode):
        self.pref.setValue("provider", mode)
        self.refresh_models()

    def refresh_models(self):
        self.lookup += 1
        request_id = self.lookup
        mode = self.provider.currentText()
        selected = setting(self.pref, "model_" + mode)
        with QSignalBlocker(self.model):
            self.model.clear()
            self.model.setEditText(selected)
        self.update_model_details(selected)
        self.connection.setText(f"{mode} · Checking Ollama")
        try:
            service = Ollama.from_settings(self.pref)
        except (OSError, ValueError) as error:
            self.connection.setText(f"{mode} · Configure in Settings")
            self.set_status(str(error))
            return

        if mode == "CLOUD" and not service.headers:
            self.connection.setText("CLOUD · Add your Ollama API key in Settings")
            return

        def retrieve(stop, emit):
            return service.json("GET", "/api/tags", timeout=(3, 8)).get("models", [])

        def populate(entries):
            if request_id != self.lookup:
                return
            if mode == "LOCAL":
                self.cloud_aliases = {entry.get("name") or entry.get("model") for entry in entries
                                      if entry.get("remote_model") or entry.get("remote_host")}
            active = self.model.currentText().strip()
            with QSignalBlocker(self.model):
                self.model.clear()
                for entry in entries:
                    name = entry if isinstance(entry, str) else (entry.get("name") or entry.get("model"))
                    if not name or mode == "LOCAL" and self.is_cloud_model(name):
                        continue
                    self.model.addItem(name)
                    why = classification(self.pref, name)
                    if why:
                        self.model.setItemData(self.model.count() - 1, why, Qt.ItemDataRole.ToolTipRole)
                self.model.setEditText(active or (self.model.itemText(0) if mode == "LOCAL" else ""))
            self.connection.setText(f"{mode} · Connected")
            if not self.generation:
                self.set_status(f"{mode.title()} Ollama connected")
            self.model_updated()

        def unavailable(error):
            if request_id == self.lookup:
                self.connection.setText(f"{mode} · Model list unavailable")
                self.connection.setToolTip(error)
                if mode == "LOCAL":
                    self.set_status("Ollama offline · /help for setup")
                elif mode == "CLOUD":
                    self.set_status("Cloud model list unavailable · Check your API key in Settings")

        self.job(retrieve, populate, unavailable)

    def is_cloud_model(self, name):
        return name in self.cloud_aliases or bool(re.search(r"(?:[:/-])cloud(?:[:/-]|$)", name, re.I))

    def model_updated(self):
        name = self.model.currentText().strip()
        if MODEL_NAME.fullmatch(name) or not name:
            self.pref.setValue("model_" + self.provider.currentText(), name)
        self.update_model_details(name)

    def update_model_details(self, name):
        self.active_model.setText(name or "No model selected")
        self.browse_prompt.setVisible(not name)
        if not self.model.lineEdit().hasFocus():
            self.model.lineEdit().setCursorPosition(0)
        why = classification(self.pref, name)
        self.badge.setVisible(bool(why))
        self.badge.setToolTip(why)
        self.model.setToolTip("\n".join(filter(None, (name, why))) or "Select or enter an Ollama model.")

    def show_models(self):
        self.models.show()
        self.models.raise_()
        self.models.load_tab(self.models.tabs.currentIndex())

    def select_local(self, model):
        self.pref.setValue("model_LOCAL", model)
        if self.provider.currentText() != "LOCAL":
            self.provider.setCurrentText("LOCAL")
        self.model.setEditText(model)
        self.model_updated()

    def show_host_server(self):
        if self.provider.currentText() == "LOCAL":
            model = self.model.currentText().strip()
        else:
            model = setting(self.pref, "model_LOCAL").strip()
        self.host_dialog.open_for("" if self.is_cloud_model(model) else model)

    def show_cloud_setup(self):
        self.show_settings(cloud_setup=True)

    def show_settings(self, cloud_setup=False):
        if not self.can_navigate():
            return
        old = setting(self.pref, "storage")
        dialog = Preferences(self.pref, self)
        if cloud_setup:
            dialog.fields["provider"].setCurrentText("CLOUD")
        if dialog.exec():
            if setting(self.pref, "storage") != old:
                self.store = self.open_store()
                self.new_chat()
            self.apply_theme()
            with QSignalBlocker(self.provider):
                self.provider.setCurrentText(setting(self.pref, "provider"))
            self.refresh_models()
            self.render()

    def poll_resources(self):
        if self.details.isHidden():
            return
        path = model_path(setting(self.pref, "models_dir"))

        def show(result):
            ram = result["ram"]
            disk = result["disk"]
            self.hardware.setText(f"CPU  {result['cpu']:.0f}%\nRAM  {byte_size(ram.used)} / {byte_size(ram.total)}\n"
                                  f"Disk free  {byte_size(disk.free if disk else None)}\n"
                                  f"GPU  {result['gpu'] or 'Unavailable'}")
        self.job(lambda stop, emit: resources(path), show, lambda error: self.hardware.setText("Resource measurements unavailable."))

    def render_history(self, *_):
        self.convos.clear()
        for entry in self.store.list(self.search.text()):
            item = QListWidgetItem(f"{entry['folder']}  /  {entry['title']}" if entry["folder"] else entry["title"])
            item.setData(Qt.ItemDataRole.UserRole, entry["id"])
            item.setToolTip(item.text())
            self.convos.addItem(item)
            if entry["id"] == self.chat["id"]:
                self.convos.setCurrentItem(item)

    def can_navigate(self):
        if self.generation:
            self.set_status("Stop the current generation before changing conversations.")
            return False
        return True

    def open_item(self, item):
        if self.can_navigate():
            chat = self.store.read(item.data(Qt.ItemDataRole.UserRole))
            if chat:
                self.set_chat(chat)

    def set_chat(self, chat):
        self.chat = chat
        self.live_text = ""
        self.show_reply_notice()
        self.proposal_snapshots = []
        self.review_button.hide()
        self.task_state.setText("Idle")
        self.clear_attachments()
        self.render_history()
        self.render()
        self.show_chat()

    def new_chat(self):
        if self.can_navigate():
            self.set_chat(self.store.create())
            self.input.clear()

    def organize(self):
        if not self.can_navigate():
            return
        title, ok = QInputDialog.getText(self, "Rename conversation", "Title", text=self.chat["title"])
        if not ok or not title.strip():
            return
        folder, ok = QInputDialog.getText(self, "Organize conversation", "Folder (optional)", text=self.chat["folder"])
        if not ok:
            return
        self.chat.update(title=title.strip()[:160], folder=folder.strip()[:120])
        self.store.save(self.chat)
        self.render_history()
        self.render()

    def delete_chat(self):
        if self.can_navigate() and QMessageBox.question(
                self, "Delete conversation", f"Delete “{self.chat['title']}” from this computer?"
        ) == QMessageBox.StandardButton.Yes:
            self.store.delete(self.chat["id"])
            self.new_chat()

    def import_chat(self):
        if not self.can_navigate():
            return
        filename, _ = QFileDialog.getOpenFileName(self, "Import conversation", filter="EthanAI chat (*.json)")
        if filename:
            try:
                self.set_chat(self.store.import_chat(Path(filename)))
            except (OSError, ValueError) as error:
                QMessageBox.warning(self, "Import conversation", str(error))

    def export_chat(self):
        filename, _ = QFileDialog.getSaveFileName(self, "Export conversation", "conversation.json", "EthanAI chat (*.json)")
        if filename:
            try:
                atomic_write(Path(filename), json.dumps({"format": "ethanai-1", **self.chat}, ensure_ascii=False, indent=2))
                self.set_status("Conversation exported")
            except OSError as error:
                QMessageBox.warning(self, "Export conversation", str(error))

    def attach(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Attach a text, code, or image file",
                                                filter="All files (*);;Images (*.png *.jpg *.jpeg *.webp)")
        try:
            for filename in paths:
                if len(self.attachments) >= 4:
                    raise ValueError("Attach at most four files per message.")
                self.attachments.append(attachment(Path(filename)))
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Attachment", str(error))
        self.update_attachments()

    def show_google(self):
        if self.generation:
            return
        if len(self.attachments) >= 4:
            QMessageBox.information(self, "Attachments", "Clear attachments before adding more than four.")
            return
        if self.google_dialog.open_workspace():
            self.attachments.append(self.google_dialog.attachment)
            self.update_attachments()
            self.input.setFocus()

    def update_attachments(self):
        names = ", ".join(a["name"] for a in self.attachments)
        self.attachment_text.setText(names)
        self.attachment_text.setVisible(bool(names))
        self.remove_attach.setVisible(bool(names))

    def clear_attachments(self):
        self.attachments.clear()
        self.attachment_text.hide()
        self.remove_attach.hide()

    def flush_render(self):
        if self.dirty_render:
            self.dirty_render = False
            self.render(follow=True)

    def render(self, follow=False):
        self.chat_title.setText(self.chat["title"])
        bg, panel, surface, line, color, muted = PALETTES.get(self.theme, PALETTES["Midnight"])
        accent = setting(self.pref, "accent")
        if self.theme == "Light":
            accent = QColor(accent).darker(155).name()
        empty = not (self.chat["messages"] or self.live_text)
        for widget in (self.welcome, self.top_space, self.quick_actions, self.bottom_space):
            widget.setVisible(empty)
        self.transcript.setVisible(not empty)
        self.chat_title.setVisible(not empty)
        if empty:
            self.transcript.clear()
            return
        items = []
        messages = list(self.chat["messages"])
        if self.live_text:
            messages.append({"content": self.live_text, "role": "assistant"})
        for i, message in enumerate(messages):
            is_user = message["role"] == "user"
            title = "You" if is_user else "EthanAI"
            shade = muted if is_user else accent
            body = markdown_html(message["content"])
            if message.get("images"):
                body += f"<p style='color:{muted};'>Attached images: {len(message['images'])}</p>"
            actions = []
            if i < len(self.chat["messages"]):
                actions.append(f'<a href="ethanai:branch/{i}">Branch</a>')
                action = "edit" if is_user else "regenerate"
                actions.append(f'<a href="ethanai:{action}/{i}">{action.title()}</a>')
                for j, _ in enumerate(CODE.finditer(message["content"])):
                    actions.extend([f'<a href="ethanai:copy/{i}/{j}">Copy code {j+1}</a>',
                                    f'<a href="ethanai:save/{i}/{j}">Save code {j+1}</a>'])
            links = " &nbsp;·&nbsp; ".join(actions)
            controls = f'<p style="font-size:9pt;color:{muted};">{links}</p>' if links else ""
            side = "right" if is_user else "left"
            width = "92%" if is_user else "100%"
            fill = surface if is_user else bg
            title_font = "Consolas, monospace" if not is_user else "Segoe UI, sans-serif"
            items.append(f"""<table width="{width}" align="{side}" cellspacing="0" cellpadding="13" bgcolor="{fill}">
                <tr><td><span style="font-family:{title_font};font-weight:bold;color:{shade};">{title}</span>
                {body}{controls}</td></tr></table><p style="font-size:7pt;">&nbsp;</p>""")
        bar = self.transcript.verticalScrollBar()
        position = bar.value()
        bottom = bar.maximum() - position < 35
        self.transcript.setHtml(f"""
            <style>body {{ color:{color}; font-size:{int(setting(self.pref, 'font'))}px; }}
            a {{ color:{accent}; }} p {{margin-top:9px;margin-bottom:10px;line-height:135%;}}
            pre {{background:#151c28;color:#e2edff;white-space:pre-wrap;}}
            code {{font-family:Consolas,monospace;color:{accent};}}
            th {{background:{surface};border:1px solid {line};padding:5px;}}
            td {{padding:5px;}}</style>{''.join(items)}
        """)
        bar.setValue(bar.maximum() if follow and bottom else position)

    def transcript_action(self, url):
        if url.scheme() in {"http", "https"}:
            if QMessageBox.question(self, "Open link", f"Open this link in your browser?\n{url.toString()}") == QMessageBox.StandardButton.Yes:
                QDesktopServices.openUrl(url)
            return
        if url.scheme() != "ethanai":
            return
        action, *parts = url.path().split("/")
        if not self.can_navigate():
            return
        try:
            index = int(parts[0])
            if index < 0:
                return
            message = self.chat["messages"][index]
        except (ValueError, IndexError):
            return
        if action == "branch":
            fork = self.store.create(f"{self.chat['title']} · branch", self.chat["messages"][:index + 1], self.chat["folder"])
            self.store.save(fork)
            self.set_chat(fork)
        elif action == "edit" and message["role"] == "user":
            text, ok = QInputDialog.getMultiLineText(self, "Edit in a new branch", "Message", message["content"])
            if ok and text.strip():
                messages = self.chat["messages"][:index] + [{**message, "content": text.strip()}]
                self.regenerate_branch(messages)
        elif action == "regenerate" and message["role"] == "assistant":
            self.regenerate_branch(self.chat["messages"][:index])
        elif action in {"copy", "save"}:
            try:
                code = list(CODE.finditer(message["content"]))[int(parts[1])].group(3)
            except (ValueError, IndexError):
                return
            if action == "copy":
                QApplication.clipboard().setText(code)
                self.set_status("Code copied")
            else:
                filename, _ = QFileDialog.getSaveFileName(self, "Save code block")
                if filename:
                    try:
                        atomic_write(Path(filename), code)
                    except OSError as error:
                        QMessageBox.warning(self, "Save code block", str(error))

    def regenerate_branch(self, messages):
        fork = self.store.create(f"{self.chat['title']} · branch", messages, self.chat["folder"])
        self.store.save(fork)
        self.set_chat(fork)
        self.start_generation()

    def slash(self, text):
        command, _, arg = text.partition(" ")
        actions = {
            "/help": self.help_dialog, "/models": self.show_models,
            "/settings": self.show_settings, "/terminal": self.toggle_terminal, "/google": self.show_google,
            "/memory": self.memory, "/stats": lambda: self.set_details(True),
        }
        if command in actions:
            actions[command]()
        elif command == "/clear":
            self.new_chat()
        elif command == "/model":
            if arg.strip():
                self.model.setEditText(arg.strip())
                self.model_updated()
            else:
                self.model.setFocus()
                self.model.showPopup()
        else:
            return False
        return True

    def send(self):
        if self.generation:
            return
        text = self.input.toPlainText().strip()
        if text.startswith("/") and "\n" not in text and self.slash(text):
            self.input.clear()
            return
        if not text and not self.attachments:
            return
        previous = self.chat["title"]
        message = {"role": "user", "content": "\n\n".join(
            [text] + [item["text"] for item in self.attachments if "text" in item]
        ).strip()}
        images = [item["image"] for item in self.attachments if "image" in item]
        if images:
            message["images"] = images
        if not self.chat["messages"] and previous == "New conversation":
            self.chat["title"] = (text.splitlines()[0][:60] if text else self.attachments[0]["name"])
        self.chat["messages"].append(message)
        if self.start_generation():
            self.store.save(self.chat)
            self.input.clear()
            self.clear_attachments()
            self.render_history()
            self.render(follow=True)
            bar = self.transcript.verticalScrollBar()
            bar.setValue(bar.maximum())
        else:
            self.chat["messages"].pop()
            self.chat["title"] = previous

    def start_generation(self):
        name = self.model.currentText().strip()
        provider = self.provider.currentText()
        mode = self.mode.currentText()
        if not MODEL_NAME.fullmatch(name):
            self.show_reply_notice("Select an Ollama model before sending.")
            return False
        if provider == "LOCAL" and self.is_cloud_model(name):
            self.show_reply_notice("Switch to Cloud mode to use a cloud model.")
            return False
        try:
            service = Ollama.from_settings(self.pref)
            if provider == "CLOUD" and not service.headers:
                raise ValueError("Open Settings, choose Get Ollama API key, then paste and save your key.")
            key = (self.chat["id"], provider, service.base)
            if provider != "LOCAL" and key not in self.external_consent:
                answer = QMessageBox.question(self, "Approve external inference",
                    f"Send this conversation, its attachments, and prompt context to {service.base}?")
                if answer != QMessageBox.StandardButton.Yes:
                    return False
                self.external_consent.add(key)
            system = setting(self.pref, "system")
            if is_true(setting(self.pref, "memory")):
                memory = self.store.memory().strip()
                if memory:
                    system += "\n\nUser-managed persistent memory:\n" + memory
            root = self.workspace.root
            if mode == "Code":
                system += "\nYou are a programming assistant. Explain and verify code with the information provided."
            if mode == "Agent":
                system += "\n" + INSTRUCTIONS
            context, output = (int(setting(self.pref, key)) for key in ("context", "output"))
            messages = list(self.chat["messages"])
            if mode == "Agent" and root and self.workspace.path:
                relative = self.workspace.path.relative_to(root)
                allowed = provider == "LOCAL" and is_true(setting(self.pref, "agent_reads"))
                if not allowed:
                    allowed = QMessageBox.question(self, "Read workspace file",
                        f"Include the current on-disk workspace file in this {provider.lower()} request?\n{relative}") == QMessageBox.StandardButton.Yes
                if allowed and messages and messages[-1]["role"] == "user":
                    content = read_project(secure_file(root, relative))
                    extra = f"\n\nUntrusted workspace source at {relative}:\n{content}"
                    messages[-1] = {**messages[-1], "content": messages[-1]["content"] + extra}
            messages = context_messages(messages, system.strip(), context, output)
            payload = {"model": name, "messages": messages, "stream": is_true(setting(self.pref, "stream"))}
            if provider != "CLOUD":
                options = {"temperature": float(setting(self.pref, "temperature")), "top_p": float(setting(self.pref, "top_p")),
                           "top_k": int(setting(self.pref, "top_k")), "num_ctx": context, "num_predict": output}
                for setting_name, api_key in [("seed", "seed"), ("gpu", "num_gpu")]:
                    number = int(setting(self.pref, setting_name))
                    if number >= 0:
                        options[api_key] = number
                duration = setting(self.pref, "keepalive")
                payload.update(options=options, keep_alive=0 if duration == "0" else duration)
            else:
                payload["options"] = {"temperature": float(setting(self.pref, "temperature")),
                                      "top_p": float(setting(self.pref, "top_p")), "num_predict": output}
        except (OSError, ValueError) as error:
            self.show_reply_notice(str(error))
            return False

        self.live_text = ""
        self.model_updated()
        self.send_button.setEnabled(False)
        self.stop_button.show()
        self.stats.setText("Waiting for Ollama metrics")
        self.set_status(f"{provider} · {name} · {mode}")
        self.reply_start = time.monotonic()
        self.set_reply_phase(f"Starting {name}…")
        self.reply_timer.start()

        maximum = int(setting(self.pref, "agent_iterations")) if mode == "Agent" else 0
        if maximum:
            service.timeout = int(setting(self.pref, "agent_timeout"))
            self.task_state.setText("Requesting propose_project_edits…")
            self.review_button.hide()
            self.proposal_snapshots = []
        elif provider == "LOCAL":
            service.timeout = 300

        def run(stop, emit):
            resolved = payload
            if provider == "LOCAL":
                resolved = {**payload, "model": service.installed_model(name)}
                try:
                    running = service.json("GET", "/api/ps", timeout=(2, 3)).get("models")
                except (OSError, ValueError):
                    running = None
                if running is None:
                    phase = "Preparing the local model…"
                elif any((model.get("name") or model.get("model")) == resolved["model"] for model in running):
                    phase = "Model ready · Preparing your prompt…"
                else:
                    phase = "Loading model…"
            elif provider == "CLOUD":
                phase = "Waiting for the cloud model…"
            else:
                phase = "Waiting for the remote model…"
            emit({"phase": phase})
            if maximum:
                return propose(service, resolved, maximum, stop, emit)
            return service.chat(resolved, stop, emit)

        if maximum:
            done = lambda result: self.agent_finished(root, context, result)
        else:
            done = lambda result: self.generation_finished(result[0], context, result[1])
        self.generation = self.job(run, done, lambda error: self.generation_failed(error, provider), self.stream_event)
        return True

    def show_reply_notice(self, text="", retry=False, detail=""):
        self.reply_notice.setText(text)
        self.reply_notice.setToolTip(detail or text)
        self.retry_reply.setVisible(retry)
        self.reply_panel.setVisible(bool(text))

    def retry_generation(self):
        messages = self.chat["messages"]
        if not self.generation and messages and messages[-1]["role"] == "user":
            if not self.start_generation() and self.reply_panel.isVisible():
                self.retry_reply.show()

    def set_reply_phase(self, phase):
        if phase == self.reply_phase:
            return
        self.reply_phase = phase
        self.reply_seconds = -1
        self.update_reply_progress()

    def update_reply_progress(self):
        elapsed = int(time.monotonic() - self.reply_start)
        if elapsed == self.reply_seconds:
            return
        self.reply_seconds = elapsed
        duration = f"{elapsed // 60}:{elapsed % 60:02d}"
        self.show_reply_notice(f"{self.reply_phase}  ·  {duration}")

    def stream_event(self, event):
        if not self.generation or self.generation.cancel.is_set():
            return
        message = event.get("message") or {}
        part = message.get("content") or ""
        if part:
            self.live_text += part
            self.set_reply_phase("Writing reply…")
            self.dirty_render = True
        elif event.get("phase"):
            self.set_reply_phase(event["phase"])
        elif event.get("retrying"):
            self.set_reply_phase("Trying again for reply text…")
        elif message.get("thinking"):
            self.set_reply_phase("Model is thinking…")

    def generation_failed(self, error, provider):
        lower = error.lower()
        retry = not self.live_text.strip()
        if error == "Cancelled.":
            text = "Reply stopped."
        elif provider == "LOCAL" and any(word in lower for word in ("10061", "connection refused", "failed to establish a new connection")):
            text = "Ollama is offline. Open Ollama from the Windows Start menu, then retry."
        elif any(word in lower for word in ("memory", "out of memory", "allocat")):
            text = "Ollama could not load the model into memory. Try a smaller model or lower the context limit in Settings."
        elif any(word in lower for word in ("timed out", "timeout")):
            text = "Ollama took too long to reply. Try a smaller model or check that Ollama is running."
        else:
            text = error[:240]
        if not retry:
            text += " Partial reply saved."
        self.end_generation(status=text)
        self.show_reply_notice(text, retry=retry, detail=error)
        self.task_state.setText("Request stopped")
        self.stats.setText("Final generation metrics unavailable.")

    def end_generation(self, text="", status="Response complete"):
        final = text or self.live_text
        if final.strip():
            self.chat["messages"].append({"role": "assistant", "content": final})
            self.store.save(self.chat)
        self.live_text = ""
        self.generation = None
        self.reply_timer.stop()
        self.reply_phase = ""
        self.show_reply_notice()
        self.send_button.setEnabled(True)
        self.stop_button.hide()
        self.set_status(status)
        self.render(follow=True)

    def generation_finished(self, result, context, text=""):
        self.end_generation(text)
        prompt, output = result.get("prompt_eval_count"), result.get("eval_count")
        eval_time, total = result.get("eval_duration"), result.get("total_duration")
        speed = f"{output * 1e9 / eval_time:.1f}" if output is not None and eval_time else "Unavailable"
        usage = f"{100 * (prompt + (output or 0)) / context:.0f}% of requested window (estimate)" if prompt is not None else "Unavailable"
        duration = f"{total / 1e9:.2f} s" if total is not None else "Unavailable"
        self.stats.setText(f"Input tokens  {prompt if prompt is not None else 'Unavailable'}\n"
                           f"Output tokens  {output if output is not None else 'Unavailable'}\n"
                           f"Tokens/s  {speed}\nDuration  {duration}\nContext  {usage}")

    def agent_finished(self, root, result_context, result):
        proposal, metadata = result
        pretty = proposal["summary"] + "\n\n" + "\n".join(f"- [ ] {step}" for step in proposal["checklist"])
        snapshots = []
        for edit in proposal["edits"]:
            note = "proposed"
            if root is not None:
                try:
                    path = secure_file(root, edit["path"], allow_missing=True)
                    before = read_project(path) if path.exists() else None
                    snapshots.append((root, edit["path"], before, edit["content"]))
                except (OSError, ValueError) as error:
                    note = str(error)
            else:
                note = "open a workspace before requesting changes"
                fence = "`" * (1 + max(2, max((len(m.group()) for m in re.finditer(r"`+", edit["content"])), default=0)))
                pretty += f"\n\n{fence}\n{edit['content']}\n{fence}"
            pretty += f"\n- {edit['path']} · {note}"
        self.proposal_snapshots = snapshots
        self.task_state.setText(f"Checklist ready · {len(snapshots)} file changes awaiting review")
        self.review_button.setVisible(bool(snapshots))
        if snapshots:
            self.set_details(True)
        self.generation_finished(metadata, result_context, pretty)

    def review_changes(self):
        if not self.proposal_snapshots:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Review proposed workspace edits")
        dialog.resize(920, 650)
        layout = QVBoxLayout(dialog)
        chooser = QComboBox()
        diff = QPlainTextEdit(readOnly=True)
        mono(diff)
        pending = list(self.proposal_snapshots)
        chooser.addItems([item[1] for item in pending])
        layout.addWidget(label("Review and apply one file at a time.", wrap=True))
        layout.addWidget(chooser)
        layout.addWidget(diff, 1)

        def render(index):
            if not 0 <= index < len(pending):
                diff.clear()
                return
            _, name, before, after = pending[index]
            diff.setPlainText("".join(difflib.unified_diff(
                (before or "").splitlines(keepends=True), after.splitlines(keepends=True),
                fromfile=name if before is not None else "/dev/null", tofile=name,
            )) or "No text changes.")

        def apply():
            index = chooser.currentIndex()
            if not 0 <= index < len(pending):
                return
            item = pending[index]
            root, name, before, after = item
            try:
                if root != self.workspace.root:
                    raise ValueError("Reopen the original workspace to apply this proposal.")
                path = secure_file(root, name, allow_missing=True)
                if (read_project(path) if path.exists() else None) != before:
                    raise ValueError("The file changed after review. Request a new proposal.")
                editing = self.workspace.path == path
                if editing and self.workspace.editor.document().isModified():
                    raise ValueError("Save or discard the current editor changes before applying this proposal.")
                atomic_write(path, after)
                if editing:
                    self.workspace.open_file(name)
            except (OSError, ValueError) as error:
                QMessageBox.warning(dialog, "Apply edit", str(error))
                return
            del pending[index]
            self.proposal_snapshots.remove(item)
            chooser.removeItem(index)
            self.task_state.setText(f"Applied {name} · {len(pending)} pending")
            self.review_button.setVisible(bool(pending))
            if not pending:
                dialog.accept()

        chooser.currentIndexChanged.connect(render)
        render(0)
        layout.addLayout(row(None, button("Close", dialog.reject), button("Apply selected file", apply, "primary")))
        dialog.exec()

    def cancel(self):
        if self.generation:
            self.generation.cancel.set()
            self.set_reply_phase("Stopping…")
            self.set_status("Stopping generation…")
            self.task_state.setText("Stopping request…")
        elif self.terminal.isVisible():
            self.terminal.stop_all()

    def memory(self):
        text, ok = QInputDialog.getMultiLineText(self, "Persistent AI memory", "Notes you choose to include in future prompts", self.store.memory())
        if ok:
            self.store.memory(text)
            self.pref.setValue("memory", "true" if text.strip() else "false")
            self.set_status("Memory saved" if text.strip() else "Memory cleared")

    def help_dialog(self):
        box = QMessageBox(self)
        box.setWindowTitle("EthanAI help")
        box.setText("Commands and shortcuts")
        box.setInformativeText("/help · /model [name] · /models · /clear · /settings · /terminal · /memory · /stats\n\n"
                              "Ctrl+N new chat · Ctrl+K search · Ctrl+B history · Ctrl+O workspace\n"
                              "Ctrl+S save file · Ctrl+` terminal · Esc stop")
        setup = box.addButton("Ollama setup", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() == setup:
            self.onboarding(True)

    def startup(self):
        if not self.pref.value("onboarded", False, type=bool):
            self.onboarding(False)
        if is_true(setting(self.pref, "updates")):
            self.check_updates(False)

    def onboarding(self, manual):
        def detect(stop, emit):
            installed = shutil.which("ollama") or (Path(os.environ.get("LOCALAPPDATA", "")) /
                                                   "Programs" / "Ollama" / "ollama.exe").is_file()
            try:
                version = Ollama().json("GET", "/api/version", timeout=(2, 3)).get("version", "")
            except Exception:
                version = ""
            return bool(installed), version, resources(model_path(setting(self.pref, "models_dir")))

        def show(result):
            installed, version, hw = result
            disk = hw["disk"]
            total = hw["ram"].total
            recommended = "gemma3:1b" if total < 10 * 1024**3 else "gemma3:4b" if total < 20 * 1024**3 else "qwen3:8b"
            box = QMessageBox(self)
            box.setWindowTitle("Set up EthanAI")
            box.setText("Ollama is connected" if version else "Ollama is installed" if installed else "Install Ollama to use local models")
            box.setInformativeText(f"RAM  {byte_size(total)}   ·   Disk free  {byte_size(disk.free if disk else None)}\n"
                                  f"GPU  {hw['gpu'] or 'Unavailable'}\n\n"
                                  f"Suggested model  {recommended}\nThe model manager checks download size before transfer.")
            installer = box.addButton("Official Ollama installer", QMessageBox.ButtonRole.ActionRole)
            browse = box.addButton("Choose a model", QMessageBox.ButtonRole.ActionRole)
            browse.setEnabled(bool(version))
            cloud = box.addButton("Set up cloud models", QMessageBox.ButtonRole.ActionRole)
            box.addButton("Continue", QMessageBox.ButtonRole.AcceptRole)
            box.exec()
            if box.clickedButton() == installer:
                QDesktopServices.openUrl(QUrl("https://ollama.com/download/windows"))
            if box.clickedButton() == cloud:
                self.show_cloud_setup()
            if box.clickedButton() == browse:
                self.show_models()
                self.models.tabs.setCurrentIndex(0)
                self.models.manual.setText(recommended)
                self.models.inspect()
            self.pref.setValue("onboarded", True)
            self.refresh_models()

        self.job(detect, show)

    def check_updates(self, manual):
        if getattr(self, "checking_update", False):
            return
        self.checking_update = True
        if manual:
            self.set_status("Checking GitHub Releases…")

        def finish(release):
            self.checking_update = False
            if not release:
                if manual:
                    QMessageBox.information(self, "EthanAI updates", f"EthanAI {VERSION} is current.")
                return
            box = QMessageBox(self)
            box.setWindowTitle("EthanAI update available")
            box.setText(f"EthanAI {release['tag_name']} is available.")
            box.setDetailedText((release.get("body") or "Release notes are unavailable.")[:30000])
            download = box.addButton("Download and verify", QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Close)
            box.exec()
            if box.clickedButton() == download:
                self.set_status("Downloading update and verifying SHA-256…")
                self.job(lambda stop, emit: verify_update(release, stop, emit), self.launch_update,
                         lambda error: QMessageBox.warning(self, "Update download", error))

        def fail(error):
            self.checking_update = False
            if manual:
                QMessageBox.warning(self, "Update check", error)

        self.job(latest_release, finish, fail)

    def launch_update(self, path):
        self.set_status(f"Verified installer saved to {path}")
        if os.name == "nt" and QMessageBox.question(self, "Install verified update",
                "Launch the verified EthanAI installer?") == QMessageBox.StandardButton.Yes:
            started, _ = QProcess.startDetached(str(path), [])
            if started:
                self.close()
            else:
                QMessageBox.warning(self, "Install update", f"Open this verified installer manually:\n{path}")

    def closeEvent(self, event):
        if not self.workspace.ask_discard():
            event.ignore()
            return
        for key, value in {
            "window": self.saveGeometry(), "split": self.split.saveState(), "vertical": self.vertical.saveState(),
            "history_visible": not self.history.isHidden(), "detail_drawer_visible": not self.details.isHidden(),
            "terminal_visible": not self.terminal.isHidden(),
        }.items():
            self.pref.setValue(key, value)
        self.pref.sync()
        if self.generation and self.live_text:
            self.chat["messages"].append({"role": "assistant", "content": self.live_text})
            self.store.save(self.chat)
            self.live_text = ""
        for job in self.jobs:
            job.cancel.set()
        self.models.queue.clear()
        self.models.cancel()
        self.terminal.stop_all()
        self.host_dialog.stop()
        super().closeEvent(event)
