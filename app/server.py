"""HTTP interface of the library service. Python standard library only."""
import json
import os
import signal
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from library import Library, Refused

HOST = "0.0.0.0"  # all interfaces: inside a container, 127.0.0.1 cannot be reached from outside
PORT = 8080
RELEASE = os.environ.get("RELEASE", "unknown")

library = Library(
    {"b1": "Site Reliability Engineering", "b2": "Accelerate", "b3": "Team Topologies"},
    max_reservations=int(os.environ["MAX_RESERVATIONS"]),  # no default: missing configuration must fail
)


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _change(self, action, success_status):
        if self.path != "/reservations":
            return self._send(404, {"error": "not found"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            action(body["book"], body["reader"])
        except Refused as exc:
            return self._send(409, {"error": str(exc)})
        except (ValueError, KeyError, TypeError):
            return self._send(400, {"error": "expected JSON with book and reader"})
        return self._send(success_status, {"book": body["book"], "reader": body["reader"]})

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {"status": "ok", "release": RELEASE})
        if self.path == "/books":
            return self._send(200, library.books())
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        self._change(library.reserve, 201)

    def do_DELETE(self):
        self._change(library.cancel, 200)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # stop quickly when the container is stopped
    print(f"library service {RELEASE} listening on {HOST}:{PORT}", flush=True)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
