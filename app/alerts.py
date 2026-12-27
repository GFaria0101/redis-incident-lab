"""Stands in for a chat or on-call tool: keeps what the Zabbix webhook sends."""
import json
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ALERTS = deque(maxlen=200)


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body):
        data = json.dumps(body, indent=2).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.reply(200, list(ALERTS))

    def do_POST(self):
        try:
            alert = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            alert["received_at"] = time.time()
        except (ValueError, TypeError):
            return self.reply(400, {"error": "invalid alert"})
        ALERTS.append(alert)
        print(json.dumps(alert), flush=True)
        self.reply(200, {"status": "received"})

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("", 8080), Handler).serve_forever()
