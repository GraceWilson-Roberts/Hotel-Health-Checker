"""Serve the HTML dashboard and its background scan on this computer."""

import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from threading import Lock
from urllib.request import urlopen
import webbrowser

from capture_vah import capture_payload
from holiday_directory import DirectoryError, DirectoryUnavailableError, is_directory_address, scan_directory


HOST = "127.0.0.1"
PORT = 8765
SERIAL_SCAN = Lock()
PAGE = Path(__file__).with_name("hotel-health-checker.html")
MARKER = b'<meta name="hotel-health-checker-background" content="enabled">'
IDENTITY = b"hotel-health-checker-local"


class DashboardHandler(BaseHTTPRequestHandler):
    @property
    def authority(self):
        return f"{HOST}:{self.server.server_port}"

    def reply(self, status, body, content_type="text/plain; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def json_reply(self, status, value):
        self.reply(status, json.dumps(value, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        if self.headers.get("Host") != self.authority:
            self.reply(HTTPStatus.FORBIDDEN, b"Open the local dashboard address.")
            return
        if self.path == "/api/health":
            self.reply(HTTPStatus.OK, IDENTITY)
            return
        if self.path not in {"/", "/hotel-health-checker.html"}:
            self.reply(HTTPStatus.NOT_FOUND, b"Page not found.")
            return
        try:
            html = PAGE.read_bytes().replace(b"<head>", b"<head>\n" + MARKER, 1)
        except OSError:
            self.reply(HTTPStatus.SERVICE_UNAVAILABLE, b"Extract the full Hotel Health Checker ZIP and try again.")
            return
        self.reply(HTTPStatus.OK, html, "text/html; charset=utf-8")

    def do_POST(self):
        if self.path != "/api/directory":
            self.json_reply(HTTPStatus.NOT_FOUND, {"error": "Page not found."})
            return
        if (self.headers.get("Host") != self.authority or self.headers.get("Origin") != f"http://{self.authority}"
                or self.headers.get_content_type() != "application/json"):
            self.json_reply(HTTPStatus.FORBIDDEN, {"error": "Open the dashboard from the Windows launcher."})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096:
                raise ValueError
            payload = json.loads(self.rfile.read(size))
            url = payload.get("url") if isinstance(payload, dict) else None
            if not isinstance(url, str) or not is_directory_address(url):
                raise ValueError
        except ValueError:
            self.json_reply(HTTPStatus.BAD_REQUEST, {"error": "Choose an official Virgin Atlantic Holidays destination."})
            return
        if not SERIAL_SCAN.acquire(blocking=False):
            self.json_reply(HTTPStatus.CONFLICT, {"error": "Another background scan is running. Try again once it finishes."})
            return
        try:
            result = capture_payload(scan_directory(url, allow_browser_window=False))
        except DirectoryUnavailableError as error:
            self.json_reply(HTTPStatus.SERVICE_UNAVAILABLE, {"error": str(error)})
        except (DirectoryError, OSError) as error:
            self.json_reply(HTTPStatus.BAD_GATEWAY, {"error": str(error)})
        else:
            self.json_reply(HTTPStatus.OK, result)
        finally:
            SERIAL_SCAN.release()

    def log_message(self, *_args):
        pass


def existing_dashboard(address):
    try:
        with urlopen(address + "api/health", timeout=1.5) as response:
            return response.read(len(IDENTITY) + 1) == IDENTITY
    except OSError:
        return False


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--no-browser", action="store_true", help="Start the local dashboard without opening a tab.")
    args = parser.parse_args(argv)
    address = f"http://{HOST}:{args.port}/"
    try:
        server = ThreadingHTTPServer((HOST, args.port), DashboardHandler)
    except OSError:
        if existing_dashboard(address):
            if not args.no_browser:
                webbrowser.open(address)
            print(f"Hotel Health Checker is already running at {address}")
            return 0
        print(f"Hotel Health Checker could not use port {args.port}. Close the other app using that port and try again.")
        return 1
    with server:
        address = f"http://{HOST}:{server.server_port}/"
        print(f"Hotel Health Checker is running at {address}", flush=True)
        print("Keep this window open while using the dashboard. Press Ctrl+C to stop.", flush=True)
        if not args.no_browser:
            webbrowser.open(address)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
