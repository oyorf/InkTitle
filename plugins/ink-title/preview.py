"""Short lived, local-only transport for the InkTitle settings & organizer UI in Codex."""
import json
import secrets
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ALLOWED_TOOLS = {
    "ink_panel_load",
    "ink_panel_toggle",
    "ink_panel_save",
    "ink_panel_sample",
    "ink_panel_pick_folder",
    "ink_panel_projects",
    "ink_panel_scan",
    "ink_panel_locked",
    "ink_panel_history",
    "ink_panel_undo",
    "ink_panel_diagnostics",
    "ink_panel_sidebar",
    "ink_panel_start_sync",
    "ink_panel_sync_status",
    "ink_panel_retry",
    "ink_panel_unlock",
    "ink_panel_suggest",
    "ink_panel_apply",
}


def run(page, invoke, failure):
    route = "/" + secrets.token_urlsafe(24) + "/"
    end = time.monotonic() + 3600
    nonce = secrets.token_hex(16)
    body = page.replace("<script>", f'<script nonce="{nonce}">').encode()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, content, mime):
            self.send_response(200)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; base-uri 'none'; "
                             f"script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; "
                             "connect-src 'self'; img-src data:; frame-ancestors 'none'; form-action 'none'")
            self.end_headers()
            self.wfile.write(content)

        def do_GET(self):
            if self.headers.get("Host") != host or self.path != route:
                return self.send_error(404)
            self.reply(body, "text/html")

        def do_POST(self):
            if (self.headers.get("Host") != host or self.path != route + "settings"
                    or self.headers.get("Origin") != origin or self.headers.get("X-Title-Panel") != "1"
                    or self.headers.get_content_type() != "application/json"):
                return self.send_error(403)
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 1 or length > 500000:
                    return self.send_error(413)
                payload = json.loads(self.rfile.read(length))
                if payload["name"] not in ALLOWED_TOOLS:
                    return self.send_error(403)
                response = invoke(payload["name"], payload["arguments"])
            except Exception as e:
                response = {"isError": True, "content": [{"type": "text", "text": failure(e)}]}
            self.reply(json.dumps(response).encode(), "application/json")

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        host = "127.0.0.1:" + str(server.server_port)
        origin = "http://" + host
        print(origin + route, flush=True)
        server.timeout = 5
        while time.monotonic() < end:
            server.handle_request()
