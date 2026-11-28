const BACKOFF_MIN_MS = 500;
const BACKOFF_MAX_MS = 8000;
const PING_EVERY_MS = 15000;
const SILENCE_LIMIT_MS = 45000;

export function connectSocket({ role, client, onMessage, onStatus }) {
  const url = `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws?role=${role}`;
  let ws = null;
  let delay = BACKOFF_MIN_MS;
  let header = null;
  let lastFrameAt = 0;
  let pingTimer = 0;

  function open() {
    onStatus('connecting');
    ws = new WebSocket(url);
    ws.binaryType = 'arraybuffer';
    ws.onopen = () => {
      delay = BACKOFF_MIN_MS;
      lastFrameAt = performance.now();
      send({ type: 'hello', role, client });
      pingTimer = setInterval(keepAlive, PING_EVERY_MS);
      onStatus('open');
    };
    ws.onmessage = (event) => {
      lastFrameAt = performance.now();
      receive(event.data);
    };
    ws.onclose = () => {
      clearInterval(pingTimer);
      header = null;
      ws = null;
      onStatus('closed');
      const jitter = 0.8 + Math.random() * 0.4;
      setTimeout(open, delay * jitter);
      delay = Math.min(delay * 2, BACKOFF_MAX_MS);
    };
  }

  function keepAlive() {
    if (performance.now() - lastFrameAt > SILENCE_LIMIT_MS) ws?.close();
    else send({ type: 'ping' });
  }

  function receive(data) {
    if (typeof data !== 'string') {
      if (!header) {
        console.warn('Binary frame without a header, dropped');
        return;
      }
      const announced = header;
      header = null;
      if (data.byteLength !== announced.bytes) {
        console.warn(`Binary frame is ${data.byteLength} bytes, header announced ${announced.bytes}`);
      }
      onMessage(announced, data);
      return;
    }
    let msg;
    try {
      msg = JSON.parse(data);
    } catch {
      console.warn('Invalid JSON frame, dropped');
      return;
    }
    if (!msg || typeof msg.type !== 'string') return;
    if (header) {
      console.warn(`"${header.type}" header never got its binary frame`);
      header = null;
    }
    if (Number(msg.bytes) > 0) header = msg;
    else onMessage(msg, null);
  }

  function isOpen() {
    return ws !== null && ws.readyState === WebSocket.OPEN;
  }

  function send(msg) {
    if (!isOpen()) return false;
    ws.send(JSON.stringify(msg));
    return true;
  }

  function sendWithBinary(msg, payload) {
    if (!isOpen()) return false;
    ws.send(JSON.stringify(msg));
    ws.send(payload);
    return true;
  }

  open();
  return {
    send,
    sendWithBinary,
    get connected() { return isOpen(); },
  };
}
