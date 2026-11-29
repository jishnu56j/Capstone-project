"""Stateless frontend UI and API reverse-proxy for the pipeline reference service."""
import json
import os
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

FRONTEND_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Pipeline reference service</title>
<style>
  :root {
    --bg: #101923;
    --panel: #172331;
    --border: #26384d;
    --text: #eef5fa;
    --muted: #a2b8ca;
    --accent: #82dfca;
    --warn: #f6c453;
    --danger: #ff7b72;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font: 16px/1.5 system-ui, -apple-system, sans-serif;
    padding: 4vw 6vw;
  }
  main { max-width: 56rem; margin: 0 auto; }
  small { color: var(--muted); letter-spacing: 0.04em; text-transform: uppercase; }
  h1 { font-size: clamp(1.9rem, 5vw, 3.2rem); margin: 0.2rem 0 0.75rem; }
  a { color: var(--accent); text-decoration: none; }
  a:hover { text-decoration: underline; }
  .links { margin-bottom: 1.5rem; color: var(--muted); }
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(12rem, 1fr));
    gap: 0.9rem;
    margin-bottom: 1.5rem;
  }
  .card {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 1rem 1.1rem;
  }
  .label { font-size: 0.8rem; color: var(--muted); text-transform: uppercase; }
  .value { font-size: 1.25rem; font-weight: 600; margin-top: 0.25rem; }
  .ready { color: var(--accent); }
  .unready { color: var(--danger); }
  form {
    display: grid;
    grid-template-columns: 2fr 1fr 1fr auto;
    gap: 0.6rem;
    margin-bottom: 1rem;
  }
  @media (max-width: 720px) {
    form { grid-template-columns: 1fr; }
  }
  input, select, button {
    background: #0d151e;
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 7px;
    padding: 0.55rem 0.75rem;
    font: inherit;
  }
  button {
    background: var(--accent);
    color: #0b141c;
    border-color: var(--accent);
    font-weight: 600;
    cursor: pointer;
  }
  button.secondary {
    background: transparent;
    color: var(--muted);
    border-color: var(--border);
    padding: 0.3rem 0.6rem;
    font-size: 0.85rem;
  }
  button.danger {
    background: transparent;
    color: var(--danger);
    border-color: var(--border);
    padding: 0.3rem 0.6rem;
    font-size: 0.85rem;
  }
  ul { list-style: none; padding: 0; margin: 0; display: grid; gap: 0.6rem; }
  li {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 0.75rem 1rem;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 1rem;
  }
  .badge {
    display: inline-block;
    font-size: 0.75rem;
    padding: 0.1rem 0.45rem;
    border-radius: 999px;
    border: 1px solid var(--border);
    margin-right: 0.4rem;
    text-transform: uppercase;
  }
  .sev-info { color: var(--accent); }
  .sev-warning { color: var(--warn); }
  .sev-critical { color: var(--danger); }
  .actions { display: flex; gap: 0.4rem; flex-shrink: 0; }
  .error-banner {
    background: #2b1619;
    border: 1px solid var(--danger);
    color: #ffd4d0;
    padding: 0.7rem 1rem;
    border-radius: 8px;
    margin-bottom: 1rem;
    display: none;
  }
</style>
</head>
<body>
<main>
  <small>Cloud DevOps CI/CD</small>
  <h1>Reference service</h1>
  <p class="links">
    <a href="/health">Health status</a> · <a href="/metrics">Service metrics</a>
  </p>

  <div id="error-banner" class="error-banner"></div>

  <section class="grid">
    <div class="card">
      <div class="label">Backend health</div>
      <div id="backend-status" class="value">Checking...</div>
    </div>
    <div class="card">
      <div class="label">Revision</div>
      <div id="backend-revision" class="value">-</div>
    </div>
    <div class="card">
      <div class="label">Stored events</div>
      <div id="event-count" class="value">-</div>
    </div>
    <div class="card">
      <div class="label">Uptime</div>
      <div id="backend-uptime" class="value">-</div>
    </div>
  </section>

  <section class="card">
    <h2 style="margin-top:0;font-size:1.1rem;">Pipeline Events (Backend API + SQLite)</h2>
    <form id="event-form">
      <input id="event-title" type="text" placeholder="Event title (e.g. Deploy staging)" required maxlength="120">
      <input id="event-source" type="text" placeholder="Source (e.g. ci)" value="manual" maxlength="60">
      <select id="event-severity">
        <option value="info">info</option>
        <option value="warning">warning</option>
        <option value="critical">critical</option>
      </select>
      <button type="submit">Add event</button>
    </form>
    <ul id="events-list"></ul>
  </section>
</main>
<script>
const statusEl = document.getElementById("backend-status");
const revEl = document.getElementById("backend-revision");
const countEl = document.getElementById("event-count");
const uptimeEl = document.getElementById("backend-uptime");
const listEl = document.getElementById("events-list");
const bannerEl = document.getElementById("error-banner");

function showError(msg) {
  if (!msg) {
    bannerEl.style.display = "none";
    bannerEl.textContent = "";
    return;
  }
  bannerEl.style.display = "block";
  bannerEl.textContent = msg;
}

async function loadState() {
  try {
    const [statusResp, eventsResp] = await Promise.all([
      fetch("/api/status"),
      fetch("/api/events")
    ]);
    if (!statusResp.ok || !eventsResp.ok) {
      throw new Error("Backend returned an error");
    }
    const statusData = await statusResp.json();
    const eventsData = await eventsResp.json();
    statusEl.textContent = statusData.status;
    statusEl.className = "value " + (statusData.status === "ready" ? "ready" : "unready");
    revEl.textContent = statusData.revision || "local";
    countEl.textContent = String(statusData.events ? statusData.events.total : 0);
    uptimeEl.textContent = statusData.uptime_seconds + "s";
    renderEvents(eventsData.events || []);
    showError("");
  } catch (err) {
    statusEl.textContent = "unreachable";
    statusEl.className = "value unready";
    showError("Backend service is unreachable. Start the backend container to restore API & persistence.");
  }
}

function renderEvents(events) {
  listEl.innerHTML = "";
  if (!events.length) {
    const empty = document.createElement("li");
    empty.textContent = "No pipeline events recorded yet.";
    listEl.appendChild(empty);
    return;
  }
  for (const ev of events) {
    const li = document.createElement("li");
    const info = document.createElement("div");

    const sev = document.createElement("span");
    sev.className = "badge sev-" + ev.severity;
    sev.textContent = ev.severity;
    info.appendChild(sev);

    const title = document.createElement("strong");
    title.textContent = ev.title;
    info.appendChild(title);

    const meta = document.createElement("div");
    meta.style.fontSize = "0.85rem";
    meta.style.color = "#a2b8ca";
    meta.textContent = ev.source + " · " + ev.status + " · " + ev.created_at;
    info.appendChild(meta);

    const actions = document.createElement("div");
    actions.className = "actions";
    if (ev.status !== "resolved") {
      const resBtn = document.createElement("button");
      resBtn.type = "button";
      resBtn.className = "secondary";
      resBtn.textContent = "Resolve";
      resBtn.onclick = async () => {
        await fetch("/api/events/" + ev.id + "/resolve", { method: "POST" });
        loadState();
      };
      actions.appendChild(resBtn);
    }
    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "danger";
    delBtn.textContent = "Delete";
    delBtn.onclick = async () => {
      await fetch("/api/events/" + ev.id, { method: "DELETE" });
      loadState();
    };
    actions.appendChild(delBtn);

    li.appendChild(info);
    li.appendChild(actions);
    listEl.appendChild(li);
  }
}

document.getElementById("event-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const title = document.getElementById("event-title").value.trim();
  const source = document.getElementById("event-source").value.trim() || "manual";
  const severity = document.getElementById("event-severity").value;
  if (!title) return;
  const resp = await fetch("/api/events", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title, source, severity })
  });
  if (resp.ok) {
    document.getElementById("event-title").value = "";
    loadState();
  } else {
    showError("Failed to create event.");
  }
});

loadState();
setInterval(loadState, 5000);
</script>
</body>
</html>
"""

PROXY_PREFIXES = ("/api/",)
PROXY_EXACT = {"/health", "/metrics", "/api/status", "/api/events"}


class Server(ThreadingHTTPServer):
    """Frontend HTTP server that serves static UI and proxies API/health/metrics to backend."""

    def __init__(self, address, backend_url="http://backend:8081"):
        self.backend_url = backend_url.rstrip("/")
        self._telemetry_queue = queue.Queue(maxsize=2048)
        self._telemetry_thread = threading.Thread(
            target=self._flush_telemetry, daemon=True
        )
        self._telemetry_thread.start()
        super().__init__(address, Handler)

    def track_frontend_hit(self, route, code):
        if not self.backend_url:
            return
        try:
            self._telemetry_queue.put_nowait((route, code))
        except queue.Full:
            pass

    def _flush_telemetry(self):
        while True:
            item = self._telemetry_queue.get()
            if item is None:
                self._telemetry_queue.task_done()
                return
            route, code = item
            try:
                body = json.dumps({"route": route, "code": code}).encode("utf-8")
                req = Request(
                    f"{self.backend_url}/internal/telemetry",
                    data=body,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(req, timeout=1):
                    pass
            except (URLError, OSError):
                pass
            finally:
                self._telemetry_queue.task_done()

    def server_close(self):
        try:
            self._telemetry_queue.put(None)
            self._telemetry_thread.join(timeout=2)
        finally:
            super().server_close()


class Handler(BaseHTTPRequestHandler):
    """Serve frontend pages and forward backend requests cleanly."""

    def log_message(self, *_args):
        # Avoid collecting client addresses, URLs or query strings.
        pass

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/":
            self.server.track_frontend_hit("/", 200)
            self.respond(200, "text/html; charset=utf-8", FRONTEND_HTML.encode("utf-8"))
            return
        if path == "/favicon.ico":
            self.respond(204, "image/x-icon", b"")
            return
        if self._is_backend_route(path):
            self._proxy_request("GET")
            return
        self.server.track_frontend_hit("unmatched", 404)
        self.respond(404, "application/json", b'{"error":"not found"}')

    def do_POST(self):
        if self._is_backend_route(urlsplit(self.path).path):
            self._proxy_request("POST")
            return
        self.respond(404, "application/json", b'{"error":"not found"}')

    def do_PATCH(self):
        if self._is_backend_route(urlsplit(self.path).path):
            self._proxy_request("PATCH")
            return
        self.respond(404, "application/json", b'{"error":"not found"}')

    def do_DELETE(self):
        if self._is_backend_route(urlsplit(self.path).path):
            self._proxy_request("DELETE")
            return
        self.respond(404, "application/json", b'{"error":"not found"}')

    def _is_backend_route(self, path):
        return path in PROXY_EXACT or any(path.startswith(prefix) for prefix in PROXY_PREFIXES)

    def _proxy_request(self, method):
        if not self.server.backend_url:
            self.respond(
                503,
                "application/json",
                b'{"status":"unready","error":"BACKEND_URL not configured"}',
            )
            return

        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            self.respond(400, "application/json", b'{"error":"invalid Content-Length"}')
            return
        if length < 0 or length > 16384:
            self.respond(400, "application/json", b'{"error":"invalid request body size"}')
            return
        body = self.rfile.read(length) if length > 0 else None
        headers = {}
        content_type = self.headers.get("Content-Type")
        if content_type:
            headers["Content-Type"] = content_type

        target_url = f"{self.server.backend_url}{self.path}"
        req = Request(target_url, data=body, headers=headers, method=method)
        try:
            with urlopen(req, timeout=5) as resp:
                resp_body = resp.read()
                resp_type = resp.getheader("Content-Type") or "application/json"
                self.respond(resp.status, resp_type, resp_body)
        except HTTPError as err:
            err_body = err.read()
            err_type = err.headers.get("Content-Type") or "application/json"
            self.respond(err.code, err_type, err_body)
        except (URLError, OSError):
            self.respond(
                503,
                "application/json",
                b'{"status":"unready","error":"backend unreachable"}',
            )

    def respond(self, code, content_type, data):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if data:
            self.wfile.write(data)


if __name__ == "__main__":
    with Server(
        ("0.0.0.0", int(os.getenv("PORT", "8080"))),
        os.getenv("BACKEND_URL", "http://backend:8081"),
    ) as server:
        server.serve_forever()
