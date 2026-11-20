"""Standalone loopback-only development HTTP server. No product routes or DB writes."""

import argparse
import json
import mimetypes
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

from app.ml.inference.output01_ac_assets import Output01InitializationError
from pydantic import ValidationError

from tools.output01_viewer import viewer as module
from tools.output01_viewer.repository import NotAllowed


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, viewer):
        if not 0 <= port <= 65535:
            raise ValueError("Invalid port")
        self.viewer = viewer
        super().__init__(("127.0.0.1", port), Handler)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # No caption, search text, credentials or request bodies in logs.

    def respond(self, status, value, content_type="application/json; charset=utf-8"):
        body = (
            json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
            if content_type.startswith("application/json")
            else value
        )
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(body)

    def local_request(self):
        allowed = {
            f"127.0.0.1:{self.server.server_port}",
            f"localhost:{self.server.server_port}",
        }
        if self.headers.get("Host") not in allowed:
            raise NotAllowed("Loopback host required")
        origin = self.headers.get("Origin")
        if origin and origin not in {"http://" + host for host in allowed}:
            raise NotAllowed("Same-origin requests only")

    def dispatch(self, post=False):
        try:
            self.local_request()
            url = urlsplit(self.path)
            query = parse_qs(url.query)
            app = self.server.viewer
            if post:
                if (
                    self.headers.get("Content-Type", "").split(";")[0]
                    != "application/json"
                ):
                    raise ValueError("Send application/json")
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 2 * 1024 * 1024:
                    raise ValueError("JSON payload must be between 1 byte and 2 MiB")
                payload = json.loads(self.rfile.read(length))
                if url.path == "/api/predict":
                    result = app.predict(payload)
                elif url.path == "/api/export":
                    result = app.export(payload)
                else:
                    self.respond(404, {"error": "Unknown endpoint"})
                    return
            elif url.path in ("/", "/index.html"):
                self.respond(
                    200,
                    (Path(__file__).parent / "static/index.html").read_bytes(),
                    "text/html; charset=utf-8",
                )
                return
            elif url.path == "/favicon.ico":
                self.respond(200, b"", "image/x-icon")
                return
            elif url.path == "/api/meta":
                result = app.metadata()
            elif url.path == "/api/creators":
                result = app.repository.list_creators(
                    query.get("mode", ["all"])[0],
                    query.get("q", [""])[0],
                    int(query.get("limit", ["50"])[0]),
                )
            elif url.path.startswith("/api/creator/"):
                if query.get("mode", ["all"])[0] not in ("all", "uncategorised"):
                    raise ValueError("Invalid creator mode")
                result = app.creator(
                    url.path.removeprefix("/api/creator/"),
                    query.get("mode", ["all"])[0] == "uncategorised",
                )
            elif url.path.startswith("/reports/"):
                name = url.path.removeprefix("/reports/")
                if not re.fullmatch(r"[a-zA-Z0-9_-]+\.html", name):
                    raise ValueError("Invalid report filename")
                path = module.REPORT_ROOT / name
                if (
                    path.is_symlink()
                    or path.resolve().parent != module.REPORT_ROOT.resolve()
                    or not path.is_file()
                ):
                    self.respond(404, {"error": "Report not found"})
                    return
                self.respond(
                    200,
                    path.read_bytes(),
                    mimetypes.guess_type(path)[0] + "; charset=utf-8",
                )
                return
            else:
                self.respond(404, {"error": "Not found"})
                return
            self.respond(200, result)
        except NotAllowed as exc:
            self.respond(403, {"error": str(exc)})
        except (ValidationError, ValueError, TypeError):
            self.respond(
                400,
                {
                    "error": "Invalid request. Check the inputs and the 50-caption limit."
                },
            )
        except Exception:  # noqa: BLE001 -- HTTP boundary never returns credentials or captions.
            self.respond(
                503,
                {
                    "error": "Local data or inference is unavailable. Check the local DB and verified assets."
                },
            )

    def do_GET(self):
        self.dispatch()

    def do_POST(self):
        self.dispatch(post=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    try:
        app = module.Viewer.from_env()
        server = LocalServer(args.port, app)
    except Exception as exc:  # noqa: BLE001 -- startup failure is fatal, no fallback.
        print(
            "Viewer startup failed: " + str(exc)
            if isinstance(exc, (ValueError, Output01InitializationError))
            else "Viewer startup failed ("
            + type(exc).__name__
            + "). Check the explicit local DB and verified bundle/encoder paths.",
            file=sys.stderr,
        )
        raise SystemExit(1) from None
    print(
        f"Read-only BrandBridge Content Model Review: http://127.0.0.1:{server.server_port}", flush=True
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        app.repository.close()


if __name__ == "__main__":
    main()
