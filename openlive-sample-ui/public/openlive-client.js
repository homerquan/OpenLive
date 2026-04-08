class OpenLiveClient {
  constructor(config = {}) {
    this.websocket = null;
    this.wsBase = config.wsBase;
    this.onOpen = config.onOpen || null;
    this.onClose = config.onClose || null;
    this.onError = config.onError || null;
    this.onEvent = config.onEvent || null;
  }

  connect() {
    const model = encodeURIComponent("qwen2.5-omni");
    this.websocket = new WebSocket(`${this.wsBase}/v1beta/live?model=${model}`);

    this.websocket.onopen = () => {
      if (this.onOpen) {
        this.onOpen();
      }
    };

    this.websocket.onmessage = (event) => {
      const parsed = JSON.parse(event.data);
      if (this.onEvent) {
        this.onEvent(parsed);
      }
    };

    this.websocket.onclose = (event) => {
      if (this.onClose) {
        this.onClose(event);
      }
    };

    this.websocket.onerror = (event) => {
      if (this.onError) {
        this.onError(event);
      }
    };
  }

  isConnected() {
    return this.websocket && this.websocket.readyState === WebSocket.OPEN;
  }

  sendEnvelope(payload) {
    if (!this.isConnected()) {
      return;
    }
    this.websocket.send(JSON.stringify(payload));
  }

  setupSession() {
    this.sendEnvelope({
      type: "session.setup",
      data: {
        session: {
          instructions:
            "You are a live visual demo assistant. Answer customer questions about what you can see in the incoming camera feed and recent context. Be concise, practical, and grounded in visible details.",
          generation: {
            modalities: ["text"],
            temperature: 0.4,
            max_output_tokens: 256,
          },
          transcription: {
            input_audio: true,
            output_audio: false,
          },
          turn_detection: {
            mode: "manual",
            silence_duration_ms: 700,
            prefix_padding_ms: 300,
          },
          audio: {
            input: {
              encoding: "pcm_s16le",
              sample_rate_hz: 16000,
              channels: 1,
            },
            output: {
              encoding: "pcm_s16le",
              sample_rate_hz: 24000,
              channels: 1,
            },
          },
        },
      },
    });
  }

  sendImage(base64Data) {
    this.sendEnvelope({
      type: "input_image.append",
      data: {
        image: {
          mime_type: "image/jpeg",
          data: base64Data,
        },
        timestamp_ms: Date.now(),
      },
    });
  }

  sendAudio(arrayBuffer) {
    const bytes = new Uint8Array(arrayBuffer);
    let binary = "";
    const chunkSize = 0x8000;
    for (let i = 0; i < bytes.length; i += chunkSize) {
      binary += String.fromCharCode(...bytes.subarray(i, i + chunkSize));
    }
    this.sendEnvelope({
      type: "input_audio_buffer.append",
      data: {
        audio: btoa(binary),
      },
    });
  }

  commitAudioTurn() {
    this.sendEnvelope({
      type: "input_audio_buffer.commit",
      data: {},
    });
  }

  clearAudioBuffer() {
    this.sendEnvelope({
      type: "input_audio_buffer.clear",
      data: {},
    });
  }

  requestResponse() {
    this.sendEnvelope({
      type: "response.create",
      data: {
        response: {
          modalities: ["text"],
          instructions:
            "Answer the customer's question using what you can see in the recent camera frames and audio context. Keep it short, direct, and visual.",
          conversation: "default",
        },
      },
    });
  }

  sendText(text) {
    this.sendEnvelope({
      type: "conversation.item.create",
      data: {
        item: {
          role: "user",
          content: [
            {
              type: "input_text",
              text,
            },
          ],
        },
      },
    });
    this.sendEnvelope({
      type: "response.create",
      data: {
        response: {
          modalities: ["text"],
          instructions:
            "Answer the customer's question using what you can see in the recent camera frames and audio context. Keep it short, direct, and visual.",
          conversation: "default",
        },
      },
    });
  }

  cancelResponse() {
    this.sendEnvelope({
      type: "response.cancel",
      data: {},
    });
  }

  disconnect() {
    if (this.websocket) {
      this.websocket.close();
      this.websocket = null;
    }
  }
}
