# EthanAI

EthanAI is a Windows 10 and 11 x64 desktop assistant for Ollama, built with Python, Qt, and SQLite. The desktop app ships with its own runtime. Ollama and model weights are installed separately.

## Install and start

1. Open [EthanAI-Setup.exe](https://github.com/ethanGrandpre/EthanAI/releases/latest/download/EthanAI-Setup.exe), or extract [EthanAI-Portable.zip](https://github.com/ethanGrandpre/EthanAI/releases/latest/download/EthanAI-Portable.zip) and open `EthanAI.exe` inside its folder.
2. If Ollama is missing, choose **Official Ollama installer** in the first-run dialog. Start Ollama, then choose **Models** in EthanAI.
3. Choose a model and variant under **Discover**, inspect the registry size and estimated RAM, then approve the download. Select the model and send a message.

Local inference is the default. To use Ollama Cloud, add your Ollama API key in **Settings** and choose **CLOUD**. For an external Ollama instance, add its server URL in **Settings** and choose **REMOTE**. EthanAI asks before sending conversation content to an external endpoint. Windows stores API credentials in Credential Manager. Conversation history and layout are saved under `%LOCALAPPDATA%\EthanAI` by default, and the app and installer leave personal data and model files in place.

**Chat** supports Markdown, streaming, conversation branches, attachments, and optional memory you manage. **Code** applies a programming prompt. **Agent** can receive an editor file you approve and return a checklist and proposed changes. The workspace lets you inspect and apply each diff and run commands yourself in PowerShell or CMD. Open **Terminal** or **Details** from the status bar, and use **Ctrl+B** to toggle history. Terminal tabs run one shell invocation per command, with live output and history for that tab. `/help` opens shortcuts and Ollama setup.

Disk and download sizes come from Ollama manifests and local blobs. RAM and reclaim estimates depend on variants, shared layers, and which filesystem the Ollama server uses. GitHub Releases contains the SHA-256 checksums for the installer and portable ZIP. Installed copies can check for updates and require approval to launch a verified installer.

## Build from source

For contributors on Windows x64, install Python 3.12 and Inno Setup 6. Run `setup.bat`, then `run.bat` for development or `build.bat` for distribution. GitHub Actions tests and packages the native installer, portable ZIP, and executable. Version tags matching the application version publish GitHub Releases.
