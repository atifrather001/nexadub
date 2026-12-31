# PyVideoTrans → NexaDub — feature study & parity notes

**Source reviewed:** [github.com/jianchang512/pyvideotrans](https://github.com/jianchang512/pyvideotrans)
@ commit `89f5ba6` (v4.21) — `docs/architecture.md`, `docs/cli.md`,
`videotrans/task/taskcfg.py` and the UI option lists.
PyVideoTrans is GPL-3.0; this is an independent re-implementation of **feature
ideas** — no PyVideoTrans code was copied.

Urdu Dub's goal is narrower: a lightweight, container-first **Urdu** dubbing web
app. This file records what was ported in v2 and what was left out.

## What v2 adds (PyVideoTrans-style workflow options)

| Feature | Urdu Dub v2 |
|---|---|
| **Workflow modes** — full video translation vs. "tiqu" (subtitle-only) | `Full dubbing` and `Subtitles only` workflows |
| **Subtitle embed modes** — none / hard / soft / bilingual hard / bilingual soft | all 5 (`subtitle_mode`) |
| **Bilingual subtitles** (Urdu + source) | yes, plus separate Urdu / source / bilingual SRT downloads |
| **LLM proofread / correction** ("LLM Correction") | `llm_correct` — extra language model pass that checks the Urdu against the original |
| **Glossary** (terminology) | `glossary` text box, injected into the LLM translation prompt |
| **TTS Speedup** (shorten clips that spill past the timeline slot) | `tts_speedup` — silence trimmed, then per-clip `atempo` fit without overlaps |
| **Timeline-accurate assembly** (was concatenation for long videos) | new numpy timeline assembler for any segment count |
| **Listen** voice preview | ▶ Listen button → `/api/voice/preview/<voice>` |
| **More Whisper models** | added `large-v3-turbo` to the model picker |
| **Proxy** | optional proxy for yt-dlp downloads |
| **Batch-ish history / downloads** | Recent dubs + persistent history (Urdu Dub original) |

## Feature matrix (PyVideoTrans ↔ Urdu Dub v2)

| Area | PyVideoTrans | Urdu Dub v2 |
|---|---|---|
| End-to-end dubbing pipeline | ✅ 9 stages | ✅ (download → extract → transcribe → translate → proofread → SRT → TTS → align → assemble → mux) |
| Subtitles-only workflow | ✅ tiqu | ✅ |
| Source / target / bilingual SRT | ✅ | ✅ |
| Hard / soft subtitles | ✅ | ✅ (libass burn via PyAV; mov_text soft track) |
| Language coverage | 100+ languages | Urdu target (source via Whisper auto-detect) |
| ASR channels | 20+ (local + cloud) | faster-whisper local only (tiny → large-v3 / large-v3-turbo) |
| Translation channels | 20+ (LLM + MT) | OpenAI, Claude, DeepSeek, Qwen, Gemini, OpenRouter, Ollama + free Google gtx |
| TTS channels | 30+ incl. voice cloning | Edge-TTS (4 Urdu voices) + gTTS |
| Multi-speaker / diarization | ✅ | ❌ not ported |
| Voice cloning | ✅ (F5, CosyVoice, …) | ❌ not ported |
| Vocal/background separation (UVR) + BGM | ✅ | ❌ not ported |
| Noice removal / denoise | ✅ | ❌ not ported |
| Secondary recognition (recogn2pass) | ✅ | ❌ not ported |
| Slow video / remove mid silence | ✅ | ❌ not ported (TTS speedup only) |
| Interactive proofreading / pause at each stage | ✅ | ❌ (not yet) |
| Batch folder / multi-file queue | ✅ | ❌ (one URL per job) |
| Auto shutdown | ✅ | n/a (server) |
| CLI / WebUI | CLI + desktop + Gradio WebUI | REST API + single-page WebUI |
| Proxy | ✅ | ✅ downloads only |
| Glossary | ✅ | ✅ LLM prompts |
| LLM correction | ✅ | ✅ every service with a key |
| Listen voice preview | ✅ | ✅ |
| History / recent downloads | ✅ | ✅ (persistent `history.json`, SRT + MP4 downloads) |

## Deliberately not ported (and why)

- **Dozens of third-party channels** (Baidu, Azure, Tencent, Gemini TTS, ElevenLabs,
  Qwen, …) — each needs its own account/API and schema. The generic
  *OpenAI-compatible* setting covers
  Ollama and most other LLM providers.
- **Voice cloning / heavy local models** (F5-TTS, CosyVoice, GPT-SoVITS, UVR,
  denoise ONNX, pyannote diarization): they are multi-GB model stacks that would
  defeat the small OMV Docker image (currently ~1 GB + Whisper cache).
- **Batch folder import**: the web app takes one URL per job (a playlist can be
  handled by submitting links one at a time).

## Notes

- Hard subtitles need libass. The system ffmpeg build on the dev Mac lacks
  libass, so burn-in uses **PyAV's bundled FFmpeg** (already a faster-whisper
  dependency). The **Noto Nastaliq Urdu** font is bundled at `app/fonts/` so Urdu
  is shaped correctly inside the container.
- `tts_speedup` only speeds up clips that overflow their slot (`atempo`, usually up to 1.2×, never over
  1.5×). A clip starts late rather than overlap the one before it.
- Timeline assembly mixes overlaps additively; clips longer than their slot with
  speedup off will overlap the next line.
- Those options default from the form: TTS speedup is on, LLM proofread off,
  subtitles "none".
