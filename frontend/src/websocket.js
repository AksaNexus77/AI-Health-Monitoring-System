/**
 * WebSocket client with exponential backoff and connection-state callbacks.
 *
 * Reconnects up to a max delay (default 30s) with jitter. Emits
 * "connected" / "disconnected" / "reconnect" events so the UI can show state.
 */

export class RealtimeClient {
  constructor(url, handlers = {}) {
    this.url = url;
    this.handlers = handlers;
    this.socket = null;
    this.intent = false; // true while we want a connection
    this.attempt = 0;
    this.maxDelay = 30000;
    this.baseDelay = 1000;
    this.timer = null;
  }

  setHandlers(handlers) {
    Object.assign(this.handlers, handlers);
  }

  connect() {
    this.intent = true;
    this._open();
  }

  _open() {
    if (!this.intent) return;
    if (typeof window === "undefined") return;
    // Use native WebSocket. If the backend uses Socket.IO, the UI's ws client
    // falls back to polling/SSE. Here we support both: detect /socket.io.
    const isSocketIO = this.url.includes("/socket.io");
    if (isSocketIO && typeof io !== "undefined") {
      this._openSocketIO();
    } else {
      this._openNative();
    }
  }

  _openSocketIO() {
    const socket = io(this.url, { transports: ["websocket", "polling"] });
    this.socket = socket;
    socket.on("connect", () => {
      this.attempt = 0;
      this.handlers.onConnected?.();
      socket.emit("request_history", { hours: 24, limit: 200 });
    });
    socket.on("disconnect", () => this.handlers.onDisconnected?.());
    socket.on("connect_error", () => this._scheduleReconnect());
    socket.on("vitals_update", (d) => this.handlers.onVitals?.(d));
    socket.on("alert", (a) => this.handlers.onAlert?.(a));
    socket.on("history_data", (d) => this.handlers.onHistory?.(d));
  }

  _openNative() {
    try {
      const ws = new WebSocket(this.url);
      this.socket = ws;
      ws.onopen = () => {
        this.attempt = 0;
        this.handlers.onConnected?.();
      };
      ws.onmessage = (ev) => {
        let data;
        try {
          data = JSON.parse(ev.data);
        } catch {
          return;
        }
        if (data.type === "vitals_update") this.handlers.onVitals?.(data.payload ?? data);
        else if (data.type === "alert") this.handlers.onAlert?.(data);
        else if (data.type === "history") this.handlers.onHistory?.(data);
      };
      ws.onclose = () => {
        this.handlers.onDisconnected?.();
        this._scheduleReconnect();
      };
      ws.onerror = () => ws.close();
    } catch (e) {
      this.handlers.onError?.(e);
      this._scheduleReconnect();
    }
  }

  _scheduleReconnect() {
    if (!this.intent) return;
    if (this.timer) return;
    const delay = Math.min(this.baseDelay * 2 ** this.attempt, this.maxDelay);
    const jitter = Math.random() * 300;
    this.attempt += 1;
    this.handlers.onReconnecting?.(delay + jitter);
    this.timer = setTimeout(() => {
      this.timer = null;
      this._open();
    }, delay + jitter);
  }

  disconnect() {
    this.intent = false;
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    try {
      this.socket?.close?.();
    } catch {
      /* ignore */
    }
    this.socket = null;
  }
}

export { RealtimeClient };