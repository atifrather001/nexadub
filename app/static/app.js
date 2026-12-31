"use strict";

const form = document.getElementById("dub-form");
const submitBtn = document.getElementById("submit");
const idle = document.getElementById("idle");
const progressBox = document.getElementById("progress");
const barFill = document.getElementById("bar-fill");
const statusText = document.getElementById("status-text");
const stages = document.getElementById("stages");
const logEl = document.getElementById("log");
const errorEl = document.getElementById("error");
const showSignin = document.getElementById("show_signin");
showSignin.addEventListener("click", () => {
  const section = document.getElementById("youtube_signin");
  section.open = true;
  section.scrollIntoView({ behavior: "smooth", block: "center" });
  document.getElementById("cookies_browser").focus({ preventScroll: true });
});
const showGpu = document.getElementById("show_gpu");
showGpu.addEventListener("click", () => {
  document.getElementById("btn_settings").click();
  document.getElementById("gpu_setup").scrollIntoView({ block: "center" });
});
const resultBox = document.getElementById("result");
const player = document.getElementById("player");
const playerNote = document.getElementById("player-note");

if (player) {
  player.addEventListener("error", () => {
    if (!player.getAttribute("src")) return;
    if (playerNote) {
      playerNote.textContent = "This video's codec can't play in the in-app player. Click ⬇ Download to save it and play it with VLC or another player.";
      playerNote.classList.remove("hidden");
    }
  });
}
const downloadLink = document.getElementById("download");

let currentJob = null;
let appVersion = ""; // known in the desktop app

// True once pywebview has added its API, which can happen after this script runs.
const isDesktop = () => Boolean(window.pywebview && window.pywebview.api && window.pywebview.api.select_file);

// Restore cookies settings
try {
  const cf = localStorage.getItem("nexaDub.cookies_file");
  const cb = localStorage.getItem("nexaDub.cookies_browser");
  if (cf) document.getElementById("cookies_file").value = cf;
  if (cb) document.getElementById("cookies_browser").value = cb;
} catch (err) {
  /* localStorage may be unavailable */
}

// Say right away when the chosen browser isn't on this computer (desktop only).
async function checkSignin() {
  const select = document.getElementById("cookies_browser");
  const status = document.getElementById("signin_status");
  const browser = select.value;
  const name = browser && select.selectedOptions[0].textContent;
  const { found } = browser
    ? await fetch(`/api/signin/${browser}`).then((r) => (r.ok ? r.json() : {})).catch(() => ({}))
    : {};
  if (select.value !== browser) return;
  status.classList.toggle("failed", found === false);
  status.textContent = found === false
    ? `${name} wasn't found on this computer. Install it, open it and sign in to YouTube, or choose Off.`
    : found ? `${name} was found. Make sure it is signed in to YouTube.` : "";
}
document.getElementById("cookies_browser").addEventListener("change", checkSignin);
checkSignin();

// --- Economical translation services ---
// The default models and addresses are the ones in app/services.py.
const SERVICES = {
  deepseek: {
    name: "DeepSeek", key: "sk-…", url: "https://api.deepseek.com",
    models: { "deepseek-flash": "Recommended", "deepseek-v4-pro": "Stronger, about 4 times the price" },
    hint: "Get a key at platform.deepseek.com. Half price outside its peak hours, which are 01:00–04:00 and 06:00–10:00 UTC, Monday to Friday.",
  },
  qwen: {
    name: "Qwen", key: "sk-…", url: "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
    models: { "qwen3.8-flash": "Low cost, but slow and weak in Urdu", "qwen4-max": "Better Urdu, but slow and costly" },
    hint: "Get a key in Alibaba Cloud Model Studio, with Singapore as the region. A key from another region needs that region's Base URL.",
  },
  gemini: {
    name: "Gemini", key: "Your Google AI Studio key", url: "https://generativelanguage.googleapis.com/v1beta/openai",
    models: { "gemini-3.5-flash-lite": "Recommended", "gemini-helium": "Stronger, 3 to 5 times the price" },
    hint: "Get a key at aistudio.google.com. It has a free tier with limits, where Google may use what you send to improve its products.",
  },
  openrouter: {
    name: "OpenRouter", key: "sk-or-…", url: "https://openrouter.ai/api/v1",
    models: {
      "openai/gpt-6.2-sol": "Recommended",
      "deepseek/deepseek-v4.1-flash-1214": "Low cost",
      "anthropic/claude-haiku-5.5": "Low cost",
      "openai/gpt-6-luna": "Low cost",
      "google/gemini-3.5-flash-lite": "Low cost",
      "qwen/qwen4-max": "Good but slow, can cost more than Claude Opus",
      "anthropic/claude-opus-5.6": "As good as the recommended one, about 4 times the cost",
    },
    hint: "Get a key at openrouter.ai. One key works for models from many makers; the names are listed at openrouter.ai/models.",
  },
};
for (const [id, service] of Object.entries(SERVICES)) {
  const block = document.getElementById("service_settings").content.cloneNode(true);
  for (const el of block.querySelectorAll("[data-id]")) el.id = `${id}_${el.dataset.id}`;
  block.querySelector("details").dataset.service = id;
  block.querySelector("summary").textContent = `${service.name} translation settings`;
  block.querySelector(".service-hint").textContent = `${service.hint} The key is sent only to the address in Base URL.`;
  const model = block.getElementById(`${id}_model`);
  model.setAttribute("list", `${id}_models`);
  model.placeholder = Object.keys(service.models)[0];
  block.getElementById(`${id}_models`).append(...Object.entries(service.models).map(([value, label]) => new Option(label, value)));
  block.getElementById(`${id}_base_url`).placeholder = service.url;
  document.getElementById("more_services").append(block);
}

// Only the settings of the chosen translation; Auto can use any of them.
function showServiceSettings() {
  const backend = document.getElementById("backend").value;
  for (const el of document.querySelectorAll("[data-service]")) {
    el.classList.toggle("hidden", ![el.dataset.service, "auto"].includes(backend));
  }
}
document.getElementById("backend").addEventListener("change", showServiceSettings);

// --- API keys ---
// Desktop: kept in Windows Credential Manager or the Mac Keychain, and read only
// when a dub needs it. localStorage[saved] holds the store's name, never the key.
// Web server: kept in this browser's localStorage, under [plain].
function apiKey(provider, name, hint, plain, saved) {
  const field = document.getElementById(`${provider}_api_key`);
  const remember = document.getElementById(`${provider}_remember`);
  const status = document.getElementById(`${provider}_key_status`);
  const remove = document.getElementById(`${provider}_remove_key`);
  field.value = localStorage.getItem(plain) || "";

  function show() {
    const store = localStorage.getItem(saved);
    field.placeholder = store ? "Saved. Type a new key to replace it" : hint;
    status.textContent = store ? `Your key is saved in the ${store}.` : "";
    remove.classList.toggle("hidden", !store);
  }

  async function store() {
    const key = field.value.trim();
    if (!isDesktop()) {
      if (remember.checked && key) localStorage.setItem(plain, key);
      else localStorage.removeItem(plain);
      return;
    }
    if (!remember.checked) {
      localStorage.removeItem(plain);
      return;
    }
    if (!key) return;
    const result = await window.pywebview.api.save_key(key, provider);
    if (result.error) {
      status.textContent = `${result.error} It is used until you close NexaDub.`;
      return;
    }
    // Only now that the store has it: drop the unencrypted copy older versions kept.
    localStorage.removeItem(plain);
    localStorage.setItem(saved, result.store);
    if (field.value.trim() === key) field.value = "";
    show();
  }
  field.addEventListener("change", store);
  remember.addEventListener("change", store);
  remove.addEventListener("click", async () => {
    const { error } = await window.pywebview.api.delete_key(provider);
    if (error) {
      status.textContent = error;
      return;
    }
    localStorage.removeItem(saved);
    show();
  });
  show();

  // The key for a dub: the typed one, else the saved one if this translation can use it.
  async function get(backend) {
    if (![provider, "auto"].includes(backend)) return "";
    const typed = field.value.trim();
    if (typed) {
      await store();
      return typed;
    }
    let error = `Enter your ${name} API key in ${name} translation settings, or choose another translation.`;
    if (isDesktop() && localStorage.getItem(saved)) {
      const result = await window.pywebview.api.load_key(provider);
      if (result.key) return result.key;
      error = result.error;
      if (!error) {
        error = `The saved ${name} key is no longer there. Enter it again.`;
        localStorage.removeItem(saved);
        show();
      }
      if (backend === "auto") logLine(`ℹ ${error}`);
    }
    // A server can have its own key, which this page doesn't know about.
    if (backend === provider && isDesktop()) throw new Error(error);
    return "";
  }
  return { get, store };
}
const openaiKey = apiKey("openai", "OpenAI", "sk-…", "urduDub.openaiKey", "nexaDub.keySavedIn");
const claudeKey = apiKey("claude", "Claude", "sk-ant-…", "nexaDub.claudeKey", "nexaDub.claudeKeySavedIn");
const serviceKeys = {};
for (const [id, { name, key }] of Object.entries(SERVICES)) {
  serviceKeys[id] = apiKey(id, name, key, `nexaDub.${id}Key`, `nexaDub.${id}KeySavedIn`);
}

// Remember the chosen models between launches.
const REMEMBERED = ["openai_model", "openai_base_url", "anthropic_model",
  ...Object.keys(SERVICES).flatMap((id) => [`${id}_model`, `${id}_base_url`])];
for (const id of REMEMBERED) {
  const el = document.getElementById(id);
  el.value = localStorage.getItem(`nexaDub.${id}`) || "";
  el.addEventListener("change", () => localStorage.setItem(`nexaDub.${id}`, el.value.trim()));
}

function formatSize(bytes) {
  if (!bytes) return "—";
  const mb = bytes / (1024 * 1024);
  return mb >= 1 ? `${mb.toFixed(1)} MB` : `${Math.round(bytes / 1024)} KB`;
}

function historyRow(job, showSource) {
  const row = document.createElement("div");
  row.className = "history-row";

  const meta = document.createElement("div");
  meta.className = "history-meta";
  const titleEl = document.createElement("div");
  titleEl.className = "history-title";
  titleEl.textContent = job.title || "Dubbed video";
  const subEl = document.createElement("div");
  subEl.className = "muted";
  const when = job.created_at ? new Date(job.created_at * 1000).toLocaleString() : "";
  subEl.textContent = [formatSize(job.size), when, job.available ? "" : "file moved or deleted"].filter(Boolean).join(" · ");
  meta.append(titleEl, subEl);
  if (showSource && job.source) {
    const sourceEl = document.createElement("div");
    sourceEl.className = "muted";
    sourceEl.textContent = job.source;
    meta.append(sourceEl);
  }
  row.append(meta);

  if (job.available) {
    const link = document.createElement("a");
    link.className = "cta small";
    link.href = `/api/download/${job.job_id}`;
    link.setAttribute("download", `dubbed_${job.job_id}.mp4`);
    link.textContent = "⬇ Download";
    row.append(link);
  }
  return row;
}

const clearHistory = document.getElementById("clear_history");

function showHistory(jobs) {
  const recent = jobs.filter((job) => job.available && !job.cleared);
  const list = document.getElementById("history");
  list.replaceChildren(...recent.map((job) => historyRow(job, false)));
  if (!recent.length) list.innerHTML = `<p class="muted">${jobs.length ? "The list is empty." : "No completed dubs yet."}</p>`;
  clearHistory.classList.toggle("hidden", !recent.length);
  document.getElementById("history_all").replaceChildren(...jobs.map((job) => historyRow(job, true)));
  document.getElementById("history_count").textContent = jobs.length;
  document.getElementById("history_log").classList.toggle("hidden", !jobs.length);
}

async function loadHistory() {
  try {
    showHistory((await fetch("/api/jobs").then((r) => r.json())).jobs || []);
  } catch (err) {
    /* history is optional */
  }
}

clearHistory.addEventListener("click", async () => {
  const resp = await fetch("/api/jobs/clear", { method: "POST" }).catch(() => null);
  if (resp && resp.ok) showHistory((await resp.json()).jobs);
});

function setStage(stage, status) {
  const li = stages.querySelector(`li[data-stage="${stage}"]`);
  if (!li) return;
  li.classList.remove("active", "done");
  if (status === "active") li.classList.add("active");
  else if (status === "done") li.classList.add("done");
}

function logLine(text) {
  const div = document.createElement("div");
  div.textContent = text;
  logEl.appendChild(div);
  logEl.scrollTop = logEl.scrollHeight;
}

function handleEvent(ev) {
  const type = ev.type;
  if (type === "stage") {
    idle.classList.add("hidden");
    progressBox.classList.remove("hidden");
    setStage(ev.stage, ev.status);
    if (ev.message) statusText.textContent = ev.message;
    logLine(`[${ev.stage}] ${ev.message}`);
  } else if (type === "progress") {
    const pct = Math.round((ev.percent || 0) * 100);
    barFill.style.width = `${pct}%`;
    if (ev.message) statusText.textContent = `${ev.message}… ${pct}%`;
  } else if (type === "info") {
    logLine(`ℹ ${ev.message}`);
    if (ev.code === "gpu_setup" && isDesktop()) showGpu.classList.remove("hidden");
  } else if (type === "done") {
    barFill.style.width = "100%";
    statusText.textContent = ev.message || "Dubbing complete";
    setStage("mux", "done");
    resultBox.classList.remove("hidden");
    const subOnly = ev.mode === "subtitles";
    const resultTitle = document.getElementById("result-title");
    resultTitle.textContent = subOnly ? "✅ Subtitles ready" : "✅ Dubbing complete";
    if (subOnly) {
      player.classList.add("hidden");
      player.removeAttribute("src");
  if (playerNote) playerNote.classList.add("hidden");
      downloadLink.classList.add("hidden");
    } else {
      player.classList.remove("hidden");
      player.src = `/api/download/${currentJob}`;
      downloadLink.classList.remove("hidden");
      downloadLink.href = `/api/download/${currentJob}`;
      downloadLink.setAttribute("download", `dubbed_${currentJob}.mp4`);
      downloadLink.textContent = "⬇ Download dubbed video";
    }
    for (const [id, kind, label] of [
      ["srt-target", "target", "⬇ Urdu subtitles (.srt)"],
      ["srt-bilingual", "bilingual", "⬇ Bilingual subtitles (.srt)"],
      ["srt-source", "source", "⬇ Source subtitles (.srt)"],
    ]) {
      const link = document.getElementById(id);
      link.href = `/api/subtitles/${currentJob}?kind=${kind}`;
      link.setAttribute("download", `${kind}_${currentJob}.srt`);
      link.textContent = label;
      link.classList.remove("hidden");
    }
    submitBtn.disabled = false;
    submitBtn.textContent = "Start dubbing";
    loadHistory();
  } else if (type === "error") {
    errorEl.textContent = ev.message;
    if (ev.detail) logLine(`Details: ${ev.detail}`);
    showSignin.classList.toggle("hidden", ev.code !== "youtube_signin");
    errorEl.classList.remove("hidden");
    submitBtn.disabled = false;
    submitBtn.textContent = "Start dubbing";
    const active = stages.querySelector("li.active");
    if (active) active.classList.remove("active");
  }
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const urlInput = document.getElementById("url").value.trim();
  const url = urlInput.startsWith("http") ? urlInput : "";
  const local_file = url ? "" : urlInput; // "/Users/…" on a Mac, "C:\\…" on Windows
  if (!url && !local_file) return;

  // reset UI
  errorEl.classList.add("hidden");
  errorEl.textContent = "";
  showSignin.classList.add("hidden");
  showGpu.classList.add("hidden");
  resultBox.classList.add("hidden");
  player.removeAttribute("src");
  player.classList.remove("hidden");
  downloadLink.classList.remove("hidden");
  document.getElementById("result-title").textContent = "✅ Dubbing complete";
  idle.classList.add("hidden");
  progressBox.classList.remove("hidden");
  logEl.innerHTML = "";
  if (appVersion) logLine(`NexaDub ${appVersion}`);
  barFill.style.width = "0%";
  statusText.textContent = "Starting…";
  stages.querySelectorAll("li").forEach((li) => li.classList.remove("active", "done"));

  submitBtn.disabled = true;
  submitBtn.textContent = "Dubbing…";

  const payload = {
    url,
    local_file,
    voice: document.getElementById("voice").value,
    model: document.getElementById("model").value,
    backend: document.getElementById("backend").value,
    source_lang: document.getElementById("source_lang").value,
    max_height: document.getElementById("max_height").value,
    tts_backend: document.getElementById("tts_backend").value,
    tts_rate: readSettings().tts_rate,
    tts_volume: readSettings().tts_volume,
    openai_api_key: "",
    openai_base_url: document.getElementById("openai_base_url").value.trim(),
    openai_model: document.getElementById("openai_model").value.trim(),
    anthropic_api_key: "",
    anthropic_model: document.getElementById("anthropic_model").value.trim(),
    services: {},
    transcribe_backend: document.getElementById("use_mlx").checked ? "mlx" : "faster-whisper",
    ollama_base_url: document.getElementById("ollama_base_url").value.trim(),
    ollama_model: document.getElementById("ollama_model").value.trim(),
    mode: document.getElementById("mode").value,
    subtitle_mode: document.getElementById("subtitle_mode").value,
    glossary: document.getElementById("glossary").value,
    llm_correct: document.getElementById("llm_correct").checked,
    tts_speedup: document.getElementById("tts_speedup").checked,
    proxy: document.getElementById("proxy").value.trim(),
    cookies_file: document.getElementById("cookies_file").value.trim(),
    cookies_browser: document.getElementById("cookies_browser").value,
  };

  try {
    localStorage.setItem("nexaDub.cookies_file", document.getElementById("cookies_file").value.trim());
    localStorage.setItem("nexaDub.cookies_browser", document.getElementById("cookies_browser").value);
  } catch (err) {
    /* ignore */
  }

  try {
    payload.openai_api_key = await openaiKey.get(payload.backend);
    payload.anthropic_api_key = await claudeKey.get(payload.backend);
    for (const id of Object.keys(SERVICES)) {
      payload.services[id] = {
        key: await serviceKeys[id].get(payload.backend),
        base_url: document.getElementById(`${id}_base_url`).value.trim(),
        model: document.getElementById(`${id}_model`).value.trim(),
      };
    }
    const resp = await fetch("/api/dub", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!resp.ok) {
      const body = await resp.json().catch(() => ({}));
      throw new Error(body.detail || `Request failed (${resp.status})`);
    }
    const data = await resp.json();
    currentJob = data.job_id;

    const es = new EventSource(`/api/stream/${currentJob}`);
    es.onmessage = (event) => {
      const ev = JSON.parse(event.data);
      handleEvent(ev);
      if (ev.type === "done" || ev.type === "error") es.close();
    };
    es.onerror = () => {
      setTimeout(() => {
        if (es.readyState === EventSource.CLOSED) return;
        fetch(`/api/job/${currentJob}`)
          .then((r) => r.json())
          .then((status) => {
            if (status.status === "error") {
              handleEvent({ type: "error", message: status.error });
              es.close();
            }
          })
          .catch(() => {});
      }, 500);
    };
  } catch (err) {
    handleEvent({ type: "error", message: err.message });
  }
});

// File pickers: hidden by .desktop-only until the desktop API is there.
for (const [buttonId, inputId, kind] of [["select_file", "url", "media"], ["select_cookies", "cookies_file", "cookies"]]) {
  document.getElementById(buttonId).addEventListener("click", async () => {
    try {
      const path = await window.pywebview.api.select_file(kind);
      if (path) document.getElementById(inputId).value = path;
    } catch (err) {
      console.error("File selection failed:", err);
    }
  });
}

loadHistory();

document.getElementById("listen").addEventListener("click", () => {
  const voice = document.getElementById("voice").value;
  const audio = new Audio(`/api/voice/preview/${encodeURIComponent(voice)}`);
  audio.play().catch(() => {});
});

// --- Dialogs ---
const aboutDialog = document.getElementById("about_dialog");
const settingsDialog = document.getElementById("settings_dialog");
for (const dialog of [aboutDialog, settingsDialog]) {
  dialog.addEventListener("click", (e) => {
    if (e.target === dialog) dialog.close();
  });
}

// --- About ---
const aboutMain = aboutDialog.querySelector(".about-main");
const licensesPane = document.getElementById("about_licenses");
const aboutInfo = document.getElementById("about_info");
const copyInfo = document.getElementById("btn_copy_info");

function showLicenses(show) {
  aboutMain.hidden = show;
  licensesPane.hidden = !show;
}

document.getElementById("btn_about").addEventListener("click", () => {
  showLicenses(false);
  aboutDialog.showModal();
});
document.getElementById("btn_about_close").addEventListener("click", () => aboutDialog.close());
document.getElementById("btn_licenses_back").addEventListener("click", () => showLicenses(false));
document.getElementById("btn_licenses").addEventListener("click", async () => {
  const box = document.getElementById("licenses_text");
  box.textContent = await fetch("/static/licenses.txt").then((r) => r.text()).catch(() => "Could not load the licenses.");
  showLicenses(true);
});
copyInfo.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(aboutInfo.textContent);
    copyInfo.textContent = "Copied";
  } catch (err) {
    window.getSelection().selectAllChildren(aboutInfo);
    copyInfo.textContent = "Press Ctrl+C or ⌘C to copy";
  }
  setTimeout(() => { copyInfo.textContent = "Copy version info"; }, 2000);
});

// The web server has no such endpoint; the version lines just stay hidden there.
fetch("/api/app/info")
  .then((r) => (r.ok ? r.json() : null))
  .then((info) => {
    if (!info) return;
    appVersion = info.version;
    document.getElementById("foot_version").textContent = `NexaDub ${info.version}`;
    const version = document.getElementById("about_version");
    version.textContent = `Version ${info.version}`;
    aboutInfo.textContent = info.details;
    version.hidden = aboutInfo.hidden = copyInfo.hidden = false;
  })
  .catch(() => {});

const REPO_URL = "https://github.com/atifrather001/nexadub";
for (const button of document.querySelectorAll("[data-link]")) {
  button.addEventListener("click", () => {
    const kind = button.dataset.link;
    if (isDesktop()) window.pywebview.api.open_link(kind);
    else window.open(kind === "issue" ? `${REPO_URL}/issues/new` : REPO_URL, "_blank", "noopener");
  });
}

// --- Check for updates (desktop): the work happens in desktop/updates.py ---
let updateTimer = null;

function showUpdate(state) {
  for (const button of document.querySelectorAll("[data-update-button]")) {
    button.textContent = state.button;
    button.dataset.action = state.action;
  }
  for (const text of document.querySelectorAll("[data-update-text]")) {
    text.textContent = state.text;
    text.classList.toggle("failed", state.status === "error");
  }
  clearTimeout(updateTimer);
  if (state.status === "checking" || state.status === "downloading") {
    updateTimer = setTimeout(async () => showUpdate(await window.pywebview.api.update_state()), 300);
  }
}
for (const button of document.querySelectorAll("[data-update-button]")) {
  button.addEventListener("click", async () => {
    showUpdate(await window.pywebview.api.update_act(button.dataset.action || "run"));
  });
}

// --- Graphics card (Windows desktop app): the work happens in desktop/cuda_setup.py ---
let gpuTimer = null;
const gpuButton = document.getElementById("gpu_button");
const gpuRemove = document.getElementById("gpu_remove");

function showGpuState(state) {
  const text = document.getElementById("gpu_text");
  text.textContent = state.text;
  text.classList.toggle("failed", state.status === "error");
  gpuButton.textContent = state.button;
  gpuButton.dataset.action = state.action;
  gpuButton.classList.toggle("hidden", !state.button);
  gpuRemove.classList.toggle("hidden", !state.remove);
  if (state.status === "ready") showGpu.classList.add("hidden");
  clearTimeout(gpuTimer);
  if (state.status === "working") {
    gpuTimer = setTimeout(async () => showGpuState(await window.pywebview.api.gpu_state()), 500);
  }
}
gpuButton.addEventListener("click", async () => {
  showGpuState(await window.pywebview.api.gpu_act(gpuButton.dataset.action));
});
gpuRemove.addEventListener("click", async () => showGpuState(await window.pywebview.api.gpu_act("remove")));

// --- Settings: defaults that fill in the main form ---
const SETTINGS_KEY = "nexaDub.settings";
// settings dialog field -> main form field
const SETTING_FIELDS = {
  whisper_model: "model",
  translation_backend: "backend",
  ollama_base_url: "ollama_base_url",
  ollama_model: "ollama_model",
  tts_backend: "tts_backend",
  tts_voice: "voice",
  tts_rate: null, // no field in the form; sent with each dub
  tts_volume: null,
  glossary: "glossary",
  proxy: "proxy",
  max_height: "max_height",
  use_mlx: "use_mlx",
  tts_speedup: "tts_speedup",
  llm_correct: "llm_correct",
};

function readSettings() {
  try {
    return JSON.parse(localStorage.getItem(SETTINGS_KEY)) || {};
  } catch (err) {
    return {};
  }
}

function setField(id, value) {
  const el = id && document.getElementById(id);
  if (!el || value === undefined) return;
  if (el.type === "checkbox") el.checked = value === true;
  else el.value = value;
}

function applySettings(settings) {
  for (const [name, formId] of Object.entries(SETTING_FIELDS)) setField(formId, settings[name]);
  showServiceSettings();
}
applySettings(readSettings());

document.getElementById("btn_settings").addEventListener("click", () => {
  const settings = readSettings();
  for (const name of Object.keys(SETTING_FIELDS)) setField(`setting_${name}`, settings[name]);
  settingsDialog.showModal();
  if (isDesktop() && document.body.classList.contains("windows")) {
    document.getElementById("gpu_setup").classList.remove("hidden");
    window.pywebview.api.gpu_state().then(showGpuState).catch(() => {});
  }
});
for (const id of ["btn_settings_close", "btn_settings_cancel"]) {
  document.getElementById(id).addEventListener("click", () => settingsDialog.close());
}
document.getElementById("btn_settings_save").addEventListener("click", () => {
  const settings = {};
  for (const name of Object.keys(SETTING_FIELDS)) {
    const el = document.getElementById(`setting_${name}`);
    settings[name] = el.type === "checkbox" ? el.checked : el.value.trim();
  }
  try {
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings));
  } catch (err) {
    /* applies until the app closes */
  }
  applySettings(settings);
  settingsDialog.close();
});

// Small was the default up to 2.1.4, and mishears too much to translate well. Raise
// it once; choosing Small again after that is respected.
function raiseSpeechModel() {
  const done = "nexaDub.speechModelRaised";
  if (localStorage.getItem(done)) return;
  localStorage.setItem(done, "1");
  const settings = readSettings();
  if ((settings.whisper_model || "small") !== "small") return;
  settings.whisper_model = "large-v3-turbo";
  localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings));
  applySettings(settings);
}

// --- Desktop-only controls ---
function enableDesktop() {
  if (!isDesktop()) return;
  if (document.body.classList.contains("desktop")) return;
  document.body.classList.add("desktop");
  raiseSpeechModel();
  openaiKey.store(); // moves a key saved by 2.1.2 or older
  window.pywebview.api.update_state().then(showUpdate).catch(() => {});
}
window.addEventListener("pywebviewready", enableDesktop);
enableDesktop();

// Disable the MLX Whisper checkbox when the platform doesn't support it
// (e.g. Windows / non-Apple-Silicon). Falls back to faster-whisper.
fetch("/api/system/info")
  .then((r) => (r.ok ? r.json() : null))
  .then((info) => {
    if (!info) return;
    // Browsers whose sign-in yt-dlp can't read there (Chrome's app-bound encryption).
    const unreadable = { Windows: ["chrome", "edge", "brave", "chromium", "safari"], Linux: ["safari"] }[info.platform] || [];
    for (const name of unreadable) {
      document.querySelector(`#cookies_browser option[value="${name}"]`).remove();
    }
    document.body.classList.toggle("windows", info.platform === "Windows");
    document.getElementById("setting_output_dir").value = info.output_dir || "";
    if (info.mlx_available === false) {
      for (const id of ["use_mlx", "setting_use_mlx"]) {
        const cb = document.getElementById(id);
        cb.checked = false;
        cb.closest("label").style.display = "none";
      }
    }
  })
  .catch(() => {});


// In the desktop app the webview cannot handle <a download> links natively
// (it navigates to the file and shows a blank page). Intercept them and use
// the native save dialog via the pywebview API instead.
document.addEventListener("click", async (e) => {
  if (!isDesktop()) return;
  const target = e.target && e.target.closest ? e.target.closest("a[download]") : null;
  if (!target) return;
  const href = target.getAttribute("href") || "";
  const m = href.match(/\/api\/(?:download|subtitles)\/([0-9a-f]{12})/);
  if (!m) return;
  e.preventDefault();
  const jobId = m[1];
  let kind = "video";
  if (href.includes("/api/subtitles/")) {
    const q = href.split("?")[1] || "";
    kind = new URLSearchParams(q).get("kind") || "target";
  }
  try {
    const saved = await window.pywebview.api.save_output(jobId, kind);
    if (saved) alert("Saved to:\n" + saved);
  } catch (err) {
    alert("Save failed: " + err);
  }
});
