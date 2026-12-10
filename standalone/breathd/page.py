"""The local page: the room's state, the breathing rate, start and stop. Layout from tools/demo_ui.py (demo-ui branch),
without calibrate: this judge needs no empty-room baseline."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGE = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>호흡</title>
<style>
  body { font-family: sans-serif; margin: 0; padding: 16px; background: #fafafa; color: #222; }
  h1 { font-size: 1rem; color: #666; margin: 0 0 12px; }
  .room { color: #666; margin: 14px 0 4px; }
  .state { font-size: 2.6rem; font-weight: bold; padding: 28px 16px; border-radius: 12px;
           color: #fff; background: #666; text-align: center; min-height: 1.2em; }
  .rate { font-size: 1.6rem; text-align: center; margin: 12px 0 4px; min-height: 1.2em; }
  .detail { color: #555; margin: 6px 0 20px; text-align: center; min-height: 1.2em; }
  .buttons { display: flex; gap: 10px; }
  button { flex: 1; font-size: 1.3rem; padding: 18px 0; border: 0; border-radius: 10px; color: #fff; }
  button:disabled { opacity: 0.35; }
  #start { background: #2a2; } #stop { background: #d22; }
  #message { margin-top: 18px; color: #333; min-height: 1.2em; }
  #foot { margin-top: 24px; font-size: 0.85rem; color: #888; }
</style></head>
<body>
<h1>__TITLE__</h1>
<div id="rooms"></div>
<div class="buttons">
  <button id="start" type="button">start</button>
  <button id="stop" type="button">stop</button>
</div>
<div id="message"></div>
<div id="foot"></div>
<script>
const el = id => document.getElementById(id);

function clock(unix) {
  return new Date(unix * 1000).toLocaleTimeString("ko-KR", {hour12: false});
}

function render(s) {
  const box = el("rooms");
  while (box.children.length > s.rooms.length) box.lastChild.remove();
  while (box.children.length < s.rooms.length) {
    const d = document.createElement("div");
    for (const c of ["room", "state", "rate", "detail"]) d.appendChild(document.createElement("div")).className = c;
    box.appendChild(d);
  }
  s.rooms.forEach((r, i) => {
    const [name, state, rate, detail] = box.children[i].children;
    name.textContent = r.room === null ? "" : "방 " + r.room;
    state.textContent = r.label;
    state.style.background = r.colour;
    rate.textContent = r.rate;
    detail.textContent = r.detail;
  });
  el("start").disabled = s.running;
  el("stop").disabled = !s.running;
  el("message").textContent = s.message;
  el("foot").textContent = (s.session ? "녹화 " + s.session : "녹화 없음") + " · " + clock(s.now);
}

async function poll() {
  try {
    const r = await fetch("/status.json", {cache: "no-store"});
    render(await r.json());
  } catch (e) {
    el("message").textContent = "서버 연결 끊김";
  }
}

for (const name of ["start", "stop"]) {
  el(name).onclick = async () => {
    el(name).disabled = true;
    const r = await fetch("/" + name, {method: "POST"});
    el("message").textContent = (await r.json()).message;
    poll();
  };
}

poll();
setInterval(poll, 1000);
</script>
</body></html>
"""


def serve(bind, port, title, status, actions):
    """status() -> dict for /status.json; actions = {"/start": f, "/stop": f}, each returning a message."""
    page = PAGE.replace("__TITLE__", title).encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.split("?")[0] == "/status.json":
                self._send(json.dumps(status(), ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
            else:
                self._send(page, "text/html; charset=utf-8")

        def do_POST(self):
            action = actions.get(self.path)
            if action is None:
                self.send_error(404)
                return
            self._send(json.dumps({"message": action()}, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _send(self, body, content_type):
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer((bind, port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
