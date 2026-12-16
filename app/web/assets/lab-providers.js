// One small adapter per voice provider. Each gets { session, connected, transcript, agentSpeaking, error, ended } and returns { stop }.
// The session comes from our server: it never holds a secret key, only a short-lived call token.
// SDK versions are pinned; they load only when that provider's call starts.
const SDK = {
  vapi: 'https://esm.sh/@vapi-ai/web@3.1.1',
  retell: 'https://esm.sh/retell-client-js-sdk@3.0.5',
  ultravox: 'https://esm.sh/ultravox-client@0.6.0',
  elevenlabs: 'https://esm.sh/@elevenlabs/client@1.42.1',
};
const wsUrl = path => `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}${path}`;
const text = v => (typeof v === 'string' ? v : (v && (v.message || v.errorMsg || v.error?.message || v.error?.msg || v.error)) || 'the call failed');

// ---------------------------------------------------------------- 1. Vapi
async function vapi(ev) {
  const Vapi = (await import(SDK.vapi)).default;
  const client = new Vapi(ev.session.public_key);
  let n = 0;
  client.on('call-start', ev.connected);
  client.on('call-end', ev.ended);
  client.on('speech-start', () => ev.agentSpeaking(true));
  client.on('speech-end', () => ev.agentSpeaking(false));
  client.on('message', m => {
    if (m.type !== 'transcript') return;
    const role = m.role === 'assistant' ? 'agent' : 'user';
    const final = m.transcriptType === 'final';
    ev.transcript(role, m.transcript, final, `${role}-${n}`);
    if (final) n += 1;
  });
  client.on('error', e => ev.error(String(text(e))));
  client.on('call-start-failed', e => ev.error(String(text(e))));
  await client.start(ev.session.assistant);
  return { stop: () => client.stop() };
}

// ---------------------------------------------------------------- 2. Retell (voice through its SDK, live words through our server)
async function retell(ev) {
  const { RetellWebClient } = await import(SDK.retell);
  const client = new RetellWebClient();
  let words = null, quiet = 0, talking = false;
  client.on('call_started', ev.connected);
  client.on('call_ended', ev.ended);
  client.on('error', e => ev.error(String(text(e))));
  // The SDK has no "agent is speaking" event: the agent's own sound level says it.
  client.on('audio', samples => {
    let sum = 0;
    for (let i = 0; i < samples.length; i += 4) sum += samples[i] * samples[i];
    const loud = Math.sqrt(sum / (samples.length / 4 || 1)) > 0.012;
    if (loud) { quiet = 0; if (!talking) { talking = true; ev.agentSpeaking(true); } }
    else if (talking && (quiet += samples.length) > 14000) { talking = false; ev.agentSpeaking(false); }
  });
  const s = ev.session;
  await client.startCall({ callId: s.call_id, accessToken: s.access_token, transport: s.transport, iceServers: s.ice_servers, emitRawAudioSamples: true });
  try {
    words = new WebSocket(wsUrl(s.words));
    words.onmessage = e => {
      let m;
      try { m = JSON.parse(e.data); } catch { return; }
      const list = Object.values(m).find(v => Array.isArray(v) && v.length && typeof v[0] === 'object' && 'content' in v[0]) || (m.content && m.role ? [m] : []);
      list.forEach((t, i) => { if (t.role === 'agent' || t.role === 'user') ev.transcript(t.role, t.content, true, `r-${t.id ?? i}`); });
    };
  } catch { /* the call works without the words */ }
  return { stop: () => { try { words && words.close(); } catch { /* closed */ } client.stopCall(); } };
}

// ---------------------------------------------------------------- 3. Ultravox
async function ultravox(ev) {
  const { UltravoxSession } = await import(SDK.ultravox);
  const s = new UltravoxSession();
  let live = false;
  s.addEventListener('status', () => {
    const st = s.status;
    if (!live && ['idle', 'listening', 'thinking', 'speaking'].includes(st)) { live = true; ev.connected(); }
    if (live) ev.agentSpeaking(st === 'speaking');
    if (live && st === 'disconnected') ev.ended();
  });
  s.addEventListener('transcripts', () => {
    for (const t of s.transcripts) ev.transcript(t.speaker === 'agent' ? 'agent' : 'user', t.text, t.isFinal, `u-${t.speaker}-${t.ordinal}`);
  });
  s.addEventListener('error', e => ev.error(String(text(e.error))));
  s.joinCall(ev.session.join_url);
  return { stop: () => s.leaveCall() };
}

// ---------------------------------------------------------------- 4. ElevenLabs Agents
async function elevenlabs(ev) {
  const { Conversation } = await import(SDK.elevenlabs);
  let n = 0;
  const conv = await Conversation.startSession({
    conversationToken: ev.session.token,
    overrides: { agent: { firstMessage: ev.session.first_message, language: ev.session.language } },
    onConnect: ev.connected,
    onDisconnect: d => (d && d.reason === 'error' ? ev.error(String(d.message || 'the call dropped')) : ev.ended()),
    onMessage: m => { n += 1; ev.transcript((m.role || m.source) === 'user' ? 'user' : 'agent', m.message, true, `e-${n}`); },
    onModeChange: m => ev.agentSpeaking(m.mode === 'speaking'),
    onError: message => ev.error(String(text(message))),
  });
  return { stop: () => conv.endSession() };
}

// ---------------------------------------------------------------- 5. Deepgram Voice Agent (raw sound over a socket through our server)
const WORKLET = `class Mic extends AudioWorkletProcessor {
  process(inputs) {
    const ch = inputs[0][0];
    if (ch) { const out = new Int16Array(ch.length); for (let i = 0; i < ch.length; i++) { const v = Math.max(-1, Math.min(1, ch[i])); out[i] = v < 0 ? v * 0x8000 : v * 0x7fff; } this.port.postMessage(out.buffer, [out.buffer]); }
    return true;
  }
}
registerProcessor('lab-mic', Mic);`;

async function deepgram(ev) {
  const { socket, input_rate: inRate, output_rate: outRate } = ev.session;
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
  const mic = new AudioContext({ sampleRate: inRate });
  const out = new AudioContext({ sampleRate: outRate });
  await mic.audioWorklet.addModule(URL.createObjectURL(new Blob([WORKLET], { type: 'application/javascript' })));
  const node = new AudioWorkletNode(mic, 'lab-mic');
  mic.createMediaStreamSource(stream).connect(node);
  const ws = new WebSocket(wsUrl(socket));
  ws.binaryType = 'arraybuffer';
  let ready = false, closed = false, next = 0, playing = [], talkTimer = 0, n = 0;
  node.port.onmessage = e => { if (ready && ws.readyState === 1) ws.send(e.data); };

  const hush = () => {   // the caller spoke: drop what the agent still had to say
    playing.forEach(src => { try { src.stop(); } catch { /* done */ } });
    playing = [];
    next = 0;
    clearTimeout(talkTimer);
    ev.agentSpeaking(false);
  };
  const play = buf => {
    const pcm = new Int16Array(buf);
    if (!pcm.length) return;
    const audio = out.createBuffer(1, pcm.length, outRate);
    const ch = audio.getChannelData(0);
    for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] / 0x8000;
    const src = out.createBufferSource();
    src.buffer = audio;
    src.connect(out.destination);
    next = Math.max(next, out.currentTime + 0.03);
    src.start(next);
    next += audio.duration;
    playing.push(src);
    src.onended = () => { playing = playing.filter(x => x !== src); };
    ev.agentSpeaking(true);
    clearTimeout(talkTimer);
    talkTimer = setTimeout(() => ev.agentSpeaking(false), Math.max(0, (next - out.currentTime) * 1000) + 120);
  };

  ws.onmessage = e => {
    if (typeof e.data !== 'string') return play(e.data);
    let m;
    try { m = JSON.parse(e.data); } catch { return; }
    if (m.type === 'SettingsApplied') { ready = true; ev.connected(); }
    else if (m.type === 'ConversationText') { n += 1; ev.transcript(m.role === 'user' ? 'user' : 'agent', m.content, true, `d-${n}`); }
    else if (m.type === 'UserStartedSpeaking') hush();
    else if (m.type === 'LabNote') ev.transcript('agent', `(${m.description})`, true, 'd-note');
    else if (m.type === 'Error') ev.error(String(m.description || 'Deepgram reported an error'));
  };
  ws.onclose = () => { if (!closed) ev.ended(); };
  ws.onerror = () => { if (!ready && !closed) ev.error('the connection could not be opened'); };
  return {
    stop: () => {
      closed = true;
      hush();
      try { ws.close(); } catch { /* closed */ }
      stream.getTracks().forEach(t => t.stop());
      mic.close().catch(() => {});
      out.close().catch(() => {});
    },
  };
}

// ---------------------------------------------------------------- 6. OpenAI Realtime (WebRTC with a one-minute client secret)
async function openai(ev) {
  const pc = new RTCPeerConnection();
  const audio = new Audio();
  audio.autoplay = true;
  pc.ontrack = e => { audio.srcObject = e.streams[0]; };
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
  pc.addTrack(stream.getTracks()[0], stream);
  const dc = pc.createDataChannel('oai-events');
  const parts = new Map();
  let closed = false;
  dc.onopen = () => {
    ev.connected();
    // the same opening line as every other provider
    dc.send(JSON.stringify({ type: 'response.create', response: { instructions: `Start the call. Say exactly this and nothing else: "${ev.session.opening}"` } }));
  };
  dc.onmessage = e => {
    let m;
    try { m = JSON.parse(e.data); } catch { return; }
    const id = m.item_id || m.response_id || '';
    if (m.type === 'response.output_audio_transcript.delta') { parts.set(id, (parts.get(id) || '') + (m.delta || '')); ev.transcript('agent', parts.get(id), false, `a-${id}`); }
    else if (m.type === 'response.output_audio_transcript.done') ev.transcript('agent', m.transcript || parts.get(id), true, `a-${id}`);
    else if (m.type === 'conversation.item.input_audio_transcription.delta') { parts.set('u' + id, (parts.get('u' + id) || '') + (m.delta || '')); ev.transcript('user', parts.get('u' + id), false, `u-${id}`); }
    else if (m.type === 'conversation.item.input_audio_transcription.completed') ev.transcript('user', m.transcript, true, `u-${id}`);
    else if (m.type === 'output_audio_buffer.started') ev.agentSpeaking(true);
    else if (m.type === 'output_audio_buffer.stopped' || m.type === 'output_audio_buffer.cleared') ev.agentSpeaking(false);
    else if (m.type === 'error') ev.error(String((m.error && m.error.message) || 'OpenAI reported an error'));
  };
  pc.onconnectionstatechange = () => { if (!closed && ['failed', 'closed', 'disconnected'].includes(pc.connectionState)) ev.ended(); };
  const offer = await pc.createOffer();
  await pc.setLocalDescription(offer);
  const r = await fetch(ev.session.url, { method: 'POST', body: offer.sdp, headers: { Authorization: `Bearer ${ev.session.client_secret}`, 'Content-Type': 'application/sdp' } });
  if (!r.ok) { stream.getTracks().forEach(t => t.stop()); pc.close(); throw new Error(`OpenAI did not accept the call (${r.status}).`); }
  await pc.setRemoteDescription({ type: 'answer', sdp: await r.text() });
  return {
    stop: () => {
      closed = true;
      try { dc.close(); } catch { /* closed */ }
      stream.getTracks().forEach(t => t.stop());
      pc.close();
      audio.srcObject = null;
    },
  };
}

export const adapters = { vapi, retell, ultravox, elevenlabs, deepgram, openai };
