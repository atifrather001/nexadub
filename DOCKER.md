# Running NexaDub in Docker on an OpenMediaVault (OMV) server

One container, no database, no GPU required. You paste a link in the browser,
the OMV box does the download / transcription / translation / voice work and
serves the finished MP4 back.

## 1. What you need

| | |
|---|---|
| OMV | with Docker + the **Compose** plugin (`openmediavault-compose`) |
| CPU | 64-bit x86_64 recommended (ARM64 works if wheels are available) |
| RAM | **4 GB** for the default `small` Whisper model; 8 GB+ for `medium` |
| Disk | ~2 GB for models + ~0.7 GB per 13-minute job (see "Storage") |
| Network | outbound internet — yt-dlp, edge-tts, Google Translate, model download |
| GPU | none needed (Whisper runs on CPU with `int8`) |

## 2. Copy the project to the server

On a typical OMV box, container data lives under a disk path like
`/srv/dev-disk-by-uuid-XXXXXXXX/appdata`. Pick somewhere with enough space.

From your Mac (adjust host + path):

```bash
rsync -av --delete \
  --exclude .venv --exclude output --exclude data --exclude __pycache__ \
  ./urdu-dub/ atif@omv.local:/srv/dev-disk-by-uuid-XXXXXXXX/appdata/urdu-dub/
```

Then on the OMV box:

```bash
cd /srv/dev-disk-by-uuid-XXXXXXXX/appdata/urdu-dub
mkdir -p data/output data/models
```

Sanity check the folder contains `Dockerfile`, `docker-compose.yml`, `app/` and
`requirements.txt`.

## 3. Build and start

**Via SSH** (simplest):

```bash
cd /srv/dev-disk-by-uuid-XXXXXXXX/appdata/urdu-dub
docker compose up -d --build
```

**Via the OMV web UI:** *Services → Compose → Files → Add* → point it at
`docker-compose.yml` (or paste its contents), then use **Up**. Set the compose
file's project directory to the folder you copied the project into, so the
relative `./data` volumes resolve correctly.

First start builds the image (a few minutes: Python deps + ffmpeg).

## 4. Open it

```
http://<omv-server-ip>:8088
```

The first job downloads the Whisper model into `data/models` — that takes a
few minutes once; after that it is cached.

Useful commands:

```bash
docker compose logs -f urdu-dub     # follow logs
docker compose ps                   # health / state
docker compose restart urdu-dub
docker compose down                 # stop
```

## 5. Configuration (compose `environment:`)

| Variable | Default | Notes |
|---|---|---|
| `WHISPER_MODEL` | `small` | `tiny` / `base` / `small` / `medium` / `large-v3` |
| `WHISPER_DEVICE` | `cpu` | leave `cpu` on OMV |
| `WHISPER_COMPUTE` | `int8` | fastest CPU setting |
| `MAX_HEIGHT` | `720` | cap on downloaded resolution |
| `MAX_DURATION_SECONDS` | `0` | e.g. `1800` to refuse videos > 30 min |
| `OPENAI_API_KEY` | — | optional; enables the LLM translator |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | any OpenAI-compatible endpoint |
| `OPENAI_MODEL` | `gpt-6.2-sol` | or a local Ollama model |
| `ANTHROPIC_API_KEY` | — | optional; enables Claude |
| `ANTHROPIC_MODEL` | `claude-opus-5-6` | Claude model name |
| `DEEPSEEK_API_KEY`, `QWEN_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY` | — | Enable that service |
| `DEEPSEEK_MODEL` and so on, `DEEPSEEK_BASE_URL` and so on | see `app/services.py` | Another model or address for that service |
| `TZ` | — | your timezone (log timestamps) |
| `AUTH_USER` | — | HTTP Basic Auth username (set with password to enable login) |
| `AUTH_PASSWORD` | — | HTTP Basic Auth password |

**Model size vs CPU speed:** `small` is the balance point. On a modest NAS
Whisper runs slowly (think 1–4× realtime), so a 13-minute video can take
5–15 minutes to transcribe. `tiny`/`base` are much faster but less accurate;
`medium`/`large-v3` are better but need more RAM and time. Start with `small` —
the transcript is cached, so a rerun doesn't redo it.

You can also change the model per job in the UI's **Speech model** dropdown.

### LLM translation

Either paste a key in the UI's *OpenAI translation settings*
(goes only browser → your local server, not stored), or put `OPENAI_API_KEY`
in the compose `environment:` and restart.

If you run **Ollama on the OMV host**, add to the compose service:

```yaml
    extra_hosts:
      - "host.docker.internal:host-gateway"
```

then in the UI set Base URL `http://host.docker.internal:11434/v1`, any key,
model name e.g. `qwen2.5:7b`.

## 6. Storage & cleanup

Each job keeps its working files under `data/output/<job_id>/` plus the final
`data/output/<job_id>_dubbed.mp4`. A 13-minute job used ~680 MB (source MP4,
original WAV, 533 clip WAVs, concat + dubbed WAV, output MP4).

- `data/output/_cache/` — transcripts, translations and TTS clips (makes
  retries cheap). **Keep this.**
- `data/output/history.json` — the "Recent dubs" list.

To reclaim space, delete job folders you no longer need (keep `_cache`):

```bash
find data/output -maxdepth 1 -type d -regex '.*/[0-9a-f]\{12\}' -exec rm -rf {} +
```

and remove finished MP4s you no longer want. The app has no auto-delete.

## 7. Network / security

- The app has **no login** — anyone who can reach the port can use it.
  Keep it LAN-only, or put it behind a reverse proxy with auth
  (Nginx Proxy Manager, Caddy, Traefik, Cloudflare Access…).
- If you use nginx in front, disable buffering for the progress stream and
  allow long requests:

  ```nginx
  location /api/stream/ {
      proxy_buffering off;
      proxy_read_timeout 3600s;
  }
  ```

- Change the published port in `docker-compose.yml` if `8088` is taken.
- Only **one job at a time** is recommended on a NAS — two Whisper runs will
  fight for CPU/RAM. The UI doesn't enforce this; just don't start a second one
  until the first finishes.

## 8. Updating

Re-sync the project (not `data/`) and rebuild:

```bash
rsync ... (same as step 2, data excluded)
cd .../urdu-dub && docker compose up -d --build
```

`data/output` and `data/models` are bind mounts, so history, caches, finished
dubs and Whisper models survive rebuilds.

## 9. Troubleshooting

| Symptom | Fix |
|---|---|
| `docker compose` can't find the compose file | run it from the project dir, or pass `-f` |
| Permission errors writing `data/` | `sudo chown -R 1000:1000 data` then retry; or run container as root (default) |
| First job takes ages at "Transcribing speech…" | that's the model download + CPU Whisper — check `docker compose logs` |
| Out of memory / container killed | use a smaller `WHISPER_MODEL` or add RAM; try `mem_limit: 6g` |
| Can't reach port 8088 | check OMV firewall / that `docker compose ps` shows healthy |
| Chinese / other-language video | language auto-detect works; a larger model helps |
