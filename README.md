# 🎙️ NexaDub

NexaDub is a free AI video dubbing app that turns YouTube videos and your own video files into **Urdu**.
Paste a link, or pick a file in the desktop app. NexaDub transcribes the speech with Whisper, translates it into
Urdu, speaks it with an Urdu text-to-speech voice, and puts the new voice-over back on the video. It can also make
Urdu or bilingual subtitles without dubbing.

**[Download NexaDub for Mac (Apple silicon) or Windows 11](https://github.com/atifrather001/nexadub/releases/latest)**,
or run it as a web app with Docker.

Links work for YouTube and the other sites [yt-dlp] supports.

![pipeline](https://img.shields.io/badge/pipeline-download%20%E2%86%92%20transcribe%20%E2%86%92%20translate%20%E2%86%92%20TTS%20%E2%86%92%20mux-4f8cff)

<div align="center">
  <img src="app/static/assets/logo.png" alt="NexaDub logo" width="180" />
</div>

## How it works

| Stage | Tool | Notes |
|-------|------|-------|
| Download | [yt-dlp] | YouTube + 1000+ platforms |
| Extract audio | ffmpeg | 16 kHz mono WAV |
| Transcribe | [faster-whisper] / [mlx-whisper] | Local & offline, with timestamps |
| Translate | OpenAI, Claude, DeepSeek, Qwen, Gemini, OpenRouter, Ollama **or** Google | A language model gives noticeably better Urdu than Google |
| Speech | [edge-tts] | Free Microsoft neural Urdu voices |
| Merge | ffmpeg | Replaces the audio track, keeps video |

The dubbed narration is placed at the original speech timestamps so it stays
roughly in sync with the action. Lip-sync is approximate — that is inherent to
any automatic dubbing tool.

## v2: PyVideoTrans-style workflow options

Inspired by [PyVideoTrans](https://github.com/jianchang512/pyvideotrans) (GPL-3.0;
feature study only — code here is our own):

- **Workflow**: full dubbing, or **subtitles only** (transcribe + translate → SRT)
- **Subtitle embed**: none / **soft** (toggle-able track) / **hard** (burned in via
  libass + bundled Noto Nastaliq Urdu) / **bilingual** soft or hard
- **Always-generated SRTs**: Urdu, bilingual and source subtitle downloads
- **LLM proofread** pass (services with a key) + **Glossary** for names/terms
- **TTS speedup** (fit long clips to their timeline slot) and a new
  timeline-accurate assembly that works for any number of segments
- **▶ Listen** voice preview, more Whisper models (`large-v3-turbo`), download proxy

See **[FEATURES.md](FEATURES.md)** for the full feature matrix and what was not ported.

## Requirements

- **Python 3.10+**
- **ffmpeg** (system package):
  - macOS: `brew install ffmpeg`
  - Debian/Ubuntu: `sudo apt install ffmpeg`
  - Windows: `winget install Gyan.FFmpeg`

## Run it (web server)

```bash
cd urdu-dub
./run.sh
```

Then open **http://127.0.0.1:8000**.

The first job downloads the Whisper model (a few hundred MB) — subsequent runs
are fast.

> `run.sh` creates a virtualenv and installs dependencies for you. To run
> manually: `pip install -r requirements.txt && uvicorn app.main:app`.

## Docker (e.g. on an OpenMediaVault server)

```bash
cd urdu-dub
docker compose up -d --build
```

Then open **http://<server-ip>:8088**. Data (dubs, caches, Whisper models)
persists in `./data`. Configure model size etc. in `docker-compose.yml`.

Full walkthrough for OMV — copying the project, Compose plugin steps, reverse
proxy, storage, LLM/Ollama via Docker — see **[DOCKER.md](DOCKER.md)**.

## Desktop app (Mac Studio / Windows)

The desktop app wraps the same FastAPI engine in a native window (pywebview) and
adds Mac Studio–specific features:

| Feature | Desktop | OMV web |
|---|---|---|
| Local file input (file picker dialog) | ✅ | ❌ URL only |
| MLX Whisper (Apple Silicon GPU) | ✅ | ❌ CPU only |
| Ollama local LLM translation (free, offline) | ✅ | ❌ |
| No auth required | ✅ | Basic Auth optional |
| Data stored in `~/Library/Application Support/NexaDub` | ✅ | `./data` |
| Batch / folder processing | ❌ (one file per job) | ❌ (one URL per job) |

### Install

Download the installer from the [latest release](https://github.com/atifrather001/nexadub/releases/latest):

- **Mac (Apple Silicon):** open `NexaDub-<version>-macOS-arm64.dmg` and drag NexaDub into Applications.
- **Windows 11 (x64):** run `NexaDub-<version>-Windows-x64-Setup.exe`. It installs for the current
  user, with a Start menu entry and an uninstaller.

ffmpeg is included. The installers are not signed with a paid certificate, so the first time macOS asks
you to allow NexaDub in System Settings › Privacy & Security, and Windows SmartScreen needs
**More info › Run anyway**.

**Check for Updates** (in About and Settings) downloads the newest installer from GitHub Releases into
Downloads, verifies its SHA-256 and opens it.

### Transcribe on an NVIDIA graphics card (Windows)

A card and its driver are not enough: NVIDIA's CUDA 12 files are needed too. **Settings › Graphics card ›
Set Up** downloads them (1.3 GB, from NVIDIA's packages on PyPI, under NVIDIA's license) into
`%LOCALAPPDATA%\NexaDub\cuda`, then tests the card. NexaDub uses the processor until that test has passed,
and whenever the card fails during a dub. **Remove** deletes the files again.

### Build the installers

The version number is in `desktop/version.py`. Release files must keep the names the scripts give them,
because Check for Updates looks for them.

- **Mac**, on the Mac Studio: `bash desktop/build_mac.sh` creates `dist/NexaDub-<version>-macOS-arm64.dmg`.
- **Windows**, on GitHub: `gh workflow run build-windows.yml --ref <branch>`, then download the
  `NexaDub-Windows-x64` artifact. The workflow also installs, runs, upgrades and removes the app.

Run from source: `.venv/bin/python desktop/run.py`

### Desktop environment variables

Create a `.env` file in `urdu-dub/` to set defaults:

```
# Whisper
WHISPER_BACKEND=mlx          # mlx (Apple Silicon) / faster-whisper / auto
WHISPER_MODEL=large-v3-turbo # small / medium / large-v3 / large-v3-turbo

# Translation
TRANSLATION_BACKEND=auto     # auto (first with a key → Ollama → Google) / openai / claude / deepseek / qwen / gemini / openrouter / ollama / google
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=qwen2.5:7b
OPENAI_API_KEY=sk-…          # optional, for OpenAI backend
OPENAI_MODEL=gpt-6.2-sol
ANTHROPIC_API_KEY=sk-ant-…   # optional, for Claude
ANTHROPIC_MODEL=claude-opus-5-6
DEEPSEEK_API_KEY=sk-…        # optional; also QWEN_, GEMINI_ and OPENROUTER_API_KEY

# Auth (optional HTTP Basic Auth)
AUTH_USER=atif
AUTH_PASSWORD=your-password

# TTS
TTS_BACKEND=edge             # edge / gtts
URDU_TTS_VOICE=ur-PK-UzmaNeural
```

## Optional: better translation

By default the app uses **Google Translate** (free). For a noticeably more
natural Urdu dub, use an LLM. Easiest is the UI: choose a service under *Translation*,
open its settings below, and paste a key. The log shows how many tokens each dub used.
**LLM proofread** checks the Urdu against the original once more, for about twice the cost.
The transcript matters as much: use the *Large v3 Turbo* speech model or better. The desktop app
keeps it in Windows Credential Manager or the Mac Keychain; the web version keeps
it in your browser.

Or set it as an environment variable before starting:

```bash
export OPENAI_API_KEY="sk-…"
# optionally point at any compatible endpoint:
export OPENAI_BASE_URL="https://api.openai.com/v1"
export OPENAI_MODEL="gpt-6.2-sol"
# or use Claude:
export ANTHROPIC_API_KEY="sk-ant-…"
./run.sh
```

You can also pick the backend per-job in the UI.

Prices of the lower-cost models, in US dollars per million tokens, from each service's own
price list on 2026-12-31. They change, so check before a big job:

| Service | Model | Input | Output |
|---------|-------|-------|--------|
| Claude | `claude-haiku-5-5` | 0.10 | 0.50 |
| OpenAI | `gpt-6-luna` | 0.10 | 0.50 |
| DeepSeek | `deepseek-flash` (off-peak; double at peak) | 0.15 | 0.60 |
| Qwen | `qwen3.8-flash` (Singapore) | 0.15 | 0.47 |
| Gemini | `gemini-3.5-flash-lite` (also a limited free tier) | 0.30 | 2.50 |
| *For comparison* | `gpt-6.2-sol` | 2.00 | 10.00 |
| *For comparison* | `claude-opus-5-6` | 4.00 | 20.00 |

OpenRouter gives access to models from all of these makers with one key.

## Urdu voices

| Voice | Description |
|-------|-------------|
| `ur-PK-UzmaNeural` | Uzma — Female (Pakistan) *(default)* |
| `ur-PK-AsadNeural` | Asad — Male (Pakistan) |
| `ur-IN-GulNeural` | Gul — Female (India) |
| `ur-IN-SalmanNeural` | Salman — Male (India) |

## Configuration

All settings are environment variables (see `app/config.py` and `desktop/config.py`):

| Variable | Default | Purpose |
|----------|---------|---------|
| `WHISPER_MODEL` | `large-v3-turbo` (web server: `small`) | `tiny` / `base` / `small` / `medium` / `large-v3` / `large-v3-turbo` |
| `WHISPER_BACKEND` | `auto` | `auto` / `mlx` (Apple Silicon) / `faster-whisper` |
| `MAX_HEIGHT` | `720` | Cap on downloaded resolution |
| `MAX_DURATION_SECONDS` | `0` | Refuse videos longer than this (0 = unlimited) |
| `TRANSLATION_BACKEND` | `auto` | `auto` / `openai` / `claude` / `deepseek` / `qwen` / `gemini` / `openrouter` / `ollama` / `google` |
| `OPENAI_API_KEY` | — | Enables OpenAI translation |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | OpenAI-compatible endpoint |
| `OPENAI_MODEL` | `gpt-6.2-sol` | OpenAI model name |
| `ANTHROPIC_API_KEY` | — | Enables Claude translation |
| `ANTHROPIC_MODEL` | `claude-opus-5-6` | Claude model name |
| `DEEPSEEK_API_KEY`, `QWEN_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY` | — | Enable that service |
| `DEEPSEEK_MODEL` and so on, `DEEPSEEK_BASE_URL` and so on | see `app/services.py` | Another model or address for that service |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama server URL |
| `OLLAMA_MODEL` | `qwen2.5:7b` | Ollama model name |
| `URDU_TTS_VOICE` | `ur-PK-UzmaNeural` | Default voice |
| `TTS_BACKEND` | `edge` | `edge` / `gtts` |
| `OUTPUT_DIR` | `output` | Where finished files are written |
| `AUTH_USER` | — | HTTP Basic Auth username (desktop only) |
| `AUTH_PASSWORD` | — | HTTP Basic Auth password (desktop only) |

## Project layout

```
urdu-dub/
├── app/
│   ├── main.py          # FastAPI server + SSE progress
│   ├── pipeline.py      # end-to-end orchestration
│   ├── download.py      # yt-dlp downloader
│   ├── media.py         # ffmpeg helpers
│   ├── transcribe.py    # faster-whisper
│   ├── cuda.py          # finds the NVIDIA card and its files (Windows)
│   ├── translate.py     # OpenAI / Claude / Google translation
│   ├── llm.py           # requests to OpenAI-compatible services and Claude
│   ├── tts.py           # edge-tts / gTTS
│   ├── config.py        # environment configuration
│   ├── jobs.py          # in-memory job + event manager
│   └── static/          # web UI
├── desktop/
│   ├── run.py           # desktop entry point (FastAPI + pywebview)
│   ├── app.py           # desktop FastAPI app (local files, MLX, Ollama)
│   ├── api.py           # desktop file dialog API (macOS AppleScript)
│   ├── config.py        # desktop configuration (app support dirs)
│   ├── models.py        # MLX Whisper + Ollama translation
│   ├── fileio.py        # local file handling
│   ├── updates.py       # Check for Updates
│   ├── cuda_setup.py    # downloads and tests the NVIDIA files (Windows)
│   ├── version.py       # version number, links, installer names
│   ├── nexadub.spec     # PyInstaller spec for .app / .exe
│   ├── build_mac.sh     # Mac installer
│   ├── build_windows.ps1 # Windows installer
│   ├── assets/          # app icons
│   └── __init__.py
├── requirements.txt
├── run.sh
├── Dockerfile           # container image (Python 3.12 + ffmpeg)
├── docker-compose.yml   # one-service compose for servers (port 8088)
├── DOCKER.md            # OpenMediaVault deployment guide
├── FEATURES.md          # PyVideoTrans feature parity matrix
├── .env                 # local config (AUTH_USER, AUTH_PASSWORD, OPENAI_API_KEY, etc.)
└── data/                # docker volumes: output/ + models/
```

## Limitations & notes

- **Lip-sync is approximate.** The audio follows the original segment timing,
  but a true visual dub requires manual editing.
- **Long videos** (very many segments) use a concatenation fallback that does
  not preserve inter-segment pauses as precisely.
- Free Google translation is subject to rate limits on very long videos.
- **Legal:** only dub content you own or are licensed to modify. Respect each
  platform's terms of service.

## Copyright

© 2026 NexaSecure Cloud and AI

[yt-dlp]: https://github.com/yt-dlp/yt-dlp
[faster-whisper]: https://github.com/SYSTRAN/faster-whisper
[edge-tts]: https://github.com/rany2/edge-tts
[mlx-whisper]: https://github.com/ml-explore/mlx-whisper
[ollama]: https://ollama.ai
[pywebview]: https://github.com/r0x0r/pywebview
[PyInstaller]: https://pyinstaller.org/en/stable/
