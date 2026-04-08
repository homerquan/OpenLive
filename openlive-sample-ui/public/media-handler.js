class MediaHandler {
  constructor() {
    this.audioContext = null;
    this.audioStream = null;
    this.audioSourceNode = null;
    this.audioWorkletNode = null;
    this.audioChunkHandler = null;
    this.pendingAudioFlushResolve = null;
    this.isStoppingAudio = false;
    this.videoStream = null;
    this.videoInterval = null;
    this.nextStartTime = 0;
    this.scheduledSources = [];
    this.isRecording = false;
    this.videoCanvas = document.createElement("canvas");
    this.canvasCtx = this.videoCanvas.getContext("2d");
  }

  async initializeAudio() {
    if (!this.audioContext) {
      this.audioContext = new (window.AudioContext || window.webkitAudioContext)();
      const workletUrl = URL.createObjectURL(
        new Blob(
          [
            `class PCMProcessor extends AudioWorkletProcessor {
              constructor() {
                super();
                this.bufferSize = 1024;
                this.buffer = new Float32Array(this.bufferSize);
                this.bufferIndex = 0;
                this.port.onmessage = (event) => {
                  if (event.data && event.data.type === "flush") {
                    if (this.bufferIndex > 0) {
                      this.port.postMessage(this.buffer.slice(0, this.bufferIndex));
                      this.bufferIndex = 0;
                    }
                    this.port.postMessage({ type: "flushed" });
                  }
                };
              }
              process(inputs) {
                const input = inputs[0];
                if (!input || !input.length) return true;
                const channelData = input[0];
                for (let i = 0; i < channelData.length; i += 1) {
                  this.buffer[this.bufferIndex] = channelData[i];
                  this.bufferIndex += 1;
                  if (this.bufferIndex >= this.bufferSize) {
                    this.port.postMessage(this.buffer.slice(0, this.bufferSize));
                    this.buffer = new Float32Array(this.bufferSize);
                    this.bufferIndex = 0;
                  }
                }
                return true;
              }
            }
            registerProcessor("pcm-processor", PCMProcessor);`,
          ],
          { type: "application/javascript" }
        )
      );
      await this.audioContext.audioWorklet.addModule(workletUrl);
      URL.revokeObjectURL(workletUrl);
    }
    if (this.audioContext.state === "suspended") {
      await this.audioContext.resume();
    }
  }

  async startAudio(onAudioData) {
    await this.initializeAudio();

    this.audioStream = await navigator.mediaDevices.getUserMedia({ audio: true });
    this.audioSourceNode = this.audioContext.createMediaStreamSource(this.audioStream);
    this.audioWorkletNode = new AudioWorkletNode(this.audioContext, "pcm-processor");
    this.audioChunkHandler = onAudioData;
    this.isStoppingAudio = false;

    this.audioWorkletNode.port.onmessage = (event) => {
      if (event.data && event.data.type === "flushed") {
        if (this.pendingAudioFlushResolve) {
          this.pendingAudioFlushResolve();
          this.pendingAudioFlushResolve = null;
        }
        return;
      }

      if (!(this.isRecording || this.isStoppingAudio)) {
        return;
      }
      const downsampled = this.downsampleBuffer(
        event.data,
        this.audioContext.sampleRate,
        16000
      );
      const pcm16 = this.convertFloat32ToInt16(downsampled);
      this.audioChunkHandler(pcm16);
    };

    this.audioSourceNode.connect(this.audioWorkletNode);
    const muteGain = this.audioContext.createGain();
    muteGain.gain.value = 0;
    this.audioWorkletNode.connect(muteGain);
    muteGain.connect(this.audioContext.destination);
    this.isRecording = true;
  }

  async stopAudio() {
    if (this.audioStream) {
      this.audioStream.getTracks().forEach((track) => track.stop());
    }
    await this.flushAudio();
    this.isRecording = false;
    this.isStoppingAudio = false;
    if (this.audioStream) {
      this.audioStream = null;
    }
    if (this.audioSourceNode) {
      this.audioSourceNode.disconnect();
      this.audioSourceNode = null;
    }
    if (this.audioWorkletNode) {
      this.audioWorkletNode.disconnect();
      this.audioWorkletNode = null;
    }
    this.audioChunkHandler = null;
  }

  async flushAudio() {
    if (!this.audioWorkletNode) {
      return;
    }

    this.isStoppingAudio = true;
    await new Promise((resolve) => {
      let settled = false;
      const finish = () => {
        if (settled) {
          return;
        }
        settled = true;
        this.pendingAudioFlushResolve = null;
        resolve();
      };

      this.pendingAudioFlushResolve = finish;
      this.audioWorkletNode.port.postMessage({ type: "flush" });
      window.setTimeout(finish, 120);
    });
  }

  async startVideo(videoElement, onFrame) {
    this.stopVideo(videoElement);
    this.videoStream = await navigator.mediaDevices.getUserMedia({
      video: {
        facingMode: { ideal: "environment" },
        width: { ideal: 1280 },
        height: { ideal: 720 },
      },
    });

    videoElement.srcObject = this.videoStream;
    this.videoInterval = window.setInterval(() => {
      this.captureFrame(videoElement, onFrame);
    }, 1000);
  }

  stopVideo(videoElement) {
    if (this.videoStream) {
      this.videoStream.getTracks().forEach((track) => track.stop());
      this.videoStream = null;
    }
    if (this.videoInterval) {
      window.clearInterval(this.videoInterval);
      this.videoInterval = null;
    }
    if (videoElement) {
      videoElement.srcObject = null;
    }
  }

  captureFrame(videoElement, onFrame) {
    if (!this.videoStream || videoElement.readyState < HTMLMediaElement.HAVE_CURRENT_DATA) {
      return;
    }
    this.videoCanvas.width = 640;
    this.videoCanvas.height = 480;
    this.canvasCtx.drawImage(videoElement, 0, 0, 640, 480);
    const base64 = this.videoCanvas.toDataURL("image/jpeg", 0.72).split(",")[1];
    onFrame(base64);
  }

  playAudioFromBase64(base64Pcm) {
    if (!this.audioContext) {
      return;
    }
    if (this.audioContext.state === "suspended") {
      this.audioContext.resume();
    }

    const binary = atob(base64Pcm);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) {
      bytes[i] = binary.charCodeAt(i);
    }

    const pcmData = new Int16Array(bytes.buffer);
    const float32Data = new Float32Array(pcmData.length);
    for (let i = 0; i < pcmData.length; i += 1) {
      float32Data[i] = pcmData[i] / 32768;
    }

    const buffer = this.audioContext.createBuffer(1, float32Data.length, 24000);
    buffer.copyToChannel(float32Data, 0);

    const source = this.audioContext.createBufferSource();
    source.buffer = buffer;
    source.connect(this.audioContext.destination);

    const now = this.audioContext.currentTime;
    this.nextStartTime = Math.max(now, this.nextStartTime);
    source.start(this.nextStartTime);
    this.nextStartTime += buffer.duration;

    this.scheduledSources.push(source);
    source.onended = () => {
      this.scheduledSources = this.scheduledSources.filter((item) => item !== source);
    };
  }

  stopAudioPlayback() {
    this.scheduledSources.forEach((source) => {
      try {
        source.stop();
      } catch (error) {
        console.debug("audio source already stopped", error);
      }
    });
    this.scheduledSources = [];
    if (this.audioContext) {
      this.nextStartTime = this.audioContext.currentTime;
    }
  }

  downsampleBuffer(buffer, sampleRate, outSampleRate) {
    if (sampleRate === outSampleRate) {
      return buffer;
    }
    const ratio = sampleRate / outSampleRate;
    const newLength = Math.round(buffer.length / ratio);
    const result = new Float32Array(newLength);
    let offsetResult = 0;
    let offsetBuffer = 0;
    while (offsetResult < result.length) {
      const nextOffsetBuffer = Math.round((offsetResult + 1) * ratio);
      let accum = 0;
      let count = 0;
      for (let i = offsetBuffer; i < nextOffsetBuffer && i < buffer.length; i += 1) {
        accum += buffer[i];
        count += 1;
      }
      result[offsetResult] = accum / count;
      offsetResult += 1;
      offsetBuffer = nextOffsetBuffer;
    }
    return result;
  }

  convertFloat32ToInt16(buffer) {
    const result = new Int16Array(buffer.length);
    for (let i = 0; i < buffer.length; i += 1) {
      result[i] = Math.min(1, Math.max(-1, buffer[i])) * 0x7fff;
    }
    return result.buffer;
  }
}
