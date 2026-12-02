"use strict";

const statusElement = document.getElementById("status");
const errorElement = document.getElementById("error");
const languageElement = document.getElementById("language");
const pttButton = document.getElementById("ptt");
const petElement = document.getElementById("pet");

const OUTPUT_SAMPLE_RATE = 24000;
const MAX_RECONNECT_DELAY_MS = 5000;

const petStore = new window.GhostPet.PetStore();
window.ghostPet = petStore;

let socket = null;
let socketReady = false;
let reconnectTimer = null;
let reconnectDelay = 500;

let audioContext = null;
let mediaStream = null;
let workletNode = null;
let silentGain = null;

let pointerHeld = false;
let spaceHeld = false;
let starting = false;
let pttStreaming = false;

let playbackTime = 0;
let playbackGeneration = 0;
const activeSources = new Set();

function setStatus(text) {
  statusElement.textContent = text;
}

function showError(text) {
  errorElement.textContent = text;
  errorElement.hidden = false;
}

function clearError() {
  errorElement.hidden = true;
  errorElement.textContent = "";
}

function renderPet() {
  if (!petElement) {
    return;
  }
  petElement.textContent = `Longing ${Math.round(petStore.longing())} · ${petStore.mood()}`;
}

async function loadPet() {
  await petStore.load();
  renderPet();
}

function notePetActivity() {
  // Never let a late audio/turn_complete frame start a new conversation.
  if (petStore.inConversation()) {
    petStore.conversationActivity();
  }
}

function finishConversation() {
  void petStore.endConversation().then((counted) => {
    if (counted) {
      renderPet();
    }
  });
}

function wantsToTalk() {
  return pointerHeld || spaceHeld;
}

function setPttUi(active) {
  pttButton.setAttribute("aria-pressed", active ? "true" : "false");
  pttButton.textContent = active ? "Listening…" : "Hold to talk";
}

function resetPtt() {
  pttStreaming = false;
  setPttUi(false);
}

function websocketUrl() {
  const scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${scheme}//${window.location.host}/web/ws`;
}

function scheduleReconnect() {
  if (reconnectTimer !== null) {
    return;
  }
  reconnectTimer = window.setTimeout(() => {
    reconnectTimer = null;
    connect();
  }, reconnectDelay);
  reconnectDelay = Math.min(reconnectDelay * 2, MAX_RECONNECT_DELAY_MS);
}

function connect() {
  if (socket && (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)) {
    return;
  }

  socketReady = false;
  const ws = new WebSocket(websocketUrl());
  ws.binaryType = "arraybuffer";
  socket = ws;

  ws.addEventListener("message", (event) => {
    void handleSocketMessage(event.data);
  });

  ws.addEventListener("close", () => {
    if (socket === ws) {
      socket = null;
      socketReady = false;
    }
    resetPtt();
    stopPlayback();
    setStatus("ghost is asleep");
    showError("ghost is asleep");
    scheduleReconnect();
  });

  ws.addEventListener("error", () => {
    // The close event follows and owns the visible error/reconnect state.
  });
}

async function handleSocketMessage(data) {
  if (typeof data === "string") {
    let message;
    try {
      message = JSON.parse(data);
    } catch {
      return;
    }
    handleControl(message);
    return;
  }

  if (data instanceof Blob) {
    notePetActivity();
    playPcm24k(await data.arrayBuffer());
  } else {
    notePetActivity();
    playPcm24k(data);
  }
}

function handleControl(message) {
  if (!message || typeof message !== "object") {
    return;
  }

  if (message.type === "ready") {
    socketReady = true;
    reconnectDelay = 500;
    clearError();
    setStatus("idle");
    // Reconcile to the relay copy after every (re)connect.
    void loadPet();
    return;
  }

  if (message.type === "turn_complete") {
    notePetActivity();
    resetPtt();
    setStatus("idle");
    if (activeSources.size === 0) {
      finishConversation();
    }
    return;
  }

  if (message.type !== "state") {
    return;
  }

  if (message.state === "error") {
    resetPtt();
    stopPlayback();
    setStatus("ghost is asleep");
    showError("ghost is asleep");
    // Drop any half-open provider state; the next connection starts clean.
    if (socket && socket.readyState === WebSocket.OPEN) {
      socket.close();
    }
  } else if (message.state === "timeout") {
    resetPtt();
    stopPlayback();
    setStatus("ghost is asleep");
    showError("ghost is asleep");
  } else if (message.state === "busy") {
    resetPtt();
    setStatus("ghost is busy");
    showError(message.message || "ghost is busy, try again later");
  }
}

function sendJson(payload) {
  if (!socket || socket.readyState !== WebSocket.OPEN) {
    return false;
  }
  socket.send(JSON.stringify(payload));
  return true;
}

async function ensureAudio() {
  const AudioContextClass = window.AudioContext || window.webkitAudioContext;
  if (!AudioContextClass || !navigator.mediaDevices?.getUserMedia) {
    throw new Error("audio input is not supported");
  }

  if (!audioContext) {
    audioContext = new AudioContextClass();
  }
  // resume() must be reached from the pointer/keyboard user gesture.
  if (audioContext.state === "suspended") {
    await audioContext.resume();
  }

  if (!mediaStream) {
    mediaStream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1 },
    });
  }

  if (!workletNode) {
    if (!audioContext.audioWorklet) {
      throw new Error("AudioWorklet is not supported");
    }
    await audioContext.audioWorklet.addModule("/worklet.js");
    const source = audioContext.createMediaStreamSource(mediaStream);
    workletNode = new AudioWorkletNode(audioContext, "ghostgotchi-mic", {
      numberOfInputs: 1,
      numberOfOutputs: 1,
      channelCount: 1,
    });
    workletNode.port.onmessage = (event) => {
      if (!pttStreaming || !wantsToTalk()) {
        return;
      }
      const pcm = event.data;
      if (!(pcm instanceof Int16Array) || pcm.length === 0) {
        return;
      }
      if (socket && socket.readyState === WebSocket.OPEN) {
        socket.send(pcm.buffer);
      }
    };

    // A zero-gain output keeps the worklet in the active audio graph without
    // playing the microphone back to the user.
    silentGain = audioContext.createGain();
    silentGain.gain.value = 0;
    source.connect(workletNode);
    workletNode.connect(silentGain);
    silentGain.connect(audioContext.destination);
  }

  if (audioContext.state === "suspended") {
    await audioContext.resume();
  }
}

function waitForReady(timeoutMs = 6000) {
  if (socket && socket.readyState === WebSocket.OPEN && socketReady) {
    return Promise.resolve();
  }

  connect();
  return new Promise((resolve, reject) => {
    const startedAt = Date.now();
    const check = () => {
      if (socket && socket.readyState === WebSocket.OPEN && socketReady) {
        resolve();
      } else if (Date.now() - startedAt >= timeoutMs) {
        reject(new Error("relay connection timeout"));
      } else {
        window.setTimeout(check, 50);
      }
    };
    check();
  });
}

function stopPlayback() {
  // Invalidate pending source "ended" callbacks before clearing the set.
  playbackGeneration += 1;
  for (const source of activeSources) {
    try {
      source.stop();
    } catch {
      // Already stopped.
    }
  }
  activeSources.clear();
  playbackTime = 0;
  finishConversation();
}

function playPcm24k(arrayBuffer) {
  if (!audioContext || !(arrayBuffer instanceof ArrayBuffer)) {
    return;
  }
  const evenLength = arrayBuffer.byteLength - (arrayBuffer.byteLength % 2);
  if (evenLength < 2) {
    return;
  }

  const view = new DataView(arrayBuffer, 0, evenLength);
  const sampleCount = evenLength / 2;
  const audioBuffer = audioContext.createBuffer(1, sampleCount, OUTPUT_SAMPLE_RATE);
  const channel = audioBuffer.getChannelData(0);
  for (let i = 0; i < sampleCount; i += 1) {
    const sample = view.getInt16(i * 2, true);
    channel[i] = sample < 0 ? sample / 0x8000 : sample / 0x7fff;
  }

  if (audioContext.state === "suspended") {
    void audioContext.resume();
  }

  const startAt = Math.max(audioContext.currentTime, playbackTime);
  const generation = playbackGeneration;
  const source = audioContext.createBufferSource();
  source.buffer = audioBuffer;
  source.connect(audioContext.destination);
  source.addEventListener("ended", () => {
    activeSources.delete(source);
    if (generation === playbackGeneration && activeSources.size === 0) {
      finishConversation();
    }
  });
  activeSources.add(source);
  source.start(startAt);
  playbackTime = startAt + audioBuffer.duration;
}

async function beginTalk() {
  if (starting || pttStreaming || !wantsToTalk()) {
    return;
  }
  starting = true;
  try {
    await ensureAudio();
    if (!wantsToTalk()) {
      return;
    }
    await waitForReady();
    if (!wantsToTalk()) {
      return;
    }

    stopPlayback();
    clearError();
    sendJson({ type: "hello", lang: languageElement.value });
    if (!sendJson({ type: "ptt_start" })) {
      throw new Error("relay is not connected");
    }
    pttStreaming = true;
    petStore.startConversation();
    setPttUi(true);
    setStatus("listening…");
  } catch {
    resetPtt();
    setStatus("ghost is asleep");
    showError("ghost is asleep");
  } finally {
    starting = false;
  }
}

async function endTalk() {
  if (!pttStreaming) {
    return;
  }
  pttStreaming = false;
  setPttUi(false);
  if (sendJson({ type: "ptt_end" })) {
    setStatus("ghost is thinking…");
  }
}

function releasePointer() {
  if (!pointerHeld) {
    return;
  }
  pointerHeld = false;
  void endTalk();
}

pttButton.addEventListener("pointerdown", (event) => {
  if (event.button !== undefined && event.button !== 0) {
    return;
  }
  event.preventDefault();
  pointerHeld = true;
  try {
    pttButton.setPointerCapture(event.pointerId);
  } catch {
    // Pointer capture is optional; pointerup/pointerleave still end PTT.
  }
  void beginTalk();
});
pttButton.addEventListener("pointerup", releasePointer);
pttButton.addEventListener("pointercancel", releasePointer);
pttButton.addEventListener("pointerleave", releasePointer);
pttButton.addEventListener("contextmenu", (event) => event.preventDefault());
window.addEventListener("pointerup", releasePointer);

function isTextEntry(target) {
  return Boolean(
    target instanceof Element &&
      (target.isContentEditable || target.closest("input, textarea, select, [contenteditable]")),
  );
}

document.addEventListener("keydown", (event) => {
  if (event.code !== "Space" || event.repeat || isTextEntry(event.target)) {
    return;
  }
  event.preventDefault();
  if (!spaceHeld) {
    spaceHeld = true;
    void beginTalk();
  }
});

document.addEventListener("keyup", (event) => {
  if (event.code !== "Space") {
    return;
  }
  if (isTextEntry(event.target) && !spaceHeld) {
    return;
  }
  event.preventDefault();
  spaceHeld = false;
  void endTalk();
});

window.addEventListener("blur", () => {
  pointerHeld = false;
  spaceHeld = false;
  void endTalk();
});

languageElement.addEventListener("change", () => {
  sendJson({ type: "hello", lang: languageElement.value });
});

petStore.onChange(renderPet);
void loadPet();
// Longing rises with wall-clock time; refresh the text every second. The face
// callback (W3) still fires only on a real mood change.
window.setInterval(renderPet, 1000);
window.addEventListener("online", () => {
  void loadPet();
});

connect();
