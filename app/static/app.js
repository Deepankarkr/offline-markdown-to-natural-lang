let selectedFile = null;
let abortController = null;
let audioCtx = null;
let nextStartTime = 0;
let isPausedLocal = false;
let pendingBytes = new Uint8Array(0);
let pendingRemainder = null; // single byte number if chunk ends on odd boundary
let startedScheduling = false;

const fileInput = document.getElementById("fileInput");
const fileName = document.getElementById("fileName");
const playBtn = document.getElementById("playBtn");
const pauseBtn = document.getElementById("pauseBtn");
const stopBtn = document.getElementById("stopBtn");
const openLogsBtn = document.getElementById("openLogsBtn");
const statusText = document.getElementById("statusText");
const progressText = document.getElementById("progressText");

function setStatus(s) {
  statusText.textContent = s;
}

function setProgress(bytes) {
  progressText.textContent = `${bytes.toLocaleString()} bytes`;
}

function resetPlaybackUi() {
  pauseBtn.disabled = true;
  stopBtn.disabled = true;
  isPausedLocal = false;
}

function ensureAudioContext() {
  if (!audioCtx) {
    audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    nextStartTime = audioCtx.currentTime + 0.05;
  }
}

function stopAudioLocal() {
  if (abortController) {
    abortController.abort();
    abortController = null;
  }
  if (audioCtx) {
    audioCtx.close();
    audioCtx = null;
  }
  nextStartTime = 0;
  isPausedLocal = false;
  pendingBytes = new Uint8Array(0);
  pendingRemainder = null;
  startedScheduling = false;
}

function int16ToFloat32(int16) {
  const f32 = new Float32Array(int16.length);
  for (let i = 0; i < int16.length; i++) {
    f32[i] = Math.max(-1, int16[i] / 32768);
  }
  return f32;
}

function schedulePcmChunk(pcmBytes, sampleRate) {
  ensureAudioContext();
  const i16 = new Int16Array(pcmBytes.buffer, pcmBytes.byteOffset, Math.floor(pcmBytes.byteLength / 2));
  const f32 = int16ToFloat32(i16);

  const buffer = audioCtx.createBuffer(1, f32.length, sampleRate);
  buffer.getChannelData(0).set(f32);

  const source = audioCtx.createBufferSource();
  source.buffer = buffer;
  source.connect(audioCtx.destination);

  const startAt = Math.max(nextStartTime, audioCtx.currentTime + 0.02);
  source.start(startAt);
  nextStartTime = startAt + buffer.duration;
}

function concatBytes(a, b) {
  const out = new Uint8Array(a.length + b.length);
  out.set(a, 0);
  out.set(b, a.length);
  return out;
}

function pushIncomingBytes(u8) {
  // Ensure even number of bytes for Int16; keep 1-byte remainder between reads.
  if (pendingRemainder !== null) {
    const fixed = new Uint8Array(u8.length + 1);
    fixed[0] = pendingRemainder;
    fixed.set(u8, 1);
    u8 = fixed;
    pendingRemainder = null;
  }
  if (u8.length % 2 === 1) {
    pendingRemainder = u8[u8.length - 1];
    u8 = u8.subarray(0, u8.length - 1);
  }
  if (u8.length) pendingBytes = concatBytes(pendingBytes, u8);
}

function flushSchedule(sampleRate, { initialBytes = 65536, chunkBytes = 32768 } = {}) {
  // Wait for an initial buffer to reduce stutter, then schedule steady chunks.
  if (!startedScheduling) {
    if (pendingBytes.length < initialBytes) return;
    startedScheduling = true;
  }
  while (pendingBytes.length >= chunkBytes) {
    const chunk = pendingBytes.subarray(0, chunkBytes);
    pendingBytes = pendingBytes.subarray(chunkBytes);
    schedulePcmChunk(chunk, sampleRate);
  }
}

async function pollState() {
  try {
    const r = await fetch("/state", { cache: "no-store" });
    const s = await r.json();
    setProgress(s.bytes_streamed || 0);
    if (s.status) setStatus(s.status);
  } catch {
    // ignore
  }
}

setInterval(pollState, 500);

fileInput.addEventListener("change", () => {
  const f = fileInput.files && fileInput.files[0];
  selectedFile = f || null;
  fileName.textContent = selectedFile ? selectedFile.name : "None";
  playBtn.disabled = !selectedFile;
  setStatus("idle");
  setProgress(0);
});

playBtn.addEventListener("click", async () => {
  if (!selectedFile) return;

  stopAudioLocal();
  setStatus("uploading");
  setProgress(0);

  pauseBtn.disabled = false;
  stopBtn.disabled = false;

  abortController = new AbortController();
  const form = new FormData();
  form.append("file", selectedFile);

  let resp;
  try {
    resp = await fetch("/upload-and-play", {
      method: "POST",
      body: form,
      signal: abortController.signal,
    });
  } catch (e) {
    setStatus("error");
    resetPlaybackUi();
    return;
  }

  if (!resp.ok) {
    const err = await resp.json().catch(() => ({ detail: "Upload failed" }));
    setStatus(`error: ${err.detail || "Upload failed"}`);
    resetPlaybackUi();
    return;
  }

  const sampleRate = parseInt(resp.headers.get("X-Sample-Rate") || "22050", 10);
  setStatus("buffering");

  try {
    const reader = resp.body.getReader();
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      if (value && value.byteLength) {
        pushIncomingBytes(value);
        flushSchedule(sampleRate);
        if (startedScheduling) setStatus(isPausedLocal ? "paused" : "playing");
      }
    }
  } catch (e) {
    if (abortController) {
      // aborted or network issue
    }
  } finally {
    // schedule any remaining audio
    if (pendingBytes.length >= 2) {
      const evenLen = pendingBytes.length - (pendingBytes.length % 2);
      if (evenLen > 0) schedulePcmChunk(pendingBytes.subarray(0, evenLen), sampleRate);
    }
    resetPlaybackUi();
  }
});

pauseBtn.addEventListener("click", async () => {
  if (!audioCtx) return;
  try {
    const r = await fetch("/pause", { method: "POST" });
    const s = await r.json();
    if (s.status === "paused") {
      await audioCtx.suspend();
      isPausedLocal = true;
      setStatus("paused");
    } else if (s.status === "playing") {
      await audioCtx.resume();
      isPausedLocal = false;
      setStatus("playing");
    }
  } catch {
    // ignore
  }
});

stopBtn.addEventListener("click", async () => {
  try {
    await fetch("/stop", { method: "POST" });
  } catch {
    // ignore
  } finally {
    stopAudioLocal();
    resetPlaybackUi();
    setStatus("stopped");
  }
});

openLogsBtn.addEventListener("click", async () => {
  try {
    const r = await fetch("/logs/open");
    if (!r.ok) {
      const err = await r.json().catch(() => ({ detail: "Could not open logs folder" }));
      setStatus(`error: ${err.detail || "Could not open logs folder"}`);
    }
  } catch {
    setStatus("error: could not open logs folder");
  }
});
