const state = {
  profiles: [],
  history: [],
  engines: {},
  modelStats: {},
  chatAttachment: null,
  cloneUpload: null,
  vcUpload: null,
  selectedEngine: "heavy",
  cloneDraftUrl: null,
  designDraftUrl: null,
  ttsProfileId: "",
  vcProfileId: "",
  pickerTarget: "tts",
  activeAudio: null,
};

const VIEW_TITLES = {
  home: "Главная",
  voices: "Библиотека голосов",
  tts: "Синтез речи",
  creation: "Создание голоса",
  changer: "Замена голоса",
};

// ---------- Helpers ----------
function toast(msg, type = "info") {
  const box = document.getElementById("toastContainer");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = msg;
  box.appendChild(el);
  setTimeout(() => el.remove(), 4000);
}

async function apiJson(url, options = {}) {
  const res = await fetch(url, options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `Ошибка ${res.status}`);
  }
  return data;
}

function formatMetrics(metrics) {
  if (!metrics) return "";
  const parts = [];
  if (metrics.elapsed_sec != null) parts.push(`${metrics.elapsed_sec}с`);
  if (metrics.tokens_per_sec != null) parts.push(`${metrics.tokens_per_sec} ток/с`);
  return parts.join(" • ");
}

function formatTime(sec) {
  if (!isFinite(sec) || sec < 0) return "0:00";
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${s < 10 ? "0" : ""}${s}`;
}

// ---------- Mesh Gradient Canvas Orbs ----------
function drawMeshOrb(canvas, t) {
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  const w = canvas.width;
  const h = canvas.height;
  let colors = ["#ffffff", "#a3a3a3", "#525252"];
  let isRainbow = canvas.dataset.rainbow === "true";
  if (isRainbow) {
    // Analogous neighboring spectrum hues drifting continuously over time
    const base = (t * 22) % 360;
    colors = [
      `hsl(${base}, 92%, 62%)`,
      `hsl(${(base + 28) % 360}, 90%, 58%)`,
      `hsl(${(base + 54) % 360}, 88%, 56%)`,
    ];
  } else {
    try {
      const parsed = JSON.parse(canvas.dataset.colors || "[]");
      if (Array.isArray(parsed) && parsed.length >= 2) colors = parsed;
    } catch {}
  }

  const seed = (canvas.dataset.seed ? Number(canvas.dataset.seed) : 1.7);
  ctx.clearRect(0, 0, w, h);
  ctx.fillStyle = "#0e0e0e";
  ctx.fillRect(0, 0, w, h);

  ctx.globalCompositeOperation = "lighter";
  const rPulse0 = 0.64 + 0.12 * Math.sin(t * 0.8 + seed);
  const rPulse1 = 0.60 + 0.12 * Math.cos(t * 0.95 + seed * 1.3);
  const rPulse2 = 0.56 + 0.12 * Math.sin(t * 1.15 + seed * 2.1);
  const blobs = [
    {
      x: w * (0.5 + 0.30 * Math.cos(t * 0.75 + seed)),
      y: h * (0.5 + 0.30 * Math.sin(t * 0.95 + seed)),
      r: w * rPulse0,
      color: colors[0],
    },
    {
      x: w * (0.5 + 0.28 * Math.sin(t * 0.65 + seed * 2.1)),
      y: h * (0.5 + 0.28 * Math.cos(t * 1.05 + seed * 1.4)),
      r: w * rPulse1,
      color: colors[1] || colors[0],
    },
    {
      x: w * (0.5 + 0.26 * Math.cos(t * 1.1 + seed * 3.0)),
      y: h * (0.5 + 0.26 * Math.sin(t * 0.7 + seed * 0.7)),
      r: w * rPulse2,
      color: colors[2] || colors[1] || colors[0],
    },
  ];

  for (const b of blobs) {
    const grad = ctx.createRadialGradient(b.x, b.y, 0, b.x, b.y, b.r);
    grad.addColorStop(0, b.color);
    grad.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, w, h);
  }
  ctx.globalCompositeOperation = "source-over";

  // Subtle specular sheen
  const sheen = ctx.createRadialGradient(w * 0.3, h * 0.25, 0, w * 0.3, h * 0.25, w * 0.5);
  sheen.addColorStop(0, "rgba(255,255,255,0.28)");
  sheen.addColorStop(1, "rgba(255,255,255,0)");
  ctx.fillStyle = sheen;
  ctx.fillRect(0, 0, w, h);
}

function startMeshOrbEngine() {
  const tick = (now) => {
    const t = now * 0.001;
    document.querySelectorAll("canvas.mesh-orb").forEach((c, idx) => {
      if (c.offsetParent === null) return;
      if (!c.dataset.seed) c.dataset.seed = String((idx + 1) * 1.37);
      drawMeshOrb(c, t);
    });
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

// ---------- Custom Audio Player ----------
function destroyCustomPlayer(container) {
  if (container && container._audio) {
    try {
      container._audio.pause();
      container._audio.src = "";
    } catch {}
    container._audio = null;
  }
}

function mountCustomPlayer(containerOrId, src, autoPlay = false) {
  const container =
    typeof containerOrId === "string"
      ? document.getElementById(containerOrId)
      : containerOrId;
  if (!container) return;
  destroyCustomPlayer(container);
  container.innerHTML = "";
  if (!src) return;

  const audio = new Audio(src);
  audio.preload = "metadata";
  container._audio = audio;

  const root = document.createElement("div");
  root.className = "vox-player";
  root.innerHTML = `
    <button type="button" class="vp-play" title="Воспроизвести / Пауза">▶</button>
    <span class="vp-time">0:00 / 0:00</span>
    <div class="vp-seek"><div class="vp-fill"></div></div>
  `;

  const playBtn = root.querySelector(".vp-play");
  const timeEl = root.querySelector(".vp-time");
  const seekBar = root.querySelector(".vp-seek");
  const fillEl = root.querySelector(".vp-fill");

  const updateTime = () => {
    const cur = audio.currentTime || 0;
    const dur = audio.duration || 0;
    timeEl.textContent = `${formatTime(cur)} / ${formatTime(dur)}`;
    fillEl.style.width = dur > 0 ? `${Math.min(100, (cur / dur) * 100)}%` : "0%";
  };

  playBtn.onclick = () => {
    if (audio.paused) {
      if (state.activeAudio && state.activeAudio !== audio) {
        state.activeAudio.pause();
      }
      state.activeAudio = audio;
      audio.play().catch(() => {});
    } else {
      audio.pause();
    }
  };

  audio.onplay = () => { playBtn.textContent = "❚❚"; };
  audio.onpause = () => { playBtn.textContent = "▶"; };
  audio.onended = () => { playBtn.textContent = "▶"; fillEl.style.width = "0%"; };
  audio.onloadedmetadata = updateTime;
  audio.ontimeupdate = updateTime;

  seekBar.onclick = (e) => {
    if (!audio.duration) return;
    const rect = seekBar.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    audio.currentTime = ratio * audio.duration;
  };

  container.appendChild(root);
  if (autoPlay) {
    if (state.activeAudio && state.activeAudio !== audio) state.activeAudio.pause();
    state.activeAudio = audio;
    audio.play().catch(() => {});
  }
}

function setupDropZone(element, onFile) {
  if (!element) return;
  ["dragenter", "dragover"].forEach((ev) => {
    element.addEventListener(ev, (e) => {
      e.preventDefault();
      e.stopPropagation();
      element.classList.add("drag-over");
    });
  });
  ["dragleave", "drop"].forEach((ev) => {
    element.addEventListener(ev, (e) => {
      e.preventDefault();
      e.stopPropagation();
      element.classList.remove("drag-over");
    });
  });
  element.addEventListener("drop", (e) => {
    const file = e.dataTransfer?.files?.[0];
    if (file) onFile(file);
  });
}

function switchView(viewId) {
  if (!viewId) return;
  document.querySelectorAll(".nav-item[data-view]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === viewId);
  });
  document.querySelectorAll(".view").forEach((sec) => {
    sec.classList.toggle("active", sec.id === `view-${viewId}`);
  });
  document.getElementById("topbarTitle").textContent = VIEW_TITLES[viewId] || "";
}

async function uploadAudioFile(fileOrBlob, filename = "recording.webm") {
  const fd = new FormData();
  fd.append("file", fileOrBlob, filename);
  return apiJson("/api/upload", { method: "POST", body: fd });
}

function createMicRecorder(buttonEl, onRecorded) {
  let recorder = null;
  let chunks = [];
  let stream = null;
  const origLabel = buttonEl.textContent.trim();

  buttonEl.addEventListener("click", async () => {
    if (recorder && recorder.state === "recording") {
      recorder.stop();
      buttonEl.classList.remove("recording");
      if (origLabel) buttonEl.textContent = origLabel;
      return;
    }

    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      chunks = [];
      recorder = new MediaRecorder(stream);
      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) chunks.push(e.data);
      };
      recorder.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
        try {
          const uploaded = await uploadAudioFile(blob, "mic_record.webm");
          onRecorded(uploaded);
        } catch (err) {
          toast(err.message, "error");
        }
      };
      recorder.start();
      buttonEl.classList.add("recording");
      if (origLabel) buttonEl.textContent = "Стоп...";
    } catch (err) {
      toast("Нет доступа к микрофону: " + err.message, "error");
    }
  });
}

function estimateEta(modelId, textLen = 0) {
  const st = state.modelStats?.[modelId];
  if (!st || !st.runs) return "";
  if (textLen > 0 && st.avg_tps > 0) {
    const estTokens = Math.max(1, textLen / 3.5);
    const estSec = Math.max(0.2, estTokens / st.avg_tps);
    return `~${estSec.toFixed(1)} с (${st.avg_tps} ток/с)`;
  }
  return `~${Number(st.avg_sec_per_run).toFixed(1)} с`;
}

function updateAllEtas() {
  const ttsEl = document.getElementById("ttsEta");
  if (ttsEl) {
    const txtLen = (document.getElementById("ttsText")?.value || "").trim().length;
    ttsEl.textContent = estimateEta(state.selectedEngine, txtLen || 45);
  }
  const cloneEl = document.getElementById("cloneEta");
  if (cloneEl) {
    const eng = document.getElementById("cloneEngineSelect")?.value || "heavy";
    cloneEl.textContent = estimateEta(eng, 65);
  }
  const designEl = document.getElementById("designEta");
  if (designEl) {
    designEl.textContent = estimateEta("voice_design", 75);
  }
  const vcEl = document.getElementById("vcEta");
  if (vcEl) {
    const eng = document.getElementById("vcEngineSelect")?.value || "heavy";
    vcEl.textContent = estimateEta(eng, 80);
  }
}

// ---------- Data Loaders ----------
async function refreshStatus() {
  const btn = document.getElementById("recheckModelsBtn");
  const body = document.getElementById("modelsPopoverBody");
  const summaryEl = document.getElementById("modelsTriggerSummary");
  const summaryDot = document.getElementById("modelsSummaryDot");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Проверка...";
  }
  try {
    const data = await apiJson("/api/status");
    state.engines = data.engines || {};
    state.modelStats = data.model_stats || {};
    const models = data.models || [];
    const labsLink = document.getElementById("labsNavLink");
    if (labsLink && data.labs_url) {
      labsLink.href = data.labs_url;
    }

    const readyCount = models.filter((m) => m.ok).length;
    if (summaryEl) summaryEl.textContent = `Модели • ${readyCount}/${models.length}`;
    if (summaryDot) {
      summaryDot.className = readyCount === models.length ? "msc-dot" : "msc-dot partial";
    }

    // Update TTS card availability tags
    for (const [eid, einfo] of Object.entries(state.engines)) {
      const tag = document.querySelector(`[data-status-badge="${eid}"]`);
      if (tag) tag.textContent = einfo.status_text || einfo.badge;
    }

    // Group models Antigravity-style
    const groups = new Map();
    for (const m of models) {
      const g = m.group || "Модели";
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g).push(m);
    }

    body.innerHTML = "";
    for (const [groupName, items] of groups.entries()) {
      const title = document.createElement("div");
      title.className = "mp-group-title";
      title.textContent = groupName;
      body.appendChild(title);

      for (const m of items) {
        const row = document.createElement("div");
        row.className = "mp-row";
        row.title = m.detail || "";
        const speedStr = m.runs > 0
          ? (m.avg_tps > 0 ? ` • ${m.avg_tps} ток/с (~${m.avg_sec_per_run}с)` : ` • ~${m.avg_sec_per_run}с`)
          : "";
        row.innerHTML = `
          <div class="mp-row-left">
            <div class="mp-row-name"></div>
            <div class="mp-row-detail"></div>
          </div>
          <div class="mp-row-right">
            <span></span>
            <span class="status-badge-circle ${m.ok ? "ok" : "fail"}">${m.ok ? "+" : "−"}</span>
          </div>
        `;
        row.querySelector(".mp-row-name").textContent = m.name;
        row.querySelector(".mp-row-detail").textContent = (m.detail || "") + speedStr;
        row.querySelector(".mp-row-right span").textContent = m.state || (m.ok ? "Готов" : "Оффлайн");
        body.appendChild(row);
      }
    }
    updateAllEtas();
  } catch (err) {
    if (body) body.innerHTML = `<div class="mp-row-detail">${err.message}</div>`;
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "Проверить";
    }
  }
}

async function loadProfiles() {
  const data = await apiJson("/api/profiles");
  state.profiles = data.profiles || [];
  if (!state.ttsProfileId || !state.profiles.some((p) => p.id === state.ttsProfileId)) {
    state.ttsProfileId = state.profiles[0]?.id || "";
  }
  if (!state.vcProfileId || !state.profiles.some((p) => p.id === state.vcProfileId)) {
    state.vcProfileId = state.profiles[0]?.id || "";
  }
  syncProfileTriggers();
  renderVoicesGrid();
}

async function loadHistory() {
  const data = await apiJson("/api/history");
  state.history = data.items || [];
  renderHistory();
}

function syncProfileTriggers() {
  const applyTrigger = (profileId, nameElId, orbElId, triggerId) => {
    const p = state.profiles.find((x) => x.id === profileId);
    const nameEl = document.getElementById(nameElId);
    const orbEl = document.getElementById(orbElId);
    const triggerEl = document.getElementById(triggerId);
    if (nameEl) nameEl.textContent = p ? p.name : "Нет профилей";
    if (orbEl && p?.orb_colors) {
      orbEl.dataset.colors = JSON.stringify(p.orb_colors);
    }
    if (triggerEl && p?.accent_color) {
      triggerEl.style.setProperty("--profile-accent", p.accent_color);
    }
  };
  applyTrigger(state.ttsProfileId, "ttsSelectedName", "ttsSelectedOrb", "ttsProfileTrigger");
  applyTrigger(state.vcProfileId, "vcSelectedName", "vcSelectedOrb", "vcProfileTrigger");
}

// ---------- Blur Overlay Voice Picker ----------
function renderVoicePickerGrid(filterText = "") {
  const grid = document.getElementById("voicePickerGrid");
  grid.innerHTML = "";
  const q = filterText.trim().toLowerCase();
  const currentId = state.pickerTarget === "changer" ? state.vcProfileId : state.ttsProfileId;
  const filtered = state.profiles.filter(
    (p) => !q || p.name.toLowerCase().includes(q) || (p.description || "").toLowerCase().includes(q)
  );

  if (!filtered.length) {
    grid.innerHTML = `<div class="vc-empty">Профили не найдены</div>`;
    return;
  }

  for (const p of filtered) {
    const item = document.createElement("div");
    item.className = `vo-item ${p.id === currentId ? "selected" : ""}`;
    if (p.accent_color) item.style.setProperty("--profile-accent", p.accent_color);
    const colorsAttr = JSON.stringify(p.orb_colors || ["#ffffff", "#a3a3a3", "#525252"]);
    item.innerHTML = `
      <canvas class="mesh-orb voice-orb" width="84" height="84" data-colors='${colorsAttr}'></canvas>
      <div class="vo-item-info">
        <div class="vo-item-title"></div>
        <div class="vo-item-desc"></div>
      </div>
      ${p.audio_url ? `<button type="button" class="vo-preview-btn" title="Прослушать">▶</button>` : ""}
    `;
    item.querySelector(".vo-item-title").textContent = p.name;
    item.querySelector(".vo-item-desc").textContent =
      p.description || (p.source_type === "audio" ? "Клон по аудио" : "Дизайн по тексту");

    const prevBtn = item.querySelector(".vo-preview-btn");
    if (prevBtn) {
      prevBtn.onclick = (e) => {
        e.stopPropagation();
        if (state.activeAudio) state.activeAudio.pause();
        const a = new Audio(p.audio_url);
        state.activeAudio = a;
        a.play().catch(() => {});
      };
    }

    item.onclick = () => {
      if (state.pickerTarget === "changer") {
        state.vcProfileId = p.id;
      } else {
        state.ttsProfileId = p.id;
      }
      syncProfileTriggers();
      closeVoicePicker();
    };
    grid.appendChild(item);
  }
}

function openVoicePicker(target) {
  state.pickerTarget = target;
  const search = document.getElementById("voicePickerSearch");
  search.value = "";
  renderVoicePickerGrid("");
  document.getElementById("voicePickerOverlay").classList.add("open");
  setTimeout(() => search.focus(), 60);
}

function closeVoicePicker() {
  document.getElementById("voicePickerOverlay").classList.remove("open");
}

function renderVoicesGrid() {
  const grid = document.getElementById("voicesGrid");
  grid.querySelectorAll(".voice-card-player").forEach(destroyCustomPlayer);
  grid.innerHTML = "";
  if (!state.profiles.length) {
    grid.innerHTML = `<div class="vc-empty">Нет сохранённых профилей</div>`;
    return;
  }
  for (const p of state.profiles) {
    const card = document.createElement("div");
    card.className = "voice-card";
    if (p.accent_color) card.style.setProperty("--profile-accent", p.accent_color);
    const colorsAttr = JSON.stringify(p.orb_colors || ["#ffffff", "#a3a3a3", "#525252"]);
    const params = p.params || {};
    const hasAdapter = typeof params.adapter_loss === "number";
    const adapterBadge = hasAdapter
      ? `<span class="voice-tag adapter-tag">Адаптер дообучен (loss: ${params.adapter_loss.toFixed(4)})</span>`
      : "";
    card.innerHTML = `
      <div class="voice-card-head">
        <canvas class="mesh-orb voice-orb" width="84" height="84" data-colors='${colorsAttr}'></canvas>
        <div>
          <div class="voice-card-title"></div>
          <div class="voice-tags-row">
            <span class="voice-tag">${p.source_type === "audio" ? "Клон" : "Дизайн"}</span>
            ${adapterBadge}
          </div>
        </div>
      </div>
      <p></p>
      <div class="custom-player-slot voice-card-player"></div>
      <div class="voice-card-actions">
        <button class="btn-secondary btn-sm use-tts-btn">В синтез</button>
        <button class="btn-secondary btn-sm use-vc-btn">В замену</button>
        <button class="btn-secondary btn-sm finetune-voice-btn">${hasAdapter ? "Переобучить" : "Дообучить"}</button>
        <button class="btn-ghost btn-sm del-voice-btn">Удалить</button>
      </div>
    `;
    card.querySelector(".voice-card-title").textContent = p.name;
    card.querySelector("p").textContent = p.description || "";
    if (p.audio_url) {
      mountCustomPlayer(card.querySelector(".voice-card-player"), p.audio_url);
    }

    card.querySelector(".use-tts-btn").onclick = () => {
      state.ttsProfileId = p.id;
      syncProfileTriggers();
      switchView("tts");
    };
    card.querySelector(".use-vc-btn").onclick = () => {
      state.vcProfileId = p.id;
      syncProfileTriggers();
      switchView("changer");
    };
    const ftBtn = card.querySelector(".finetune-voice-btn");
    ftBtn.onclick = async () => {
      ftBtn.disabled = true;
      ftBtn.textContent = "Обучение...";
      try {
        const res = await apiJson(`/api/profiles/${p.id}/finetune`, { method: "POST" });
        const m = res.metrics || {};
        toast(`Адаптер дообучен: loss ${m.initial_loss} → ${m.final_loss} (${m.epochs} эпох)`, "success");
        await loadProfiles();
      } catch (err) {
        toast(err.message, "error");
        ftBtn.disabled = false;
        ftBtn.textContent = hasAdapter ? "Переобучить" : "Дообучить";
      }
    };
    card.querySelector(".del-voice-btn").onclick = async () => {
      try {
        await apiJson(`/api/profiles/${p.id}`, { method: "DELETE" });
        toast(`Профиль «${p.name}» удалён`, "success");
        await loadProfiles();
      } catch (err) {
        toast(err.message, "error");
      }
    };
    grid.appendChild(card);
  }
}

function renderHistory() {
  const list = document.getElementById("historyList");
  list.querySelectorAll(".history-player").forEach(destroyCustomPlayer);
  list.innerHTML = "";
  if (!state.history.length) {
    list.innerHTML = `<div class="vc-empty">История пуста</div>`;
    return;
  }
  for (const h of state.history) {
    const el = document.createElement("div");
    el.className = "history-item";
    const engLabel = ENGINE_LABELS[h.engine] || h.engine;
    el.innerHTML = `
      <div class="history-top">
        <strong></strong>
        <div class="history-top-right">
          <span>${engLabel} • ${h.duration_sec}с</span>
          <button type="button" class="history-del-btn" title="Удалить">&times;</button>
        </div>
      </div>
      <div class="history-text"></div>
      <div class="custom-player-slot history-player"></div>
    `;
    el.querySelector(".history-top strong").textContent = h.profile_name;
    el.querySelector(".history-text").textContent =
      (h.text || "").slice(0, 100) + ((h.text || "").length > 100 ? "..." : "");
    el.querySelector(".history-del-btn").onclick = async () => {
      try {
        await apiJson(`/api/history/${h.id}`, { method: "DELETE" });
        await loadHistory();
      } catch (err) {
        toast(err.message, "error");
      }
    };
    mountCustomPlayer(el.querySelector(".history-player"), h.audio_url);
    list.appendChild(el);
  }
}

// ---------- Gemma Chat-to-Form Auto-fill ----------
function applyFormDataFromAssistant(intent, formData) {
  if (!formData) return "tts";

  if (intent === "tts") {
    if (formData.text) {
      const ta = document.getElementById("ttsText");
      ta.value = formData.text;
      document.getElementById("ttsCharCount").textContent = `${ta.value.length} символов`;
    }
    if (formData.profile_id) {
      state.ttsProfileId = formData.profile_id;
      syncProfileTriggers();
    }
    if (formData.engine) selectTtsEngine(formData.engine);
    if (formData.stability != null) {
      document.getElementById("ttsStability").value = formData.stability;
      document.getElementById("ttsStabilityVal").textContent = Number(formData.stability).toFixed(2);
    }
    if (formData.similarity != null) {
      document.getElementById("ttsSimilarity").value = formData.similarity;
      document.getElementById("ttsSimilarityVal").textContent = Number(formData.similarity).toFixed(2);
    }
    if (formData.speed != null) {
      document.getElementById("ttsSpeed").value = formData.speed;
      document.getElementById("ttsSpeedVal").textContent = `${Number(formData.speed).toFixed(2)}x`;
    }
    if (formData.language) document.getElementById("ttsLanguage").value = formData.language;
    return "tts";
  }

  if (intent === "voice_clone") {
    if (formData.name) document.getElementById("cloneName").value = formData.name;
    if (formData.description) document.getElementById("cloneDesc").value = formData.description;
    if (formData.audio_id && state.chatAttachment?.file_id === formData.audio_id) {
      setCloneUploadedFile(state.chatAttachment);
    }
    return "creation";
  }

  if (intent === "voice_design") {
    if (formData.name) document.getElementById("designName").value = formData.name;
    if (formData.prompt) document.getElementById("designPrompt").value = formData.prompt;
    if (formData.gender) document.getElementById("designGender").value = formData.gender;
    if (formData.pitch_semitones != null) {
      document.getElementById("designPitch").value = formData.pitch_semitones;
      document.getElementById("designPitchVal").textContent = `${Number(formData.pitch_semitones).toFixed(1)} st`;
    }
    if (formData.warmth != null) {
      document.getElementById("designWarmth").value = formData.warmth;
      document.getElementById("designWarmthVal").textContent = Number(formData.warmth).toFixed(2);
    }
    if (formData.speed != null) {
      document.getElementById("designSpeed").value = formData.speed;
      document.getElementById("designSpeedVal").textContent = `${Number(formData.speed).toFixed(2)}x`;
    }
    return "creation";
  }

  if (intent === "voice_change") {
    if (formData.profile_id) {
      state.vcProfileId = formData.profile_id;
      syncProfileTriggers();
    }
    if (formData.engine) document.getElementById("vcEngineSelect").value = formData.engine;
    if (formData.mode) document.getElementById("vcModeSelect").value = formData.mode;
    if (formData.speed != null) {
      document.getElementById("vcSpeed").value = formData.speed;
      document.getElementById("vcSpeedVal").textContent = `${Number(formData.speed).toFixed(2)}x`;
    }
    if (formData.source_audio_id && state.chatAttachment?.file_id === formData.source_audio_id) {
      setVcUploadedFile(state.chatAttachment);
    }
    return "changer";
  }

  if (intent === "design_and_tts") {
    if (formData.text) {
      const ta = document.getElementById("ttsText");
      ta.value = formData.text;
      document.getElementById("ttsCharCount").textContent = `${ta.value.length} символов`;
    }
    if (formData.voice_name) document.getElementById("designName").value = formData.voice_name;
    if (formData.voice_prompt) document.getElementById("designPrompt").value = formData.voice_prompt;
    if (formData.gender) document.getElementById("designGender").value = formData.gender;
    if (formData.pitch_semitones != null) {
      document.getElementById("designPitch").value = formData.pitch_semitones;
      document.getElementById("designPitchVal").textContent = `${Number(formData.pitch_semitones).toFixed(1)} st`;
    }
    return "tts";
  }

  return "tts";
}

function appendChatMessage(role, text, targetView = null, metrics = null) {
  const hero = document.querySelector("#view-home .home-hero");
  if (hero) hero.classList.add("has-messages");
  const feed = document.getElementById("chatFeed");
  feed.classList.remove("hidden");
  const msg = document.createElement("div");
  msg.className = `chat-msg ${role}`;
  const mText = formatMetrics(metrics);
  msg.innerHTML = `
    <div class="chat-msg-head">
      <strong>${role === "user" ? "Вы" : "Gemma"}</strong>
      <span>${mText ? `<span class="metric-pill">${mText}</span> ` : ""}${new Date().toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" })}</span>
    </div>
    <div class="chat-msg-body"></div>
  `;
  msg.querySelector(".chat-msg-body").textContent = text;
  feed.prepend(msg);
  return msg;
}

function renderProfileOptionsHtml(selectedId) {
  return state.profiles
    .map((p) => `<option value="${p.id}" ${p.id === selectedId ? "selected" : ""}>${p.name}</option>`)
    .join("");
}

function renderEngineOptionsHtml(selectedEng) {
  return Object.entries(ENGINE_LABELS)
    .map(([id, label]) => `<option value="${id}" ${id === selectedEng ? "selected" : ""}>${label}</option>`)
    .join("");
}

function appendChatActionCard(res, targetView) {
  const msg = appendChatMessage("assistant", res.reply, null, res.metrics);
  const fd = res.form_data || {};
  const intent = res.intent || "tts";

  const box = document.createElement("div");
  box.className = "chat-confirm-box";

  if (intent === "tts") {
    const profId = fd.profile_id || state.profiles[0]?.id || "";
    const eng = ENGINE_LABELS[fd.engine] ? fd.engine : "heavy";
    box.innerHTML = `
      <div>
        <label>Текст для озвучки</label>
        <textarea class="cc-tts-text" rows="3"></textarea>
      </div>
      <div class="chat-confirm-grid">
        <div>
          <label>Профиль голоса</label>
          <select class="cc-profile">${renderProfileOptionsHtml(profId)}</select>
        </div>
        <div>
          <label>Модель</label>
          <select class="cc-engine">${renderEngineOptionsHtml(eng)}</select>
        </div>
        <div>
          <label>Скорость</label>
          <input type="text" class="cc-speed" value="${fd.speed ?? 1.0}" />
        </div>
      </div>
    `;
    box.querySelector(".cc-tts-text").value = fd.text || "";
  } else if (intent === "design_and_tts") {
    const eng = ENGINE_LABELS[fd.engine] ? fd.engine : "heavy";
    box.innerHTML = `
      <div class="chat-confirm-grid">
        <div>
          <label>Шаг 1: Имя нового профиля</label>
          <input type="text" class="cc-dt-vname" />
        </div>
        <div>
          <label>Пол / база</label>
          <select class="cc-dt-gender">
            <option value="male" ${fd.gender === "male" ? "selected" : ""}>Мужской</option>
            <option value="female" ${fd.gender === "female" ? "selected" : ""}>Женский</option>
            <option value="neutral" ${fd.gender === "neutral" ? "selected" : ""}>Нейтральный</option>
          </select>
        </div>
        <div>
          <label>Высота (st)</label>
          <input type="text" class="cc-dt-pitch" value="${fd.pitch_semitones ?? -2.5}" />
        </div>
      </div>
      <div>
        <label>Описание тембра</label>
        <input type="text" class="cc-dt-vprompt" />
      </div>
      <div>
        <label>Шаг 2: Текст для озвучки</label>
        <textarea class="cc-dt-text" rows="3"></textarea>
      </div>
      <div class="chat-confirm-grid">
        <div>
          <label>Модель TTS</label>
          <select class="cc-dt-engine">${renderEngineOptionsHtml(eng)}</select>
        </div>
        <div>
          <label>Скорость</label>
          <input type="text" class="cc-dt-speed" value="${fd.speed ?? 1.0}" />
        </div>
      </div>
    `;
    box.querySelector(".cc-dt-vname").value = fd.voice_name || "Новый голос";
    box.querySelector(".cc-dt-vprompt").value = fd.voice_prompt || "";
    box.querySelector(".cc-dt-text").value = fd.text || "";
  } else if (intent === "voice_design") {
    box.innerHTML = `
      <div class="chat-confirm-grid">
        <div>
          <label>Название профиля</label>
          <input type="text" class="cc-d-name" />
        </div>
        <div>
          <label>Пол / база</label>
          <select class="cc-d-gender">
            <option value="male" ${fd.gender === "male" ? "selected" : ""}>Мужской</option>
            <option value="female" ${fd.gender === "female" ? "selected" : ""}>Женский</option>
            <option value="neutral" ${fd.gender === "neutral" ? "selected" : ""}>Нейтральный</option>
          </select>
        </div>
      </div>
      <div>
        <label>Описание голоса</label>
        <textarea class="cc-d-prompt" rows="2"></textarea>
      </div>
    `;
    box.querySelector(".cc-d-name").value = fd.name || "Новый голос";
    box.querySelector(".cc-d-prompt").value = fd.prompt || "";
  } else if (intent === "voice_clone") {
    box.innerHTML = `
      <div class="chat-confirm-grid">
        <div>
          <label>Название профиля</label>
          <input type="text" class="cc-c-name" />
        </div>
        <div>
          <label>Модель</label>
          <select class="cc-c-engine">${renderEngineOptionsHtml("heavy")}</select>
        </div>
      </div>
    `;
    box.querySelector(".cc-c-name").value = fd.name || "Мой голос";
  } else if (intent === "voice_change") {
    const profId = fd.profile_id || state.profiles[0]?.id || "";
    const eng = ENGINE_LABELS[fd.engine] ? fd.engine : "heavy";
    box.innerHTML = `
      <div class="chat-confirm-grid">
        <div>
          <label>Целевой профиль</label>
          <select class="cc-vc-profile">${renderProfileOptionsHtml(profId)}</select>
        </div>
        <div>
          <label>Модель</label>
          <select class="cc-vc-engine">${renderEngineOptionsHtml(eng)}</select>
        </div>
        <div>
          <label>Метод</label>
          <select class="cc-vc-mode">
            <option value="asr_tts" ${fd.mode !== "timbre_dsp" ? "selected" : ""}>Whisper → TTS</option>
            <option value="timbre_dsp" ${fd.mode === "timbre_dsp" ? "selected" : ""}>Замена тембра</option>
          </select>
        </div>
      </div>
    `;
  }

  const actions = document.createElement("div");
  actions.className = "chat-msg-actions";
  const confirmBtn = document.createElement("button");
  confirmBtn.type = "button";
  confirmBtn.className = "btn-primary btn-sm confirm-run-btn";
  confirmBtn.textContent =
    intent === "design_and_tts"
      ? "Подтвердить и выполнить (2 шага)"
      : "Подтвердить и сгенерировать";

  const openTabBtn = document.createElement("button");
  openTabBtn.type = "button";
  openTabBtn.className = "btn-ghost btn-sm";
  openTabBtn.textContent = `В редактор: ${VIEW_TITLES[targetView] || targetView}`;
  openTabBtn.onclick = () => switchView(targetView);

  actions.appendChild(confirmBtn);
  actions.appendChild(openTabBtn);
  box.appendChild(actions);

  const resultSlot = document.createElement("div");
  resultSlot.className = "chat-confirm-result hidden";
  box.appendChild(resultSlot);

  confirmBtn.onclick = async () => {
    confirmBtn.disabled = true;
    confirmBtn.textContent = "Генерация...";
    try {
      let audioUrl = "";
      let mData = null;
      let dlName = "vox_output.wav";

      if (intent === "tts") {
        const ttsRes = await apiJson("/api/tts", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            profile_id: box.querySelector(".cc-profile").value,
            text: box.querySelector(".cc-tts-text").value.trim(),
            engine: box.querySelector(".cc-engine").value,
            speed: Number(box.querySelector(".cc-speed").value) || 1.0,
            language: "ru",
          }),
        });
        audioUrl = ttsRes.item.audio_url;
        mData = ttsRes.metrics;
        dlName = "tts_chat.wav";
        await Promise.all([loadHistory(), refreshStatus()]);
      } else if (intent === "design_and_tts") {
        confirmBtn.textContent = "Шаг 1/2: Создание голоса...";
        const dRes = await apiJson("/api/profiles/design", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: box.querySelector(".cc-dt-vname").value.trim() || "Новый голос",
            prompt: box.querySelector(".cc-dt-vprompt").value.trim() || "Естественный голос",
            gender: box.querySelector(".cc-dt-gender").value,
            pitch_semitones: Number(box.querySelector(".cc-dt-pitch").value) || 0,
            warmth: Number(fd.warmth ?? 0.2),
            speed: Number(box.querySelector(".cc-dt-speed").value) || 1.0,
            preview_only: false,
          }),
        });
        confirmBtn.textContent = "Шаг 2/2: Озвучка текста...";
        const ttsRes = await apiJson("/api/tts", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            profile_id: dRes.profile.id,
            text: box.querySelector(".cc-dt-text").value.trim(),
            engine: box.querySelector(".cc-dt-engine").value,
            speed: Number(box.querySelector(".cc-dt-speed").value) || 1.0,
            language: "ru",
          }),
        });
        audioUrl = ttsRes.item.audio_url;
        mData = ttsRes.metrics;
        dlName = "designed_tts.wav";
        await Promise.all([loadProfiles(), loadHistory(), refreshStatus()]);
        toast(`Профиль «${dRes.profile.name}» создан и озвучен`, "success");
      } else if (intent === "voice_design") {
        const dRes = await apiJson("/api/profiles/design", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: box.querySelector(".cc-d-name").value.trim() || "Новый голос",
            prompt: box.querySelector(".cc-d-prompt").value.trim(),
            gender: box.querySelector(".cc-d-gender").value,
            pitch_semitones: Number(fd.pitch_semitones || 0),
            warmth: Number(fd.warmth ?? 0.15),
            speed: Number(fd.speed || 1.0),
            preview_only: false,
          }),
        });
        audioUrl = dRes.profile.audio_url;
        await Promise.all([loadProfiles(), refreshStatus()]);
        toast(`Профиль «${dRes.profile.name}» создан`, "success");
      } else if (intent === "voice_clone") {
        const audioId = fd.audio_id || state.chatAttachment?.file_id;
        if (!audioId) throw new Error("Сначала прикрепите аудиофайл");
        const cRes = await apiJson("/api/profiles/clone", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            audio_id: audioId,
            name: box.querySelector(".cc-c-name").value.trim() || "Мой голос",
            description: fd.description || "",
            engine: box.querySelector(".cc-c-engine").value,
            preview_only: false,
          }),
        });
        audioUrl = cRes.profile.audio_url;
        await Promise.all([loadProfiles(), refreshStatus()]);
        toast(`Профиль «${cRes.profile.name}» сохранён`, "success");
      } else if (intent === "voice_change") {
        const srcId = fd.source_audio_id || state.chatAttachment?.file_id;
        if (!srcId) throw new Error("Сначала прикрепите аудиофайл для переозвучки");
        const vcRes = await apiJson("/api/voice-change", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            source_audio_id: srcId,
            profile_id: box.querySelector(".cc-vc-profile").value,
            engine: box.querySelector(".cc-vc-engine").value,
            mode: box.querySelector(".cc-vc-mode").value,
            speed: Number(fd.speed || 1.0),
            language: "ru",
          }),
        });
        audioUrl = vcRes.item.audio_url;
        mData = vcRes.metrics;
        dlName = "revoiced_chat.wav";
        await Promise.all([loadHistory(), refreshStatus()]);
      }

      resultSlot.innerHTML = `
        <div class="custom-player-slot" style="flex:1;min-width:200px;"></div>
        ${mData ? `<span class="metric-pill">${formatMetrics(mData)}</span>` : ""}
        ${audioUrl ? `<a class="btn-ghost btn-sm" href="${audioUrl}" download="${dlName}">Скачать</a>` : ""}
      `;
      resultSlot.classList.remove("hidden");
      if (audioUrl) {
        mountCustomPlayer(resultSlot.querySelector(".custom-player-slot"), audioUrl, true);
      }
      confirmBtn.textContent = "Сгенерировать ещё раз";
    } catch (err) {
      toast(err.message, "error");
      confirmBtn.textContent =
    intent === "design_and_tts"
      ? "Подтвердить и выполнить (2 шага)"
      : "Подтвердить и сгенерировать";
    } finally {
      confirmBtn.disabled = false;
    }
  };

  msg.appendChild(box);
}

function resizeChatInput(el) {
  const box = document.getElementById("chatDropZone");
  el.style.height = "36px";
  const needed = el.scrollHeight;
  if (needed > 40 || el.value.includes("\n")) {
    box.classList.add("expanded");
    el.style.height = `${Math.min(150, needed)}px`;
  } else {
    box.classList.remove("expanded");
    el.style.height = "36px";
  }
}

async function sendChatPrompt(customText = null) {
  const input = document.getElementById("chatPromptInput");
  const text = (customText ?? input.value).trim();
  if (!text) return;

  appendChatMessage(
    "user",
    text + (state.chatAttachment ? ` [${state.chatAttachment.filename}]` : "")
  );
  if (customText == null) {
    input.value = "";
    resizeChatInput(input);
  }

  const btn = document.getElementById("chatSendBtn");
  btn.disabled = true;
  try {
    const res = await apiJson("/api/assistant", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: text,
        attached_audio_id: state.chatAttachment?.file_id || null,
        attached_audio_name: state.chatAttachment?.filename || null,
      }),
    });
    const targetView = applyFormDataFromAssistant(res.intent, res.form_data);
    appendChatActionCard(res, targetView);
  } catch (err) {
    toast(err.message, "error");
  } finally {
    btn.disabled = false;
  }
}

const ENGINE_LABELS = {
  heavy: "Spectral-VC HD",
  xtts_v2: "Coqui XTTS-v2",
  f5_tts: "F5-TTS Flow (RU)",
  light: "Fast Local DSP",
};

function selectTtsEngine(engineId) {
  state.selectedEngine = ENGINE_LABELS[engineId] ? engineId : "heavy";
  document.querySelectorAll("#ttsEngineCards .engine-card").forEach((c) => {
    c.classList.toggle("active", c.dataset.engine === state.selectedEngine);
  });
  document.getElementById("ttsEngineBadge").textContent = ENGINE_LABELS[state.selectedEngine];
  updateAllEtas();
}

function setChatAttachment(up) {
  state.chatAttachment = up;
  document.getElementById("chatAttachedName").textContent = `${up.filename} (${up.duration_sec}с)`;
  document.getElementById("chatAttachedChip").classList.remove("hidden");
}

function setCloneUploadedFile(up) {
  state.cloneUpload = up;
  document.getElementById("cloneFileName").textContent = `${up.filename} (${up.duration_sec}с)`;
  document.getElementById("cloneFileStatus").classList.remove("hidden");
  mountCustomPlayer("cloneSourcePlayerSlot", up.url);
}

function setVcUploadedFile(up) {
  state.vcUpload = up;
  document.getElementById("vcSourceName").textContent = `${up.filename} (${up.duration_sec}с)`;
  document.getElementById("vcSourceStatus").classList.remove("hidden");
  mountCustomPlayer("vcSourcePlayerSlot", up.url);
}

// ---------- Live Progress Bar Helper ----------
function genTaskId() {
  return "t_" + Math.random().toString(16).slice(2) + Date.now().toString(16);
}

async function runWithProgress(slotId, fn) {
  const slot = document.getElementById(slotId);
  const taskId = genTaskId();
  const startedAt = performance.now();
  let timer = null;
  let stopped = false;

  const render = (pct, stage) => {
    if (!slot) return;
    const elapsed = ((performance.now() - startedAt) / 1000).toFixed(1);
    const fill = slot.querySelector(".vox-progress-fill");
    const stageEl = slot.querySelector(".vox-progress-stage");
    const statsEl = slot.querySelector(".vox-progress-stats");
    if (fill) fill.style.width = `${Math.max(4, Math.min(100, pct))}%`;
    if (stageEl) stageEl.textContent = stage;
    if (statsEl) statsEl.textContent = `${Math.round(pct)}% • ${elapsed}с`;
  };

  if (slot) {
    slot.innerHTML = `
      <div class="vox-progress-head">
        <span class="vox-progress-stage">Подготовка...</span>
        <span class="vox-progress-stats">0% • 0.0с</span>
      </div>
      <div class="vox-progress-track"><div class="vox-progress-fill"></div></div>
    `;
    slot.classList.remove("hidden");
  }

  let currentPct = 5;
  let currentStage = "Подготовка...";
  const poll = async () => {
    if (stopped) return;
    try {
      const p = await fetch(`/api/progress/${taskId}`).then((r) => (r.ok ? r.json() : null));
      if (p && typeof p.percent === "number") {
        currentPct = Math.max(currentPct, p.percent);
        if (p.stage) currentStage = p.stage;
      }
    } catch {}
    if (!stopped) render(currentPct, currentStage);
  };
  timer = setInterval(poll, 250);
  render(currentPct, currentStage);

  try {
    const res = await fn(taskId);
    stopped = true;
    clearInterval(timer);
    render(100, "Готово");
    setTimeout(() => {
      if (slot) slot.classList.add("hidden");
    }, 650);
    return res;
  } catch (err) {
    stopped = true;
    clearInterval(timer);
    if (slot) slot.classList.add("hidden");
    throw err;
  }
}

// ---------- Init & Event Bindings ----------
function bindEvents() {
  document.querySelectorAll(".nav-item[data-view]").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });
  document.getElementById("goCreateVoiceBtn").onclick = () => switchView("creation");
  document.getElementById("recheckModelsBtn").onclick = () => refreshStatus();
  const modelsTrigger = document.getElementById("modelsPopoverTrigger");
  const modelsPopover = document.getElementById("modelsPopover");
  modelsTrigger.onclick = (e) => {
    e.stopPropagation();
    modelsPopover.classList.toggle("hidden");
  };
  document.addEventListener("click", (e) => {
    if (!modelsPopover.classList.contains("hidden") && !modelsPopover.contains(e.target) && e.target !== modelsTrigger) {
      modelsPopover.classList.add("hidden");
    }
  });

  // Voice Picker Overlay
  document.getElementById("ttsProfileTrigger").onclick = () => openVoicePicker("tts");
  document.getElementById("vcProfileTrigger").onclick = () => openVoicePicker("changer");
  document.getElementById("voicePickerClose").onclick = closeVoicePicker;
  document.getElementById("voicePickerOverlay").onclick = (e) => {
    if (e.target.id === "voicePickerOverlay") closeVoicePicker();
  };
  document.getElementById("voicePickerSearch").oninput = (e) =>
    renderVoicePickerGrid(e.target.value);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeVoicePicker();
      modelsPopover.classList.add("hidden");
    }
  });

  // Home input: single-row by default, expands when multiline
  const chatInput = document.getElementById("chatPromptInput");
  chatInput.addEventListener("input", () => resizeChatInput(chatInput));

  document.getElementById("chatAttachBtn").onclick = () =>
    document.getElementById("chatFileInput").click();

  const handleChatFile = async (file) => {
    try {
      const up = await uploadAudioFile(file, file.name);
      setChatAttachment(up);
    } catch (err) {
      toast(err.message, "error");
    }
  };
  document.getElementById("chatFileInput").onchange = (e) => {
    if (e.target.files?.[0]) handleChatFile(e.target.files[0]);
  };
  setupDropZone(document.getElementById("chatDropZone"), handleChatFile);

  document.getElementById("chatDetachBtn").onclick = () => {
    state.chatAttachment = null;
    document.getElementById("chatAttachedChip").classList.add("hidden");
  };

  createMicRecorder(document.getElementById("chatMicBtn"), setChatAttachment);

  document.getElementById("chatSendBtn").onclick = () => sendChatPrompt();
  chatInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendChatPrompt();
    }
  });

  document.querySelectorAll(".tile-btn").forEach((t) => {
    t.onclick = () => {
      if (t.dataset.nav) switchView(t.dataset.nav);
    };
  });

  // TTS view bindings
  document.getElementById("ttsText").oninput = (e) => {
    document.getElementById("ttsCharCount").textContent = `${e.target.value.length} символов`;
    updateAllEtas();
  };
  document.getElementById("cloneEngineSelect").onchange = updateAllEtas;
  document.getElementById("designEngineSelect").onchange = updateAllEtas;
  document.getElementById("vcEngineSelect").onchange = updateAllEtas;
  document.querySelectorAll("#ttsEngineCards .engine-card").forEach((c) => {
    c.onclick = () => selectTtsEngine(c.dataset.engine);
  });

  document.querySelectorAll(".tab-btn").forEach((b) => {
    b.onclick = () => {
      document.querySelectorAll(".tab-btn").forEach((x) => x.classList.remove("active"));
      document.querySelectorAll(".tab-pane").forEach((p) => p.classList.remove("active"));
      b.classList.add("active");
      document.getElementById(`tab-${b.dataset.tab}`).classList.add("active");
    };
  });

  const bindSlider = (id, labelId, suffix = "", digits = 2) => {
    document.getElementById(id).oninput = (e) => {
      document.getElementById(labelId).textContent = `${Number(e.target.value).toFixed(digits)}${suffix}`;
    };
  };
  bindSlider("ttsStability", "ttsStabilityVal");
  bindSlider("ttsSimilarity", "ttsSimilarityVal");
  bindSlider("ttsSpeed", "ttsSpeedVal", "x");
  bindSlider("designPitch", "designPitchVal", " st", 1);
  bindSlider("designWarmth", "designWarmthVal");
  bindSlider("designSpeed", "designSpeedVal", "x");
  bindSlider("vcSpeed", "vcSpeedVal", "x");

  // TTS Generate
  document.getElementById("ttsGenerateBtn").onclick = async () => {
    const profile_id = state.ttsProfileId;
    const text = document.getElementById("ttsText").value.trim();
    if (!profile_id) return toast("Выберите профиль голоса", "error");
    if (!text) return toast("Введите текст", "error");

    const btn = document.getElementById("ttsGenerateBtn");
    btn.disabled = true;
    btn.textContent = "Синтез...";
    try {
      const data = await runWithProgress("ttsProgress", (task_id) =>
        apiJson("/api/tts", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            profile_id,
            text,
            engine: state.selectedEngine,
            stability: Number(document.getElementById("ttsStability").value),
            similarity: Number(document.getElementById("ttsSimilarity").value),
            speed: Number(document.getElementById("ttsSpeed").value),
            language: document.getElementById("ttsLanguage").value,
            task_id,
          }),
        })
      );
      const item = data.item;
      document.getElementById("ttsResultTitle").textContent = item.profile_name;
      document.getElementById("ttsResultDuration").textContent = `${item.duration_sec} сек`;
      document.getElementById("ttsResultMetrics").textContent = formatMetrics(data.metrics);
      document.getElementById("ttsDownloadLink").href = item.audio_url;
      document.getElementById("ttsResultCard").classList.remove("hidden");
      mountCustomPlayer("ttsPlayerSlot", item.audio_url, true);
      await Promise.all([loadHistory(), refreshStatus()]);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "Синтезировать";
    }
  };

  // Voice Creation: Clone
  document.getElementById("cloneUploadBtn").onclick = () =>
    document.getElementById("cloneFileInput").click();

  const handleCloneFile = async (f) => {
    try {
      const up = await uploadAudioFile(f, f.name);
      setCloneUploadedFile(up);
    } catch (err) {
      toast(err.message, "error");
    }
  };
  document.getElementById("cloneFileInput").onchange = (e) => {
    if (e.target.files?.[0]) handleCloneFile(e.target.files[0]);
  };
  setupDropZone(document.getElementById("cloneDropZone"), handleCloneFile);
  createMicRecorder(document.getElementById("cloneMicBtn"), setCloneUploadedFile);

  document.getElementById("cloneTranscribeBtn").onclick = async () => {
    if (!state.cloneUpload) return toast("Сначала загрузите аудио", "error");
    try {
      const res = await apiJson("/api/transcribe", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ audio_id: state.cloneUpload.file_id, language: "ru" }),
      });
      document.getElementById("cloneRefText").value = res.text;
      const m = formatMetrics(res.metrics);
      if (m) toast(`Распознано (${m})`, "success");
    } catch (err) {
      toast(err.message, "error");
    }
  };

  const discardDraftUrl = async (url) => {
    if (!url) return;
    await apiJson("/api/profiles/discard-draft", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ draft_url: url }),
    }).catch(() => {});
  };

  document.getElementById("cloneGenerateBtn").onclick = async () => {
    if (!state.cloneUpload) return toast("Загрузите аудио-пример", "error");
    const genBtn = document.getElementById("cloneGenerateBtn");
    genBtn.disabled = true;
    genBtn.textContent = "Генерация профиля...";
    try {
      await discardDraftUrl(state.cloneDraftUrl);
      state.cloneDraftUrl = null;
      const res = await runWithProgress("cloneProgress", (task_id) =>
        apiJson("/api/profiles/clone", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            audio_id: state.cloneUpload.file_id,
            name: document.getElementById("cloneName").value.trim() || "Предпрослушивание",
            description: document.getElementById("cloneDesc").value.trim(),
            ref_text: document.getElementById("cloneRefText").value.trim(),
            engine: document.getElementById("cloneEngineSelect").value,
            preview_only: true,
            task_id,
          }),
        })
      );
      if (res.ref_text && !document.getElementById("cloneRefText").value.trim()) {
        document.getElementById("cloneRefText").value = res.ref_text;
      }
      state.cloneDraftUrl = res.preview_url;
      document.getElementById("clonePreviewMetrics").textContent = formatMetrics(res.metrics);
      genBtn.classList.add("hidden");
      document.getElementById("cloneReviewBox").classList.remove("hidden");
      mountCustomPlayer("cloneSynthPlayerSlot", res.preview_url, true);
      refreshStatus();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      genBtn.disabled = false;
      genBtn.textContent = "Сгенерировать профиль";
    }
  };

  document.getElementById("cloneCancelBtn").onclick = async () => {
    await discardDraftUrl(state.cloneDraftUrl);
    state.cloneDraftUrl = null;
    destroyCustomPlayer(document.getElementById("cloneSynthPlayerSlot"));
    document.getElementById("cloneSynthPlayerSlot").innerHTML = "";
    document.getElementById("cloneReviewBox").classList.add("hidden");
    document.getElementById("cloneGenerateBtn").classList.remove("hidden");
  };

  document.getElementById("cloneSaveBtn").onclick = async () => {
    if (!state.cloneUpload) return toast("Загрузите аудио-пример", "error");
    const name = document.getElementById("cloneName").value.trim() || "Клонированный голос";
    const btn = document.getElementById("cloneSaveBtn");
    btn.disabled = true;
    try {
      await apiJson("/api/profiles/clone", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          audio_id: state.cloneUpload.file_id,
          name,
          description: document.getElementById("cloneDesc").value.trim(),
          ref_text: document.getElementById("cloneRefText").value.trim(),
          engine: document.getElementById("cloneEngineSelect").value,
          preview_only: false,
        }),
      });
      await discardDraftUrl(state.cloneDraftUrl);
      state.cloneDraftUrl = null;
      destroyCustomPlayer(document.getElementById("cloneSynthPlayerSlot"));
      document.getElementById("cloneReviewBox").classList.add("hidden");
      document.getElementById("cloneGenerateBtn").classList.remove("hidden");
      toast(`Профиль «${name}» сохранён`, "success");
      await loadProfiles();
      switchView("voices");
    } catch (err) {
      toast(err.message, "error");
    } finally {
      btn.disabled = false;
    }
  };

  // Voice Creation: Design (2-step Generate -> Review / Save / Cancel)
  const designPayload = (previewOnly) => ({
    name: document.getElementById("designName").value.trim() || "Дизайнерский голос",
    prompt: document.getElementById("designPrompt").value.trim() || "Естественный голос",
    gender: document.getElementById("designGender").value,
    pitch_semitones: Number(document.getElementById("designPitch").value),
    warmth: Number(document.getElementById("designWarmth").value),
    speed: Number(document.getElementById("designSpeed").value),
    engine: document.getElementById("designEngineSelect").value,
    preview_only: previewOnly,
  });

  document.getElementById("designGenerateBtn").onclick = async () => {
    const genBtn = document.getElementById("designGenerateBtn");
    genBtn.disabled = true;
    genBtn.textContent = "Генерация профиля...";
    try {
      await discardDraftUrl(state.designDraftUrl);
      state.designDraftUrl = null;
      const res = await runWithProgress("designProgress", (task_id) =>
        apiJson("/api/profiles/design", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ...designPayload(true), task_id }),
        })
      );
      state.designDraftUrl = res.preview_url;
      document.getElementById("designPreviewMetrics").textContent = formatMetrics(res.metrics);
      genBtn.classList.add("hidden");
      document.getElementById("designReviewBox").classList.remove("hidden");
      mountCustomPlayer("designPlayerSlot", res.preview_url, true);
      refreshStatus();
    } catch (err) {
      toast(err.message, "error");
    } finally {
      genBtn.disabled = false;
      genBtn.textContent = "Сгенерировать профиль";
    }
  };

  document.getElementById("designCancelBtn").onclick = async () => {
    await discardDraftUrl(state.designDraftUrl);
    state.designDraftUrl = null;
    destroyCustomPlayer(document.getElementById("designPlayerSlot"));
    document.getElementById("designPlayerSlot").innerHTML = "";
    document.getElementById("designReviewBox").classList.add("hidden");
    document.getElementById("designGenerateBtn").classList.remove("hidden");
  };

  document.getElementById("designSaveBtn").onclick = async () => {
    const btn = document.getElementById("designSaveBtn");
    btn.disabled = true;
    try {
      const res = await apiJson("/api/profiles/design", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(designPayload(false)),
      });
      await discardDraftUrl(state.designDraftUrl);
      state.designDraftUrl = null;
      destroyCustomPlayer(document.getElementById("designPlayerSlot"));
      document.getElementById("designReviewBox").classList.add("hidden");
      document.getElementById("designGenerateBtn").classList.remove("hidden");
      toast(`Профиль «${res.profile.name}» создан`, "success");
      await loadProfiles();
      switchView("voices");
    } catch (err) {
      toast(err.message, "error");
    } finally {
      btn.disabled = false;
    }
  };

  // Voice Changer
  document.getElementById("vcUploadBtn").onclick = () =>
    document.getElementById("vcFileInput").click();

  const handleVcFile = async (f) => {
    try {
      const up = await uploadAudioFile(f, f.name);
      setVcUploadedFile(up);
    } catch (err) {
      toast(err.message, "error");
    }
  };
  document.getElementById("vcFileInput").onchange = (e) => {
    if (e.target.files?.[0]) handleVcFile(e.target.files[0]);
  };
  setupDropZone(document.getElementById("vcDropZone"), handleVcFile);
  createMicRecorder(document.getElementById("vcMicBtn"), setVcUploadedFile);

  document.getElementById("vcRunBtn").onclick = async () => {
    if (!state.vcUpload) return toast("Загрузите исходное аудио", "error");
    const profile_id = state.vcProfileId;
    if (!profile_id) return toast("Выберите профиль голоса", "error");

    const btn = document.getElementById("vcRunBtn");
    btn.disabled = true;
    btn.textContent = "Обработка...";
    try {
      const res = await runWithProgress("vcProgress", (task_id) =>
        apiJson("/api/voice-change", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            source_audio_id: state.vcUpload.file_id,
            profile_id,
            engine: document.getElementById("vcEngineSelect").value,
            mode: document.getElementById("vcModeSelect").value,
            speed: Number(document.getElementById("vcSpeed").value),
            language: "ru",
            task_id,
          }),
        })
      );
      document.getElementById("vcEmptyState").classList.add("hidden");
      document.getElementById("vcResultBox").classList.remove("hidden");
      mountCustomPlayer("vcCompareOrigSlot", res.original_url);
      mountCustomPlayer("vcResultPlayerSlot", res.item.audio_url, true);
      document.getElementById("vcResultProfileName").textContent = res.item.profile_name;
      document.getElementById("vcResultMetrics").textContent = formatMetrics(res.metrics);
      document.getElementById("vcDownloadLink").href = res.item.audio_url;
      document.getElementById("vcTranscriptText").textContent = res.transcript;
      await Promise.all([loadHistory(), refreshStatus()]);
    } catch (err) {
      toast(err.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "Переозвучить";
    }
  };
}

document.addEventListener("DOMContentLoaded", async () => {
  bindEvents();
  startMeshOrbEngine();
  await Promise.all([refreshStatus(), loadProfiles(), loadHistory()]);
});
