"""Serve still frames from a Pi ribbon camera to GIG's local recorder."""

import argparse
import io
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app-port", type=int, default=8765)
    args = parser.parse_args()
    try:
        from picamera2 import Picamera2
    except ImportError:
        parser.exit(1, "Install python3-picamera2 on Raspberry Pi OS and run with /usr/bin/python3.\n")

    lock = threading.Lock()
    app_origins = {f"http://{host}:{args.app_port}" for host in ("localhost", "127.0.0.1")}

    class Frames(BaseHTTPRequestHandler):
        def do_GET(self):
            origin = self.headers.get("Origin", "")
            if self.headers.get("Host") != "127.0.0.1:8766" or origin not in app_origins:
                self.send_error(403)
                return
            if urlsplit(self.path).path != "/frame.jpg":
                self.send_error(404)
                return
            try:
                with lock, io.BytesIO() as output:
                    camera.capture_file(output, format="jpeg")
                    frame = output.getvalue()
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(frame)))
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(frame)
            except (ConnectionResetError, BrokenPipeError):
                return
            except Exception as error:
                self.log_error("Frame capture failed: %s", error)
                self.send_error(503)

        def log_request(self, code="-", size="-"):
            if str(code) != "200":
                super().log_request(code, size)

    with ThreadingHTTPServer(("127.0.0.1", 8766), Frames) as server, Picamera2() as camera:
        camera.configure(camera.create_video_configuration(main={"size": (640, 480), "format": "RGB888"}))
        camera.start()
        print("CSI bridge ready on this Pi. Select Pi ribbon camera in the GIG bench.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
