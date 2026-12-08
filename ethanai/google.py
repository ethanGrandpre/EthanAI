"""Read-only Google Workspace access using desktop OAuth and a loopback callback."""

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from .services import Cancelled, session

SCOPES = (
    "https://www.googleapis.com/auth/calendar.events.readonly",
    "https://www.googleapis.com/auth/documents.readonly",
)
CREDENTIAL = "google/workspace"


def desktop_client(path):
    with path.open(encoding="utf-8-sig") as file:
        data = json.load(file)
    client = data.get("installed") if isinstance(data, dict) else None
    if not isinstance(client, dict) or not all(
        isinstance(client.get(key), str) and client[key] for key in ("client_id", "client_secret")
    ):
        raise ValueError("Choose the JSON for a Google OAuth client of type Desktop app.")
    return {key: client[key] for key in ("client_id", "client_secret")}


def token(client, **fields):
    with session() as http:
        response = http.post("https://oauth2.googleapis.com/token", data={**client, **fields}, timeout=(5, 20))
    data = response.json()
    if not response.ok or not data.get("access_token"):
        raise ValueError(f"Google sign-in failed ({data.get('error', response.status_code)}). "
                         "Check the OAuth setup or connect again.")
    return data


def connect(client, stop, emit):
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    result = {}

    class Callback(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(2)
            super().setup()

        def log_message(self, *_args):
            pass

        def do_GET(self):
            parts = urlsplit(self.path)
            query = parse_qs(parts.query)
            supplied = query.get("state", [""])[0]
            if parts.path != "/oauth/callback" or not hmac.compare_digest(supplied.encode(), state.encode()):
                self.send_error(400, "Invalid sign-in callback.")
                return
            result.update(query)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Return to EthanAI to finish connecting Google Workspace.")

    with HTTPServer(("127.0.0.1", 0), Callback) as listener:
        listener.timeout = 0.25
        redirect = f"http://127.0.0.1:{listener.server_port}/oauth/callback"
        url = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
            "client_id": client["client_id"], "redirect_uri": redirect, "state": state,
            "scope": " ".join(SCOPES), "response_type": "code", "access_type": "offline",
            "prompt": "consent", "code_challenge": challenge, "code_challenge_method": "S256",
        })
        if stop.is_set():
            raise Cancelled()
        emit(url)
        deadline = time.monotonic() + 300
        while not result and not stop.is_set() and time.monotonic() < deadline:
            listener.handle_request()

    if stop.is_set():
        raise Cancelled()
    if not result:
        raise ValueError("Google sign-in timed out.")
    if "code" not in result:
        raise ValueError("Google sign-in was declined. Connect again to grant access.")
    data = token(client, grant_type="authorization_code", code=result["code"][0],
                 redirect_uri=redirect, code_verifier=verifier)
    if not data.get("refresh_token") or not set(SCOPES).issubset(data.get("scope", "").split()):
        raise ValueError("Grant both Calendar and Docs permissions to complete the connection.")
    return {**client, "refresh_token": data["refresh_token"]}


def google_get(connection, path, params):
    client = {key: connection[key] for key in ("client_id", "client_secret")}
    access = token(client, grant_type="refresh_token", refresh_token=connection["refresh_token"])
    with session() as http:
        response = http.get("https://www.googleapis.com/" + path, params=params,
                            headers={"Authorization": f"Bearer {access['access_token']}"},
                            timeout=(5, 20), allow_redirects=False)
    if not response.ok:
        message = {403: "Check that the Google API is enabled and that your account has access.",
                   404: "Check that the item exists and is shared with your connected Google account."}
        raise ValueError(f"Google returned HTTP {response.status_code}. "
                         + message.get(response.status_code, "Try again or reconnect your account."))
    return response.json()


def upcoming_events(connection):
    now = datetime.now(timezone.utc)
    data = google_get(connection, "calendar/v3/calendars/primary/events", {
        "timeMin": now.isoformat(), "timeMax": (now + timedelta(days=14)).isoformat(),
        "singleEvents": "true", "orderBy": "startTime", "maxResults": 20,
    })
    lines = []
    for event in data.get("items", []):
        start = event.get("start", {})
        date = start.get("dateTime") or start.get("date", "")
        title = event.get("summary") or "Untitled event"
        location = event.get("location")
        lines.append(f"{date} | {title}" + (f" | {location}" if location else ""))
    if not lines:
        lines.append("No upcoming events found.")
    return "Google Calendar · next 14 days", "\n".join(lines)


def document_id(link):
    value = urlsplit(link)
    match = None
    if value.scheme == "https" and value.netloc == "docs.google.com":
        match = re.match(r"/document/(?:u/\d+/)?d/([\w-]+)(?:/|$)", value.path, re.ASCII)
    if not match:
        raise ValueError("Paste a Google Docs document link from your browser.")
    return match[1]


def text_runs(node):
    if isinstance(node, list):
        for item in node:
            yield from text_runs(item)
    elif isinstance(node, dict):
        if "textRun" in node:
            yield node["textRun"].get("content", "")
        else:
            for value in node.values():
                yield from text_runs(value)


def tab_text(tabs):
    for tab in tabs:
        content = "".join(text_runs(tab.get("documentTab", {}).get("body", {}))).strip()
        if content:
            yield content
        yield from tab_text(tab.get("childTabs", []))


def read_document(connection, link):
    data = google_get(connection, f"docs/v1/documents/{document_id(link)}", {"includeTabsContent": "true"})
    body = "\n\n".join(tab_text(data.get("tabs", []))) if "tabs" in data else "".join(text_runs(data.get("body", {})))
    return data.get("title", "Google Doc"), body.strip()
