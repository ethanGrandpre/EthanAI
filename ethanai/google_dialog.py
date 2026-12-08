import json
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QFileDialog, QLineEdit, QPlainTextEdit, QVBoxLayout, QWidget

from . import google
from .core import setting
from .services import credential
from .widgets import button, label, row


class GoogleDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("EthanAI · Google Workspace")
        self.resize(660, 510)
        self.operation = None
        self.connection = None
        self.name = ""
        self.attachment = None

        layout = QVBoxLayout(self)
        layout.addWidget(label("Google Workspace", "hero"))
        layout.addWidget(label("Read your primary calendar or a Google Doc. Review the text before "
                               "adding it to your next message. A cloud or remote model receives the attached text.",
                               "hint", True))

        self.setup = QWidget()
        setup = QVBoxLayout(self.setup)
        setup.setContentsMargins(0, 0, 0, 0)
        setup.addWidget(label(
            "1. In Google Cloud, create or select a project and enable Google Calendar API and Google Docs API.\n"
            "2. In Google Auth Platform, configure Branding and Audience. For an External app in Testing, "
            "add your Google account under Test users.\n"
            "3. In Clients, create an OAuth client of type Desktop app and download its JSON. "
            "Choose that file below to sign in.", wrap=True))
        setup.addLayout(row(
            button("Enable Calendar API", lambda: self.open_url("https://console.cloud.google.com/apis/library/calendar-json.googleapis.com")),
            button("Enable Docs API", lambda: self.open_url("https://console.cloud.google.com/apis/library/docs.googleapis.com")),
            button("Google Auth Platform", lambda: self.open_url("https://console.cloud.google.com/auth/overview")), None,
        ))
        setup.addLayout(row(button("Choose OAuth JSON and sign in", self.sign_in, "primary"), None))
        layout.addWidget(self.setup)

        self.reader = QWidget()
        reader = QVBoxLayout(self.reader)
        reader.setContentsMargins(0, 0, 0, 0)
        reader.addLayout(row(button("Load upcoming events", self.calendar), None,
                             button("Disconnect", self.disconnect)))
        self.link = QLineEdit(placeholderText="Paste a Google Docs link")
        self.link.setAccessibleName("Google Docs link")
        self.link.returnPressed.connect(self.document)
        reader.addLayout(row(self.link, button("Load document", self.document)))
        self.preview = QPlainTextEdit(placeholderText="Loaded text appears here. You can edit it before adding it.")
        self.preview.setAccessibleName("Text to add to chat")
        reader.addWidget(self.preview)
        self.add = button("Add to message", self.add_to_message, "primary")
        self.preview.textChanged.connect(lambda: self.add.setEnabled(bool(self.name and self.preview.toPlainText().strip())))
        reader.addLayout(row(None, self.add))
        layout.addWidget(self.reader, 1)

        self.status = label("", "hint", True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.browser = button("Open sign-in page", lambda: self.open_url(self.sign_in_url))
        self.browser.hide()
        layout.addLayout(row(self.browser, None, button("Close", self.reject)))
        self.finished.connect(self.cancel)

    @staticmethod
    def open_url(url):
        QDesktopServices.openUrl(QUrl(url))

    def open_workspace(self):
        self.attachment = None
        self.status.clear()
        self.clear_preview()
        try:
            saved = credential(google.CREDENTIAL)
            self.connection = json.loads(saved) if saved else None
        except (ValueError, OSError) as error:
            self.connection = None
            self.status.setText(str(error))
        self.update_controls()
        return self.exec()

    def clear_preview(self):
        self.name = ""
        self.preview.clear()
        self.add.setEnabled(False)

    def update_controls(self):
        self.setup.setVisible(self.connection is None)
        self.reader.setVisible(self.connection is not None)
        for panel in (self.reader, self.setup):
            panel.setEnabled(self.operation is None)

    def run(self, task, success, progress=None):
        if self.operation is not None:
            return

        def complete(result=None, error=None):
            if self.operation is not job:
                return
            self.operation = None
            self.browser.hide()
            try:
                if error:
                    self.status.setText(error)
                else:
                    success(result)
            except (ValueError, OSError) as failure:
                self.status.setText(str(failure))
            self.update_controls()

        job = self.parent().job(task, complete, lambda error: complete(error=error),
                                lambda item: progress(item) if progress and self.operation is job else None)
        self.operation = job
        self.update_controls()

    def sign_in(self):
        filename, _ = QFileDialog.getOpenFileName(self, "Choose a Google OAuth Desktop app JSON", filter="JSON (*.json)")
        if not filename:
            return
        try:
            client = google.desktop_client(Path(filename))
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
            return

        def connected(connection):
            credential(google.CREDENTIAL, json.dumps(connection))
            self.connection = connection
            self.status.setText("Connected to Google Workspace.")

        def show_link(url):
            self.sign_in_url = url
            self.browser.show()
            self.open_url(url)

        self.status.setText("Finish signing in and approve Calendar and Docs access in your browser.")
        self.run(lambda stop, emit: google.connect(client, stop, emit), connected, show_link)

    def disconnect(self):
        try:
            credential(google.CREDENTIAL, "")
        except OSError as error:
            self.status.setText(str(error))
            return
        self.connection = None
        self.clear_preview()
        self.link.clear()
        self.status.setText("Disconnected from EthanAI.")
        self.update_controls()

    def calendar(self):
        self.load(google.upcoming_events)

    def document(self):
        link = self.link.text().strip()
        self.load(lambda connection: google.read_document(connection, link))

    def load(self, fetch):
        connection = self.connection
        self.clear_preview()
        self.status.setText("Loading from Google…")

        def loaded(result):
            self.name, text = result
            self.preview.setPlainText(text[:50000])
            self.status.setText("Showing the first 50,000 characters. Shorten the text to fit your model's context."
                                if len(text) > 50000 else "Review or edit the text, then add it to your message.")

        self.run(lambda stop, emit: fetch(connection), loaded)

    def add_to_message(self):
        text = self.preview.toPlainText().strip()
        if not self.name or not text:
            return
        pref = self.parent().pref
        budget = max(128, int(setting(pref, "context")) - int(setting(pref, "output")) - 96)
        if len(text) + len(self.name) > max(128, (budget - 64) * 3):
            self.status.setText("This text is too large for the current context. Shorten it here or increase the context in Settings.")
            return
        self.attachment = {"name": self.name, "text": f"Reference from Google Workspace ({self.name}):\n{text}"}
        self.accept()

    def cancel(self, _result):
        if self.operation is not None:
            self.operation.cancel.set()
            self.operation = None
        self.browser.hide()
