// Only the top-level Studio page requests microphone access. Adapter embeds
// remain sandboxed and the model credentials stay in the controller.
const panel = document.getElementById('voice');
const button = panel.querySelector('button');
const status = panel.querySelector('span');
const meter = panel.querySelector('meter');
const idle = 'Laptop mic and speaker · Audio goes to OpenAI · API charges may apply';
let active;

function stop(message = idle) {
  const call = active;
  active = null;
  clearTimeout(call?.timer);
  call?.stream?.getTracks().forEach(track => track.stop());
  call?.socket?.close();
  call?.context?.close();
  button.textContent = 'Start talking';
  button.setAttribute('aria-pressed', 'false');
  status.textContent = message;
  meter.hidden = true;
  meter.value = 0;
}

async function start(port) {
  const call = active = {};
  button.textContent = 'Stop talking';
  button.setAttribute('aria-pressed', 'true');
  status.textContent = 'Allow microphone access…';
  try {
    const context = call.context = new AudioContext({sampleRate:24000});
    await context.resume();
    await context.audioWorklet.addModule('/duplex.js');
    if (active !== call) return;
    const stream = await navigator.mediaDevices.getUserMedia({
      audio:{channelCount:1, echoCancellation:true, noiseSuppression:true}
    });
    if (active !== call) return stream.getTracks().forEach(track => track.stop());
    call.stream = stream;
    meter.hidden = false;
    const track = stream.getAudioTracks()[0];
    track.onended = () => { if (active === call) stop('Microphone disconnected'); };
    const node = new AudioWorkletNode(context, 'duplex-audio', {outputChannelCount:[1]});
    context.createMediaStreamSource(stream).connect(node).connect(context.destination);
    const socket = call.socket = new WebSocket('ws://127.0.0.1:' + port);
    socket.binaryType = 'arraybuffer';
    function connecting() {
      status.textContent = 'Connecting to live voice…';
      clearTimeout(call.timer);
      call.timer = setTimeout(() => {
        if (active === call) stop('Voice unavailable. Check OPENAI_API_KEY and the controller log.');
      }, 30000);
    }
    connecting();
    socket.onclose = e => {
      if (active === call) stop(e.code === 1013 ? 'Audio busy. Close the other session and retry.' : 'Audio disconnected. Try again.');
    };
    socket.onmessage = ({data}) => {
      if (active !== call) return;
      if (data === 'ready') {
        clearTimeout(call.timer);
        status.textContent = 'Listening · Laptop mic and speaker';
      } else if (data === 'connecting') {
        connecting();
      } else {
        node.port.postMessage(data);
      }
    };
    node.port.onmessage = ({data}) => {
      if (active !== call) return;
      if (data === 'overflow' || socket.bufferedAmount > 96000) return stop('Audio stalled. Try again.');
      let peak = 0;
      for (const sample of data) peak = Math.max(peak, Math.abs(sample));
      meter.value = Math.max(meter.value * .85, Math.sqrt(peak));
      if (socket.readyState === WebSocket.OPEN) socket.send(data);
    };
  } catch (error) {
    if (active === call) stop(error.name === 'NotAllowedError' ?
      'Microphone blocked. Allow it in browser settings and retry.' :
      'Audio unavailable. Check your browser and laptop microphone.');
  }
}

export function setupVoice(catalog) {
  stop();
  const provider = Object.values(catalog.providers).find(p => p.streams['audio.input']);
  const mic = provider?.streams['audio.input'];
  const port = mic?.browser_port;
  panel.hidden = !(window === window.top && catalog.launch.includes('voice_session') &&
    mic?.on_demand && mic.sample_rate === 24000 && provider.operations.stream_audio?.sample_rate === 24000 &&
    Number.isInteger(port) && port > 0 && port <= 65535);
  button.onclick = () => active ? stop() : start(port);
}

export function enableVoice(enabled) {
  if (!enabled && active) stop();
  button.disabled = !enabled;
}

window.addEventListener('pagehide', () => stop());
