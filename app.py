"""Serve the GIG training drill on this computer with no external dependencies."""

import argparse
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from uuid import UUID


WEB = Path(__file__).resolve().parent / "web"
ASSETS = {
    "index.html": "text/html; charset=utf-8",
    "app.js": "text/javascript; charset=utf-8",
    "csi.js": "text/javascript; charset=utf-8",
    "optics.js": "text/javascript; charset=utf-8",
    "sound.js": "text/javascript; charset=utf-8",
    "console-heading.woff2": "font/woff2",
    "Barlow-LICENSE.txt": "text/plain; charset=utf-8",
    "style.css": "text/css; charset=utf-8",
    "prompt.wav": "audio/wav",
}
ATTEMPT_FIELDS = (
    "id", "item_id", "mode", "phase", "participant", "prompt", "duration_ms", "declaration",
)
ASSESSMENT_FIELDS = ("check", "condition", "visibility")
CLIP_TYPES = {"video/webm": ".webm", "video/mp4": ".mp4"}
MAX_CLIP = 64 * 1024 * 1024
CHUNK = 128 * 1024


class RequestError(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def check_fields(values, fields):
    if not isinstance(values, dict) or set(values) != set(fields):
        raise RequestError(400, "Expected fields: " + ", ".join(fields))


def check_choice(values, key, choices):
    if values[key] not in choices:
        raise RequestError(400, "Invalid " + key)


def check_text(values, key, maximum, allow_empty=False):
    value = values[key]
    if not isinstance(value, str) or len(value) > maximum or (not allow_empty and not value.strip()):
        raise RequestError(400, "Invalid " + key)
    if any(ord(c) < 32 and c not in ("\n", "\t") for c in value):
        raise RequestError(400, "Unexpected control character in " + key)
    if key != "prompt" and ("\n" in value or "\t" in value):
        raise RequestError(400, "Invalid " + key)
    try:
        value.encode("utf-8")
    except UnicodeError:
        raise RequestError(400, "Invalid Unicode in " + key)


def attempt_id(value):
    try:
        if not isinstance(value, str) or len(value) != 36:
            raise ValueError
        return str(UUID(value))
    except ValueError:
        raise RequestError(400, "Expected an attempt UUID")


def canonical_attempt(values):
    check_fields(values, ATTEMPT_FIELDS)
    values["id"] = attempt_id(values["id"])
    check_text(values, "item_id", 40)
    check_text(values, "participant", 80)
    check_text(values, "prompt", 2000, allow_empty=True)
    check_choice(values, "mode", ("glasses", "phone", "paper"))
    check_choice(values, "phase", ("practice", "retest"))
    if values["phase"] == "retest" and values["prompt"]:
        raise RequestError(400, "An unaided retest must have an empty prompt")
    if values["phase"] == "practice" and not values["prompt"].strip():
        raise RequestError(400, "Practice requires an instructor-approved prompt")
    check_choice(values, "declaration", ("ready", "hold", "uncertain"))
    duration = values["duration_ms"]
    if type(duration) is not int or duration < 0 or duration > 2**63 - 1:
        raise RequestError(400, "Invalid duration_ms")
    return json.dumps(values, ensure_ascii=False, sort_keys=True)


def digest_file(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(CHUNK), b""):
            checksum.update(chunk)
    return checksum.digest()


class DrillServer(ThreadingHTTPServer):
    def __init__(self, address, data_dir):
        data_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.clips = data_dir / "clips"
        self.clips.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.database = data_dir / "drill.sqlite3"
        self.database.touch(mode=0o600, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS attempts (
                id TEXT PRIMARY KEY, created_at TEXT NOT NULL,
                payload TEXT NOT NULL, assessment TEXT
            )""")
        super().__init__(address, DrillHandler)

    def connect(self):
        db = sqlite3.connect(self.database, timeout=15)
        db.row_factory = sqlite3.Row
        return db

    def clip_for(self, key):
        for media, extension in CLIP_TYPES.items():
            path = self.clips / (key + extension)
            if path.is_file():
                return path, media
        return None, None

    def present(self, row):
        if row is None:
            raise RequestError(404, "Attempt not found")
        result = json.loads(row["payload"])
        result["created_at"] = row["created_at"]
        result["has_clip"] = self.clip_for(row["id"])[0] is not None
        result["assessment"] = json.loads(row["assessment"]) if row["assessment"] else None
        return result

    def get_attempt(self, db, key):
        return self.present(db.execute("SELECT * FROM attempts WHERE id=?", (key,)).fetchone())


class DrillHandler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(30)

    def dispatch(self):
        try:
            self.require_local_request()
            try:
                path = urlsplit(self.path).path
            except ValueError:
                raise RequestError(400, "Invalid path")
            if self.command in ("GET", "HEAD"):
                self.read_route(path)
            elif self.command == "POST" and path == "/api/attempts":
                self.create_attempt()
            else:
                match = re.fullmatch(r"/api/attempts/([0-9a-fA-F-]{36})/(clip|assessment)", path)
                if self.command != "PUT" or not match:
                    raise RequestError(404, "Route not found")
                key = attempt_id(match[1])
                if match[2] == "clip":
                    self.upload(key)
                else:
                    self.assess(key)
        except RequestError as error:
            self.json_response(error.code, {"error": str(error)})
        except TimeoutError:
            self.close_connection = True
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (OSError, sqlite3.Error):
            self.log_error("Local storage or connection unavailable")
            self.json_response(500, {"error": "Local storage or connection unavailable"})

    do_GET = do_HEAD = do_POST = do_PUT = dispatch

    def require_local_request(self):
        port = self.server.server_port
        allowed = {f"localhost:{port}", f"127.0.0.1:{port}"}
        if port == 80:
            allowed.update(("localhost", "127.0.0.1"))
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1 or hosts[0].lower() not in allowed:
            raise RequestError(403, "Local host required")
        origins = self.headers.get_all("Origin", [])
        if origins and origins != ["http://" + hosts[0]]:
            raise RequestError(403, "Same origin required")
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            raise RequestError(403, "Same origin required")

    def send_bytes(self, status, content, media, extra=()):
        self.send_response(status)
        self.send_header("Content-Type", media)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def json_response(self, status, result):
        self.send_bytes(status, json.dumps(result).encode(), "application/json; charset=utf-8")

    def length(self, limit):
        if self.headers.get("Transfer-Encoding"):
            raise RequestError(400, "Chunked uploads are not supported")
        lengths = self.headers.get_all("Content-Length", [])
        if not lengths:
            raise RequestError(411, "Content-Length required")
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,19}", lengths[0]):
            raise RequestError(400, "Invalid Content-Length")
        size = int(lengths[0])
        if size > limit:
            raise RequestError(413, "Body too large")
        return size

    def read_json(self):
        if self.headers.get_content_type() != "application/json":
            raise RequestError(415, "Expected application/json")
        size = self.length(16 * 1024)
        body = self.rfile.read(size)
        try:
            if len(body) != size:
                raise ValueError
            return json.loads(body.decode("utf-8"))
        except (ValueError, RecursionError):
            raise RequestError(400, "Invalid JSON")

    def read_route(self, path):
        name = "index.html" if path == "/" else path[1:]
        if name in ASSETS and path.startswith("/"):
            asset = WEB / name
            if not asset.is_file():
                raise RequestError(404, "Asset not available")
            self.send_bytes(200, asset.read_bytes(), ASSETS[name])
            return
        if path in ("/api/attempts", "/api/results.csv"):
            with closing(self.server.connect()) as db:
                rows = [self.server.present(r) for r in db.execute(
                    "SELECT * FROM attempts ORDER BY created_at DESC, rowid DESC"
                )]
            if path.endswith(".csv"):
                self.export(rows)
            else:
                self.json_response(200, rows)
            return
        match = re.fullmatch(r"/api/attempts/([0-9a-fA-F-]{36})/clip", path)
        if match:
            self.serve_clip(attempt_id(match[1]))
            return
        raise RequestError(404, "Route not found")

    def create_attempt(self):
        values = self.read_json()
        payload = canonical_attempt(values)
        key = values["id"]
        now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        with closing(self.server.connect()) as db, db:
            inserted = db.execute(
                "INSERT INTO attempts(id,created_at,payload) VALUES(?,?,?) ON CONFLICT(id) DO NOTHING",
                (key, now, payload),
            ).rowcount
            row = db.execute("SELECT * FROM attempts WHERE id=?", (key,)).fetchone()
            if row["payload"] != payload:
                raise RequestError(409, "Attempt ID already has different data")
            result = self.server.present(row)
        self.json_response(201 if inserted else 200, result)

    def assess(self, key):
        values = self.read_json()
        check_fields(values, ASSESSMENT_FIELDS)
        check_choice(values, "check", ("complete", "missed", "unknown"))
        check_choice(values, "condition", ("sound", "faulty", "unknown"))
        check_choice(values, "visibility", ("clear", "obscured", "no-video"))
        with closing(self.server.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            previous = self.server.get_attempt(db, key)
            if not previous["has_clip"] and values["visibility"] != "no-video":
                raise RequestError(400, "An attempt without a clip has no video to assess")
            db.execute("UPDATE attempts SET assessment=? WHERE id=?", (json.dumps(values), key))
            result = self.server.get_attempt(db, key)
        self.json_response(200, result)

    def upload(self, key):
        media = self.headers.get_content_type()
        if media not in CLIP_TYPES:
            raise RequestError(415, "Expected a WebM or MP4 video")
        size = self.length(MAX_CLIP)
        with closing(self.server.connect()) as db:
            self.server.get_attempt(db, key)
        with tempfile.NamedTemporaryFile(dir=self.server.clips, prefix=".upload-") as temp:
            checksum = hashlib.sha256()
            remaining = size
            prefix = b""
            while remaining:
                chunk = self.rfile.read(min(CHUNK, remaining))
                if not chunk:
                    raise RequestError(400, "Incomplete video")
                if not prefix:
                    prefix = chunk[:12]
                temp.write(chunk)
                checksum.update(chunk)
                remaining -= len(chunk)
            valid = prefix.startswith(b"\x1aE\xdf\xa3") if media == "video/webm" else prefix[4:8] == b"ftyp"
            if not valid:
                raise RequestError(400, "Unrecognized video container")
            temp.flush()
            os.fsync(temp.fileno())
            # Serialize the two container choices and publish only the complete file.
            with closing(self.server.connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                existing, old_media = self.server.clip_for(key)
                if existing is None:
                    os.link(temp.name, self.server.clips / (key + CLIP_TYPES[media]))
                elif old_media != media or existing.stat().st_size != size or digest_file(existing) != checksum.digest():
                    raise RequestError(409, "Attempt already has a different recording")
                result = self.server.get_attempt(db, key)
        self.json_response(200, result)

    def serve_clip(self, key):
        path, media = self.server.clip_for(key)
        if path is None:
            raise RequestError(404, "Recording not available")
        with path.open("rb") as clip:
            size = os.fstat(clip.fileno()).st_size
            start, end = 0, size - 1
            requested = self.headers.get("Range")
            if requested is not None:
                match = re.fullmatch(r"bytes=(\d{0,19})-(\d{0,19})", requested)
                if match and (match[1] or match[2]):
                    if match[1]:
                        start = int(match[1])
                        end = min(end, int(match[2])) if match[2] else end
                    else:
                        start = max(0, size - int(match[2]))
                else:
                    start = size
                if start > end:
                    self.send_bytes(416, b"", media, [("Content-Range", f"bytes */{size}")])
                    return
            self.send_response(206 if requested is not None else 200)
            self.send_header("Content-Type", media)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if requested is not None:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if self.command == "HEAD":
                return
            clip.seek(start)
            remaining = end - start + 1
            while remaining:
                chunk = clip.read(min(remaining, CHUNK))
                if not chunk:
                    return
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def export(self, rows):
        fields = ["id", "created_at", *ATTEMPT_FIELDS[1:], "has_clip", *ASSESSMENT_FIELDS,
                  "assessed", "check_known", "condition_known"]
        output = io.StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        for result in rows:
            score = result.pop("assessment")
            result["assessed"] = int(score is not None)
            if score:
                result.update(score)
            result["check_known"] = int(bool(score and score["check"] != "unknown"))
            result["condition_known"] = int(bool(score and score["condition"] != "unknown"))
            result["has_clip"] = int(result["has_clip"])
            # Escape spreadsheet formula prefixes only in free-text CSV cells.
            for key in ("item_id", "participant", "prompt"):
                value = result[key]
                if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\n")):
                    result[key] = "'" + value
            writer.writerow(result)
        self.send_bytes(200, output.getvalue().encode("utf-8"), "text/csv; charset=utf-8",
                        [("Content-Disposition", 'attachment; filename="gig-results.csv"')])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data-dir", type=Path, default=Path(__file__).resolve().parent / "data")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    with DrillServer(("127.0.0.1", args.port), args.data_dir) as server:
        print(f"GIG drill: http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
