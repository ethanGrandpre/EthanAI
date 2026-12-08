import os
import re
import shutil
import tempfile
from pathlib import Path

import markdown
from PySide6.QtCore import QEvent, QProcess, Qt, Signal
from PySide6.QtGui import QFont, QColor, QTextCharFormat, QSyntaxHighlighter
from PySide6.QtWidgets import (
    QFileDialog, QFileSystemModel, QHBoxLayout, QInputDialog, QLabel, QMessageBox, QPlainTextEdit, QPushButton,
    QSplitter, QStackedWidget, QTabWidget, QTextBrowser, QTreeView, QVBoxLayout, QWidget,
)

from .core import TEXT_LIMIT, asset_path
from .math_html import Math

PALETTES = {
    "Midnight": ("#191a1d", "#1e1f23", "#25262b", "#373840", "#f2f1ee", "#adaeb8"),
    "Dark": ("#23211f", "#282623", "#302e2a", "#48433d", "#f4f0e7", "#c0b8ab"),
    "Light": ("#faf8f4", "#f1eee9", "#f5f2ec", "#d9d4cb", "#242936", "#525d71"),
    "Terminal": ("#101612", "#141c17", "#1a251e", "#2c3b31", "#e1f2e6", "#9db9a7"),
}


def accent_ink(color):
    accent = QColor(color)
    channels = [accent.redF(), accent.greenF(), accent.blueF()]
    luminance = sum(weight * (value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4)
                    for value, weight in zip(channels, (.2126, .7152, .0722)))
    return "#0b1423" if luminance >= .185 else "#ffffff"


def stylesheet(theme, accent, size):
    bg, panel, surface, line, light, muted = PALETTES.get(theme, PALETTES["Midnight"])
    ink = accent_ink(accent)
    small = max(11, size - 2)
    variant = "light" if theme == "Light" else "dark"
    chevron = asset_path(f"chevron-{variant}.png").as_posix()
    close = asset_path(f"close-{variant}.png").as_posix()
    return f"""
    QWidget {{
        background:{bg}; color:{light}; font-family:'Segoe UI','DejaVu Sans'; font-size:{size}px;
    }}
    QWidget#top, QWidget#side, QWidget#detail, QWidget#footer {{background:{panel};}}
    QWidget#divider {{background:{line}; min-height:1px; max-height:1px;}}
    QLabel {{background:transparent;}}
    QLabel#brand {{font-size:{size + 3}px; font-weight:750;}}
    QLabel#panelTitle, QLabel#chatTitle {{font-size:{size + 1}px; font-weight:700;}}
    QLabel#welcomeTitle {{font-family:Georgia,'DejaVu Serif'; font-size:{size + 24}px; font-weight:500;}}
    QLabel#hint, QLabel#caption, QLabel#status {{color:{muted}; font-size:{small}px;}}
    QLabel#caption {{font-weight:650; letter-spacing:1px;}}
    QLabel#status, QComboBox#providerSelect, QComboBox#modelSelect, QLineEdit#modelField {{
        font-family:'Consolas','DejaVu Sans Mono'; font-size:{max(12, size - 1)}px;
    }}
    QLabel#badge {{color:#a9cbff; background:#203759; border-radius:5px; padding:3px 7px; font-weight:700;}}

    QPushButton, QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {{
        background:{surface}; border:1px solid {line}; border-radius:6px;
        padding:5px 8px; min-height:18px;
    }}
    QPushButton:hover, QComboBox:hover, QLineEdit:focus, QPlainTextEdit:focus {{border-color:{accent};}}
    QPushButton:pressed, QPushButton:checked {{background:{line};}}
    QPushButton:disabled {{color:{muted}; border-color:transparent;}}
    QPushButton#nav, QPushButton#icon, QPushButton#statusButton, QPushButton#quick {{
        background:transparent; border-color:transparent; color:{muted};
    }}
    QPushButton#nav:hover, QPushButton#icon:hover, QPushButton#statusButton:hover,
    QPushButton#quick:hover {{background:{surface}; color:{light};}}
    QPushButton#nav:checked, QPushButton#icon:checked, QPushButton#statusButton:checked {{
        background:{surface}; color:{light}; border-color:{line};
    }}
    QPushButton#nav:focus, QPushButton#icon:focus, QPushButton#statusButton:focus,
    QPushButton#quick:focus {{border-color:{accent};}}
    QPushButton#icon {{padding:5px 0;}}
    QPushButton#icon::menu-indicator {{width:0; image:none;}}
    QPushButton#statusButton {{padding:2px 7px; min-height:17px; font-size:{small}px;}}
    QPushButton#quick {{background:{panel}; border-color:{line}; padding:5px 9px; font-size:{small}px;}}
    QPushButton#primary {{background:{accent}; border-color:{accent}; color:{ink}; font-weight:700; padding:5px 12px;}}
    QPushButton#primary:hover {{border-color:{light};}}
    QPushButton#primary:disabled {{background:{surface}; color:{muted}; border-color:{line};}}
    QComboBox#providerSelect, QComboBox#modelSelect {{background:{bg}; padding-right:16px;}}
    QComboBox#modeSelect {{background:transparent; min-width:62px; color:{muted};}}
    QComboBox::drop-down {{border:0; width:19px;}}
    QComboBox::down-arrow {{image:url("{chevron}"); width:14px; height:14px;}}
    QLineEdit#historySearch {{background:{bg}; padding:6px 9px;}}
    QLineEdit#modelField {{background:transparent; border:0; padding:0;}}
    QMenu {{background:{surface}; border:1px solid {line}; padding:4px;}}
    QMenu::item {{padding:7px 16px; border-radius:4px;}}
    QMenu::item:selected {{background:{line}; color:{light};}}
    QMenu::separator {{height:1px; background:{line}; margin:4px;}}
    QWidget#replyPanel {{background:{panel}; border-radius:7px;}}
    QLabel#replyNotice {{font-size:{small}px; color:{muted};}}
    QFrame#composer {{background:{surface}; border:1px solid {line}; border-radius:15px;}}
    QFrame#composer QLabel {{background:transparent;}}
    QPlainTextEdit, QTextBrowser, QListWidget, QTreeView {{
        background:{panel}; border:1px solid {line}; border-radius:6px; selection-background-color:{line};
    }}
    QTextBrowser#transcript {{background:{bg}; border:none;}}
    QPlainTextEdit#input {{
        background:transparent; border:none; border-radius:0; padding:1px 1px 1px 0;
        font-size:{size + 1}px;
    }}
    QPlainTextEdit#editor, QPlainTextEdit#terminalOutput, QLineEdit#terminalCommand {{
        font-family:'Consolas','DejaVu Sans Mono';
    }}
    QListWidget#conversationList {{border:none;}}
    QListWidget::item {{padding:7px;}}
    QListWidget#conversationList::item {{border-radius:5px; margin:1px 0;}}
    QListWidget#conversationList::item:hover {{background:{surface};}}
    QListWidget::item:selected, QTreeView::item:selected {{background:{line}; color:{light};}}
    QSplitter::handle {{background:{panel};}}
    QSplitter::handle:horizontal {{border-left:1px solid {line};}}
    QSplitter::handle:vertical {{border-top:1px solid {line};}}
    QSplitter::handle:hover {{background:{line};}}
    QTabWidget::pane {{border:1px solid {line};}}
    QTabBar::tab {{background:{panel}; color:{muted}; padding:8px 13px; border-bottom:2px solid {panel};}}
    QTabBar::tab:selected {{color:{light}; border-bottom-color:{accent};}}
    QTabBar::close-button {{image:url("{close}"); width:15px; height:15px; border-radius:3px;}}
    QTabBar::close-button:hover {{background:{line};}}
    QScrollBar:vertical {{background:transparent; width:8px;}}
    QScrollBar::handle:vertical {{background:{line}; min-height:24px; border-radius:4px;}}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{height:0;}}
    QProgressBar {{background:{panel}; border:1px solid {line}; text-align:center; border-radius:5px;}}
    QProgressBar::chunk {{background:{accent}; border-radius:4px;}}
    """


def button(title, callback=None, name=None):
    widget = QPushButton(title)
    if callback:
        widget.clicked.connect(callback)
    if name:
        widget.setObjectName(name)
    return widget


def label(text, name=None, wrap=False):
    widget = QLabel(text)
    if name:
        widget.setObjectName(name)
    widget.setWordWrap(wrap)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


def row(*widgets):
    layout = QHBoxLayout()
    layout.setSpacing(7)
    for widget in widgets:
        if widget is None:
            layout.addStretch()
        else:
            layout.addWidget(widget)
    return layout


def mono(widget, size=11):
    font = QFont("Consolas" if os.name == "nt" else "DejaVu Sans Mono", size)
    font.setStyleHint(QFont.StyleHint.Monospace)
    widget.setFont(font)


class Input(QPlainTextEdit):
    submit = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("input")
        self.setPlaceholderText("Ask a question or paste code…")
        self.setTabChangesFocus(True)
        self.textChanged.connect(self.resize_input)
        self.resize_input()

    def resize_input(self):
        lines = max(self.document().blockCount(), self.document().lineCount())
        self.setFixedHeight(max(43, min(164, (lines + 1) * self.fontMetrics().lineSpacing() + 8)))

    def keyPressEvent(self, event):
        if event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter} and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.submit.emit()
            return
        super().keyPressEvent(event)


def markdown_html(value):
    # Escape raw HTML and embedded images. Qt otherwise resolves document resources.
    value = re.sub(r"!\[([^\]]*)\]\([^\n]*?\)", r"[Image: \1]", value)
    from markdown.extensions import Extension

    class SafeHTML(Extension):
        def extendMarkdown(self, md):
            md.preprocessors.deregister("html_block")
            md.inlinePatterns.deregister("html")
            md.inlinePatterns.deregister("image_link")
            md.inlinePatterns.deregister("image_reference")

    result = markdown.markdown(value, extensions=[SafeHTML(), Math(), "fenced_code", "tables", "codehilite"],
                               extension_configs={"codehilite": {"guess_lang": False, "noclasses": True,
                                                                 "pygments_style": "monokai"}})
    result = re.sub(r"(?i)<img\b[^>]*>", "", result)
    return re.sub(r'(?i)\s+href="(?!https?://)[^"]*"', "", result)


def secure_file(root, value, allow_missing=False):
    root = root.resolve(strict=True)
    raw = Path(value)
    def restricted(parts):
        for part in parts:
            name = part.casefold().rstrip(" .")
            if not name or name.startswith(".env") or name in {".git", ".ssh", ".aws", ".venv"} or ":" in part:
                return True
        return False

    if raw.is_absolute() or restricted(raw.parts):
        raise ValueError("Choose a regular project path inside the workspace.")
    unresolved = root / raw
    for parent in (unresolved, *unresolved.parents):
        if parent == root:
            break
        if parent.is_symlink() or getattr(parent, "is_junction", lambda: False)():
            raise ValueError("Linked workspace paths are not supported.")
    path = unresolved.resolve(strict=not allow_missing)
    if path == root or not path.is_relative_to(root):
        raise ValueError("The file is outside the workspace.")
    if restricted(path.relative_to(root).parts):
        raise ValueError("Choose a regular project path inside the workspace.")
    if path.exists() and not path.is_file():
        raise ValueError("Choose a regular file.")
    return path


def read_project(path):
    if path.stat().st_size > TEXT_LIMIT:
        raise ValueError("Editor files are limited to 256 KiB.")
    content = path.read_bytes().decode("utf-8")
    if "\x00" in content:
        raise ValueError("Choose a UTF-8 source or text file.")
    return content


def atomic_write(path, text):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(text.encode("utf-8"))
            if path.exists():
                shutil.copymode(path, temporary)
        except OSError:
            handle.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


class Highlighter(QSyntaxHighlighter):
    def __init__(self, document):
        super().__init__(document)
        self.rules = []
        for pattern, color in [
            (r"\b(def|class|function|return|let|const|var|if|else|for|while|in|import|from|async|await|new|throw|try|catch|with|public|private|struct|fn|use|true|false|None|null)\b", "#8faaff"),
            (r"\b\d+(?:\.\d+)?\b", "#d2a0fa"),
            (r"\"[^\"\n]*\"|'[^'\n]*'", "#91d5a5"),
            (r"(?:#|//).*?$", "#7894ac"),
        ]:
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))
            self.rules.append((re.compile(pattern), fmt))

    def highlightBlock(self, text):
        for pattern, fmt in self.rules:
            for match in pattern.finditer(text):
                self.setFormat(match.start(), len(match[0]), fmt)


class Workspace(QWidget):
    changed = Signal(str)

    def __init__(self):
        super().__init__()
        self.root = None
        self.path = None
        self.model = QFileSystemModel()
        self.tree = QTreeView()
        self.tree.setModel(self.model)
        for idx in (1, 2, 3):
            self.tree.hideColumn(idx)
        self.tree.doubleClicked.connect(self.open_index)
        self.editor = QPlainTextEdit(objectName="editor")
        self.editor.setPlaceholderText("Open a UTF-8 file from the project tree.")
        mono(self.editor)
        self.highlight = Highlighter(self.editor.document())
        self.location = label("No workspace open", "hint", True)
        split = QSplitter()
        split.addWidget(self.tree)
        split.addWidget(self.editor)
        split.setSizes([230, 650])
        self.pages = QStackedWidget()
        empty = QWidget()
        welcome = QVBoxLayout(empty)
        welcome.setContentsMargins(46, 12, 46, 12)
        welcome.setSpacing(12)
        welcome.addStretch(4)
        welcome.addWidget(label("Workspace", "welcomeTitle"))
        welcome.addWidget(button("Open folder", self.choose, "primary"), alignment=Qt.AlignmentFlag.AlignLeft)
        welcome.addStretch(6)
        self.pages.addWidget(empty)

        opened = QWidget()
        content = QVBoxLayout(opened)
        content.setContentsMargins(12, 10, 12, 10)
        content.addLayout(row(button("Open folder", self.choose, "nav"), button("New file", self.create, "nav"),
                              button("Rename", self.rename, "nav"), button("Find text", self.search, "nav"),
                              None, button("Save", self.save, "primary")))
        content.addWidget(self.location)
        content.addWidget(split, 1)
        self.pages.addWidget(opened)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.pages)

    def ask_discard(self):
        return not self.editor.document().isModified() or QMessageBox.question(
            self, "Discard edits", "Discard unsaved editor changes?"
        ) == QMessageBox.StandardButton.Yes

    def choose(self):
        folder = QFileDialog.getExistingDirectory(self, "Open project directory", str(self.root or Path.home()))
        if folder and self.ask_discard():
            self.set_root(folder)

    def set_root(self, folder):
        root = Path(folder).resolve()
        if not root.is_dir():
            return
        self.root = root
        self.path = None
        self.editor.clear()
        self.tree.setRootIndex(self.model.setRootPath(str(root)))
        self.pages.setCurrentIndex(1)
        self.location.setText(str(root))
        self.changed.emit(str(root))

    def open_index(self, index):
        if not self.root or self.model.isDir(index) or not self.ask_discard():
            return
        try:
            file = Path(self.model.filePath(index))
            self.open_file(file.relative_to(self.root))
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Open file", str(error))

    def open_file(self, relative):
        path = secure_file(self.root, relative)
        self.editor.setPlainText(read_project(path))
        self.editor.document().setModified(False)
        self.path = path
        self.location.setText(str(path.relative_to(self.root)))

    def save(self):
        if self.path is None:
            return
        try:
            path = secure_file(self.root, self.path.relative_to(self.root))
            atomic_write(path, self.editor.toPlainText())
            self.editor.document().setModified(False)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Save file", str(error))

    def create(self):
        if not self.root:
            self.choose()
        if not self.root or not self.ask_discard():
            return
        name, ok = QInputDialog.getText(self, "New project file", "Relative file path")
        if not ok or not name.strip():
            return
        try:
            path = secure_file(self.root, name.strip(), allow_missing=True)
            with path.open("x", encoding="utf-8"):
                pass
            self.open_file(path.relative_to(self.root))
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "New file", str(error))

    def rename(self):
        if self.path is None or not self.ask_discard():
            return
        name, ok = QInputDialog.getText(self, "Rename project file", "New relative file path",
                                        text=str(self.path.relative_to(self.root)))
        if not ok or not name.strip():
            return
        try:
            old = secure_file(self.root, self.path.relative_to(self.root))
            new = secure_file(self.root, name.strip(), allow_missing=True)
            if new.exists():
                raise ValueError("That file already exists.")
            old.rename(new)
            self.open_file(new.relative_to(self.root))
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Rename file", str(error))

    def search(self):
        if not self.root:
            return
        term, ok = QInputDialog.getText(self, "Find in workspace", "Text to find")
        if not ok or not term:
            return
        from .services import Job

        root = self.root

        def scan(stop, emit):
            matches = []
            for directory, folders, files in os.walk(root):
                folders[:] = [f for f in folders if not f.startswith(".") and f not in {"node_modules", "dist", "build"}]
                for filename in files:
                    if stop.is_set() or len(matches) >= 100:
                        return matches
                    try:
                        path = Path(directory, filename).relative_to(root)
                        source = read_project(secure_file(root, path))
                    except (OSError, ValueError):
                        continue
                    for number, line in enumerate(source.splitlines(), 1):
                        if term.casefold() in line.casefold():
                            matches.append(f"{path}:{number}  {line.strip()[:140]}")
                            if len(matches) >= 100:
                                return matches
            return matches

        job = Job(scan, self)
        job.done.connect(lambda matches: QMessageBox.information(self, "Workspace search", "\n".join(matches) or "No matches found."))
        job.failed.connect(lambda error: QMessageBox.warning(self, "Workspace search", error))
        job.settled.connect(job.deleteLater)
        job.start()


class Terminal(QWidget):
    activity = Signal(str)
    assistance = Signal(str)

    def __init__(self):
        super().__init__()
        self.directory = str(Path.home())
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 4, 5, 5)
        layout.addLayout(row(label("TERMINAL", "caption"), None, button("PowerShell +", lambda: self.add_session("PowerShell")),
                             button("CMD +", lambda: self.add_session("CMD")), button("Folder", self.choose_directory)))
        layout.addWidget(self.tabs, 1)
        self.add_session("PowerShell" if os.name == "nt" else "Shell")

    def choose_directory(self):
        directory = QFileDialog.getExistingDirectory(self, "Terminal starting directory", self.directory)
        if directory:
            self.set_directory(directory)

    def set_directory(self, directory):
        self.directory = directory
        for index in range(self.tabs.count()):
            self.tabs.widget(index).set_directory(directory)

    def add_session(self, kind):
        session = TerminalSession(kind, self.directory)
        session.activity.connect(self.activity)
        session.assistance.connect(self.assistance)
        self.tabs.setCurrentIndex(self.tabs.addTab(session, kind))
        return session

    def close_tab(self, index):
        session = self.tabs.widget(index)
        session.stop()
        self.tabs.removeTab(index)
        if session.process.state() == QProcess.ProcessState.NotRunning:
            session.deleteLater()
        else:
            session.process.finished.connect(session.deleteLater)

    def stop_all(self):
        for index in range(self.tabs.count()):
            self.tabs.widget(index).stop()


class TerminalSession(QWidget):
    activity = Signal(str)
    assistance = Signal(str)

    def __init__(self, kind, directory):
        super().__init__()
        self.kind = kind
        self.history = []
        self.history_index = 0
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.read_output)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.error)
        self.output = QPlainTextEdit(readOnly=True, objectName="terminalOutput")
        self.output.setMaximumBlockCount(3000)
        mono(self.output, 10)
        from PySide6.QtWidgets import QLineEdit
        self.command = QLineEdit(objectName="terminalCommand")
        self.command.setPlaceholderText(f"Enter a {kind} command")
        self.command.returnPressed.connect(self.run)
        self.command.installEventFilter(self)
        mono(self.command, 10)
        self.cwd_label = label("", "hint")
        self.set_directory(directory)
        self.run_button = button("Run", self.run)
        self.stop_button = button("Stop", self.stop)
        self.stop_button.setEnabled(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.addWidget(self.cwd_label)
        layout.addWidget(self.output, 1)
        controls = row(self.command, button("Ask AI", self.ask_ai), self.run_button, self.stop_button)
        controls.setStretch(0, 1)
        layout.addLayout(controls)

    def set_directory(self, directory):
        self.directory = directory
        self.cwd_label.setText(directory)

    def eventFilter(self, target, event):
        if target == self.command and event.type() == QEvent.Type.KeyPress and event.key() in {Qt.Key.Key_Up, Qt.Key.Key_Down}:
            step = -1 if event.key() == Qt.Key.Key_Up else 1
            self.history_index = min(len(self.history), max(0, self.history_index + step))
            self.command.setText(self.history[self.history_index] if self.history_index < len(self.history) else "")
            return True
        return super().eventFilter(target, event)

    def run(self):
        text = self.command.text().strip()
        if not text or self.process.state() != QProcess.ProcessState.NotRunning:
            return
        self.history.append(text)
        self.history_index = len(self.history)
        self.command.clear()
        self.output.appendPlainText(f"\n› {text}\n")
        self.process.setWorkingDirectory(self.directory)
        self.run_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.activity.emit(f"{self.kind} command started")
        if os.name != "nt":
            self.process.start("/bin/sh", ["-c", text])
        elif self.kind == "CMD":
            cmd = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "cmd.exe")
            self.process.setNativeArguments("/d /s /c \"" + text + "\"")
            self.process.start(cmd, [])
        else:
            system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
            powershell = system / "WindowsPowerShell" / "v1.0" / "powershell.exe"
            self.process.start(str(powershell), ["-NoLogo", "-NoProfile", "-NonInteractive", "-Command", text])

    def ask_ai(self):
        task, ok = QInputDialog.getText(self, "Ask EthanAI for a command", f"What should the {self.kind} command do?")
        if ok and task.strip():
            self.assistance.emit(f"Suggest a {self.kind} command for this task. Explain how to review the command before running it.\n\n{task.strip()}")

    def read_output(self):
        import locale
        from PySide6.QtGui import QTextCursor
        data = bytes(self.process.readAllStandardOutput())
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("oem" if os.name == "nt" and self.kind == "CMD" else locale.getpreferredencoding(False),
                               errors="replace")
        self.output.moveCursor(QTextCursor.MoveOperation.End)
        self.output.insertPlainText(text)
        self.output.ensureCursorVisible()

    def finished(self, code, status):
        self.read_output()
        self.output.appendPlainText(f"\nProcess exited with code {code}.")
        self.run_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.activity.emit(f"{self.kind} exited · {code}")

    def error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.output.appendPlainText(self.process.errorString())
            self.run_button.setEnabled(True)
            self.stop_button.setEnabled(False)

    def stop(self):
        pid = self.process.processId()
        if pid:
            if os.name == "nt":
                import subprocess
                try:
                    subprocess.run([str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"),
                                    "/PID", str(pid), "/T", "/F"], timeout=2, capture_output=True,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                except (OSError, subprocess.TimeoutExpired):
                    pass
            self.process.kill()
