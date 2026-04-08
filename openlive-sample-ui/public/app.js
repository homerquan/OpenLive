const statusEl = document.getElementById("status");
const connectBtn = document.getElementById("connectBtn");
const cameraBtn = document.getElementById("cameraBtn");
const micBtn = document.getElementById("micBtn");
const commitBtn = document.getElementById("commitBtn");
const disconnectBtn = document.getElementById("disconnectBtn");
const textInput = document.getElementById("textInput");
const sendBtn = document.getElementById("sendBtn");
const cameraPreview = document.getElementById("cameraPreview");
const cameraPlaceholder = document.getElementById("cameraPlaceholder");
const cameraStateEl = document.getElementById("cameraState");
const micStateEl = document.getElementById("micState");
const apiTargetEl = document.getElementById("apiTarget");
const feedEl = document.getElementById("feed");
const secureContextNoticeEl = document.getElementById("secureContextNotice");

const config = {
  httpBase: window.location.origin,
  wsBase: window.location.origin.replace(/^http/, "ws"),
  ...(window.OPENLIVE_SAMPLE_CONFIG || {}),
};

apiTargetEl.textContent = new URL(config.httpBase).host;

const mediaHandler = new MediaHandler();
let activeAssistantEntry = null;
let micActive = false;
let cameraActive = false;

function stopSpeechPlayback() {
  if ("speechSynthesis" in window) {
    window.speechSynthesis.cancel();
  }
}

function speakAssistantText(text) {
  if (!text || !("speechSynthesis" in window)) {
    return;
  }
  stopSpeechPlayback();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.rate = 1;
  utterance.pitch = 1;
  window.speechSynthesis.speak(utterance);
}

function evaluateSecureContext() {
  if (window.isSecureContext) {
    secureContextNoticeEl.classList.add("hidden");
    secureContextNoticeEl.textContent = "";
    return true;
  }

  secureContextNoticeEl.classList.remove("hidden");
  secureContextNoticeEl.textContent =
    "Camera and microphone need a secure browser context. This LAN URL is HTTP, so Chrome may block permissions without showing a prompt. Use localhost via SSH tunnel or serve the sample UI over HTTPS.";
  return false;
}

function setStatus(text, tone = "disconnected") {
  statusEl.textContent = text;
  statusEl.className = `status ${tone}`;
}

function addEntry(kind, label, text) {
  const entry = document.createElement("article");
  entry.className = `entry ${kind}`;

  const meta = document.createElement("span");
  meta.className = "meta";
  meta.textContent = label;

  const body = document.createElement("div");
  body.textContent = text;

  entry.append(meta, body);
  feedEl.prepend(entry);
  return body;
}

function ensureAssistantEntry() {
  if (!activeAssistantEntry) {
    activeAssistantEntry = addEntry("assistant", "Assistant", "");
  }
  return activeAssistantEntry;
}

function resetAssistantEntry() {
  activeAssistantEntry = null;
}

function updateButtons() {
  const connected = client.isConnected();
  connectBtn.disabled = connected;
  cameraBtn.disabled = !connected;
  micBtn.disabled = !connected;
  commitBtn.disabled = !connected || !micActive;
  disconnectBtn.disabled = !connected;
  sendBtn.disabled = !connected;
  cameraBtn.textContent = cameraActive ? "Stop Camera" : "Start Camera";
  micBtn.textContent = micActive ? "Stop Mic" : "Start Mic";
  cameraStateEl.textContent = cameraActive ? "streaming" : "idle";
  micStateEl.textContent = micActive ? "capturing" : "idle";
}

async function startCamera() {
  if (!evaluateSecureContext()) {
    addEntry("system", "Camera", "Blocked by browser security rules. Use localhost or HTTPS.");
    return;
  }
  await mediaHandler.startVideo(cameraPreview, (base64) => client.sendImage(base64));
  cameraActive = true;
  cameraPlaceholder.classList.add("hidden");
  addEntry("system", "Camera", "Back camera streaming at about 1 FPS.");
  updateButtons();
}

function stopCamera() {
  mediaHandler.stopVideo(cameraPreview);
  cameraActive = false;
  cameraPlaceholder.classList.remove("hidden");
  updateButtons();
}

async function startMic() {
  if (!evaluateSecureContext()) {
    addEntry("system", "Mic", "Blocked by browser security rules. Use localhost or HTTPS.");
    return;
  }
  await mediaHandler.startAudio((chunk) => client.sendAudio(chunk));
  micActive = true;
  addEntry("system", "Mic", "Microphone streaming. Tap “Send Voice Turn” when ready.");
  updateButtons();
}

async function stopMic() {
  await mediaHandler.stopAudio();
  micActive = false;
  updateButtons();
}

const client = new OpenLiveClient({
  wsBase: config.wsBase,
  onOpen: () => {
    setStatus("Connected", "connected");
    client.setupSession();
    addEntry("system", "Session", "WebSocket connected. Waiting for session setup.");
    updateButtons();
  },
  onClose: () => {
    setStatus("Disconnected", "disconnected");
    if (micActive) {
      stopMic();
    }
    stopCamera();
    stopSpeechPlayback();
    resetAssistantEntry();
    updateButtons();
  },
  onError: () => {
    setStatus("Connection Error", "error");
    addEntry("system", "Error", "WebSocket connection failed.");
  },
  onEvent: (event) => {
    switch (event.type) {
      case "session.created":
        addEntry("system", "Session", `Session ready: ${event.session_id}`);
        break;
      case "rate_limits.updated":
        addEntry("system", "Server", "Rate limits received.");
        break;
      case "conversation.item.input_audio_transcription.completed":
        addEntry("user", "You (voice)", event.data.transcript || "");
        break;
      case "response.created":
        resetAssistantEntry();
        ensureAssistantEntry();
        break;
      case "response.output_text.delta":
        ensureAssistantEntry().textContent += event.data.delta || "";
        break;
      case "response.output_text.done":
        ensureAssistantEntry().textContent = event.data.text || "";
        speakAssistantText(event.data.text || "");
        break;
      case "response.canceled":
        stopSpeechPlayback();
        addEntry("system", "Server", `Response canceled: ${event.data.reason}`);
        resetAssistantEntry();
        break;
      case "response.completed":
        resetAssistantEntry();
        break;
      case "error":
        addEntry("system", "Error", `${event.data.code}: ${event.data.message}`);
        if (event.data.fatal) {
          setStatus("Fatal Error", "error");
        }
        break;
      default:
        break;
    }
  },
});

connectBtn.addEventListener("click", async () => {
  try {
    await mediaHandler.initializeAudio();
    client.connect();
    setStatus("Connecting...", "connected");
  } catch (error) {
    console.error(error);
    setStatus("Audio Init Failed", "error");
  }
});

cameraBtn.addEventListener("click", async () => {
  try {
    if (cameraActive) {
      stopCamera();
      return;
    }
    await startCamera();
  } catch (error) {
    console.error(error);
    addEntry("system", "Camera", "Back camera permission or device access failed.");
  }
});

micBtn.addEventListener("click", async () => {
  try {
    if (micActive) {
      await stopMic();
      return;
    }
    await startMic();
  } catch (error) {
    console.error(error);
    addEntry("system", "Mic", "Microphone permission or device access failed.");
  }
});

commitBtn.addEventListener("click", async () => {
  if (micActive) {
    await stopMic();
    addEntry("system", "Mic", "Microphone stopped so the assistant can answer.");
  }
  client.commitAudioTurn();
  client.requestResponse();
  addEntry("system", "Voice", "Committed the current voice turn.");
});

disconnectBtn.addEventListener("click", () => {
  stopSpeechPlayback();
  client.cancelResponse();
  client.disconnect();
});

sendBtn.addEventListener("click", async () => {
  const text = textInput.value.trim();
  if (!text) {
    return;
  }
  if (micActive) {
    await stopMic();
    client.clearAudioBuffer();
    addEntry("system", "Mic", "Microphone stopped before sending text.");
  }
  addEntry("user", "You (text)", text);
  client.sendText(text);
  textInput.value = "";
});

textInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    sendBtn.click();
  }
});

updateButtons();
evaluateSecureContext();
