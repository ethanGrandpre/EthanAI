# EthanAI

EthanAI is a Windows 10 and 11 x64 desktop assistant for Ollama, built with Python, Qt, and SQLite. The desktop app ships with its own runtime. Ollama and model weights are installed separately.

## Install and start

1. Open [EthanAI-Setup.exe](https://github.com/ethanGrandpre/EthanAI/releases/latest/download/EthanAI-Setup.exe), or extract [EthanAI-Portable.zip](https://github.com/ethanGrandpre/EthanAI/releases/latest/download/EthanAI-Portable.zip) and open `EthanAI.exe` inside its folder.
2. If Ollama is missing, choose **Official Ollama installer** in the first-run dialog. Start Ollama, then choose **Models** in EthanAI.
3. Choose a model and variant under **Discover**, inspect the registry size and estimated RAM, then approve the download. Select the model and send a message.

Local inference is the default. For an external Ollama instance, add its server URL in **Settings** and choose **REMOTE**. EthanAI asks before sending conversation content to an external endpoint. Windows stores API credentials in Credential Manager. Conversation history and layout are saved under `%LOCALAPPDATA%\EthanAI` by default, and the app and installer leave personal data and model files in place.

**Chat** supports Markdown, streaming, conversation branches, attachments, and optional memory you manage. **Code** applies a programming prompt. **Agent** can receive an editor file you approve and return a checklist and proposed changes. The workspace lets you inspect and apply each diff and run commands yourself in PowerShell or CMD. Open **Terminal** or **Details** from the status bar, and use **Ctrl+B** to toggle history. Terminal tabs run one shell invocation per command, with live output and history for that tab. `/help` opens shortcuts and Ollama setup.

Disk and download sizes come from Ollama manifests and local blobs. RAM and reclaim estimates depend on variants, shared layers, and which filesystem the Ollama server uses. GitHub Releases contains the SHA-256 checksums for the installer and portable ZIP. Installed copies can check for updates and require approval to launch a verified installer.

## Set up Ollama Cloud

1. Click **Set up cloud models** on the chat welcome screen, or open **Settings → Inference**.
2. Click **Get Ollama API key**, sign in to Ollama, and create a key. Paste it into **Ollama cloud API key**.
3. Choose **CLOUD** under **Inference location** and save. Select a cloud model in the main window. If needed, copy its exact name from **Browse cloud models**.

EthanAI displays model preparation separately from the start of streamed reply text. For local inference it checks whether Ollama already has the model loaded. Generation also indicates when the model sends thinking updates.

## Connect Google Calendar and Docs

1. Open **Google Workspace** beside the chat attachment button. Use its links to enable **Google Calendar API** and **Google Docs API** in the same Google Cloud project.
2. In **Google Auth Platform**, configure Branding and Audience. For an External project in Testing, add your Google account as a test user. Under **Clients**, create an OAuth client of type **Desktop app** and download the JSON.
3. In EthanAI, click **Choose OAuth JSON and sign in**. Approve read-only Calendar and Docs access in your browser.
4. Click **Load upcoming events** for the next 14 days on your primary calendar, or paste a Google Docs link and click **Load document**. Review the text, click **Add to message**, and send your prompt.

Google content becomes part of the conversation when sent and is included in requests to the selected model. On Windows, EthanAI saves the connection in Credential Manager. **Disconnect** clears that local connection. Google also lets you revoke project access from your [Google Account connections](https://myaccount.google.com/connections). A Google OAuth project in Testing can require reconnection after seven days.

## Host a model on your network

1. On the host laptop, run Ollama and select an installed **LOCAL** model in EthanAI.
2. Open **Host Server**, choose the host IP for your Wi-Fi or Ethernet network, and click **Start Server**. The default port is `11435`. If Windows Firewall prompts you, allow access on private networks.
3. On the second device, run `python receive.py`. Paste the full **Address for receive.py** into **Host address** and enter the model name shown in EthanAI. Use the address and model as displayed.
4. Click **Stop Server** or exit EthanAI when you finish. Every start generates a new connection address.

Both devices should be on the same trusted network. The address includes a session token and uses unencrypted HTTP. Keep the full address private and avoid port forwarding.

## Build from source

For contributors on Windows x64, install Python 3.12 and Inno Setup 6. Run `setup.bat`, then `run.bat` for development or `build.bat` for distribution. GitHub Actions tests and packages the native installer, portable ZIP, and executable. Version tags matching the application version publish GitHub Releases.
