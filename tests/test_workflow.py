"""Exercise the drill's HTTP API with disposable records, video and real SQLite storage."""

import base64
from concurrent.futures import ThreadPoolExecutor
import csv
from http.client import HTTPConnection
import io
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
# A 16 x 16 blue VP8 frame in a WebM container, generated with ffmpeg.
WEBM = base64.b64decode(
    "GkXfo59ChoEBQveBAULygQRC84EIQoKEd2VibUKHgQJChYECGFOAZwH/////////EU2bdKtN"
    "u4tTq4QVSalmU6yBoU27i1OrhBZUrmtTrIG7TbuMU6uEElTDZ1OsggEI7AEAAAAAAABoAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAVSalmlSrX"
    "sYMPQkBNgIRMYXZmV0GETGF2ZhZUrmvIrgEAAAAAAAA/14EBc8WIAAAAAAAAAAGcgQAitZyD"
    "dW5kiIEAhoVWX1ZQOIOBASPjg4Q7msoA4JCwgRC6gRCagQJVsIRVuYEBElTDZ6xzc6ljwItj"
    "xYgAAAAAAAAAAWfImEWjh0VOQ09ERVJEh4tMYXZjIGxpYnZweB9DtnXC54EAo72BAACAsAIA"
    "nQEqEAAQAABHCIWFiJmEiAICAnWqA/gCDP37AP7/TRL//Eqn8SqfxKp/8Sqf/Rh/DD+GH94Q"
)
ASSESSMENT = {"check": "complete", "condition": "faulty", "visibility": "clear"}


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.data_dir = Path(directory.name)
        self.process = None
        self.addCleanup(self.stop)
        self.start()

    def start(self):
        with socket.socket() as available:
            available.bind(("127.0.0.1", 0))
            self.port = available.getsockname()[1]
        log = self.data_dir / "test-server.log"
        with log.open("ab") as output:
            self.process = subprocess.Popen(
                [sys.executable, str(ROOT / "app.py"), "--port", str(self.port),
                 "--data-dir", str(self.data_dir)],
                cwd=ROOT, stdout=output, stderr=subprocess.STDOUT,
            )
        deadline = time.monotonic() + 8
        while self.process.poll() is None and time.monotonic() < deadline:
            try:
                if self.request("GET", "/api/attempts")[0] == 200:
                    return
            except OSError:
                pass
            time.sleep(0.03)
        self.fail(f"Drill server did not start: {log.read_text()}")

    def stop(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)

    def request(self, method, path, body=None, content_type=None):
        if isinstance(body, dict):
            body = json.dumps(body).encode()
            content_type = "application/json"
        headers = {"Content-Type": content_type} if content_type else {}
        connection = HTTPConnection("127.0.0.1", self.port, timeout=8)
        try:
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            return response.status, response.headers, response.read()
        finally:
            connection.close()

    def attempt(self, **changes):
        return {
            "id": str(uuid4()), "participant": "P01", "item_id": "TRAIN-01",
            "mode": "glasses", "phase": "practice", "prompt": "Check the training unit.",
            "duration_ms": 4200, "declaration": "hold", **changes,
        }

    def create(self, attempt):
        status, _, body = self.request("POST", "/api/attempts", attempt)
        self.assertEqual(status, 201, body)
        return f"/api/attempts/{attempt['id']}"

    def attempts(self):
        status, _, body = self.request("GET", "/api/attempts")
        self.assertEqual(status, 200, body)
        return json.loads(body)

    def results(self):
        status, _, body = self.request("GET", "/api/results.csv")
        self.assertEqual(status, 200, body)
        return list(csv.DictReader(io.StringIO(body.decode("utf-8-sig"))))

    def test_clip_assessment_export_and_restart(self):
        attempt = self.attempt(prompt='Check, then say "hold".')
        base = self.create(attempt)
        self.assertEqual(self.request("GET", base + "/clip")[0], 404)
        self.assertIsNone(self.attempts()[0]["assessment"])
        for _ in range(2):
            status, _, body = self.request("PUT", base + "/clip", WEBM, "video/webm")
            self.assertEqual(status, 200, body)
            status, _, body = self.request("PUT", base + "/assessment", ASSESSMENT)
            self.assertEqual(status, 200, body)
        self.stop()
        self.start()
        rows = self.attempts()
        self.assertEqual(len(rows), 1)
        for name, value in attempt.items():
            self.assertEqual(rows[0][name], value)
        self.assertTrue(rows[0]["has_clip"])
        self.assertEqual(rows[0]["assessment"], ASSESSMENT)
        status, headers, clip = self.request("GET", base + "/clip")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get_content_type(), "video/webm")
        self.assertEqual(clip, WEBM)
        exported, = self.results()
        for name in ("id", "mode", "phase", "participant", "prompt", "declaration"):
            self.assertEqual(exported[name], attempt[name])
        for name, value in ASSESSMENT.items():
            self.assertEqual(exported[name], value)

    def test_invalid_writes_preserve_state(self):
        for change in ({"mode": "watch"}, {"phase": "live"}, {"duration_ms": -8},
                       {"id": "invalid"}, {"declaration": "passed"}):
            with self.subTest(change=change):
                status, _, _ = self.request("POST", "/api/attempts", self.attempt(**change))
                self.assertTrue(400 <= status < 500, status)
        self.assertEqual(self.attempts(), [])
        base = self.create(self.attempt())
        self.assertEqual(self.request("PUT", base + "/clip", WEBM, "video/webm")[0], 200)
        self.assertEqual(self.request("PUT", base + "/assessment", ASSESSMENT)[0], 200)
        for path, body, content_type in (
            ("/clip", b"not a playable clip", "video/webm"),
            ("/clip", WEBM, "text/plain"),
            ("/assessment", {**ASSESSMENT, "check": "perfect"}, None),
        ):
            with self.subTest(path=path, content_type=content_type):
                status = self.request("PUT", base + path, body, content_type)[0]
                self.assertTrue(400 <= status < 500, status)
        self.assertEqual(self.attempts()[0]["assessment"], ASSESSMENT)
        self.assertEqual(self.request("GET", base + "/clip")[2], WEBM)

    def test_retest_and_missing_evidence_integrity(self):
        for attempt in (self.attempt(phase="retest"), self.attempt(prompt=" ")):
            status, _, _ = self.request("POST", "/api/attempts", attempt)
            self.assertEqual(status, 400)
        base = self.create(self.attempt(phase="retest", prompt=""))
        self.assertEqual(self.request("PUT", base + "/assessment", ASSESSMENT)[0], 400)
        self.assertIsNone(self.attempts()[0]["assessment"])
        observed = {**ASSESSMENT, "visibility": "no-video"}
        self.assertEqual(self.request("PUT", base + "/assessment", observed)[0], 200)

    def test_concurrent_retries_preserve_unique_attempts(self):
        originals = [self.attempt() for _ in range(4)]
        with ThreadPoolExecutor(max_workers=4) as executor:
            statuses = list(executor.map(
                lambda attempt: self.request("POST", "/api/attempts", attempt)[0],
                originals * 2,
            ))
        self.assertEqual(sorted(statuses), [200] * 4 + [201] * 4)
        expected_ids = sorted(a["id"] for a in originals)
        self.assertEqual(sorted(a["id"] for a in self.attempts()), expected_ids)
        self.assertEqual(sorted(a["id"] for a in self.results()), expected_ids)
        status = self.request("POST", "/api/attempts", {**originals[0], "declaration": "ready"})[0]
        self.assertEqual(status, 409)
        self.assertTrue(all(a["declaration"] == "hold" for a in self.attempts()))

    def test_paper_and_phone_unaided_trials_allow_unknown_evidence(self):
        assessment = {"check": "unknown", "condition": "unknown", "visibility": "no-video"}
        for mode in ("paper", "phone"):
            base = self.create(self.attempt(mode=mode, phase="retest", prompt="", declaration="uncertain"))
            self.assertEqual(self.request("PUT", base + "/assessment", assessment)[0], 200)
        self.assertEqual(len(self.results()), 2)
        for row in self.results():
            self.assertEqual((row["prompt"], row["check"], row["condition"]), ("", "unknown", "unknown"))
            self.assertEqual(row["visibility"], "no-video")

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is needed only to generate the optional MP4 fixture")
    def test_mp4_clip_from_phone(self):
        mp4 = self.data_dir / "phone.mp4"
        subprocess.run(
            ["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i",
             "color=c=blue:s=16x16:r=1", "-frames:v", "1", "-c:v", "mpeg4", str(mp4)],
            check=True, timeout=10,
        )
        base = self.create(self.attempt(mode="phone"))
        clip = mp4.read_bytes()
        status, _, body = self.request("PUT", base + "/clip", clip, "video/mp4")
        self.assertEqual(status, 200, body)
        status, headers, downloaded = self.request("GET", base + "/clip")
        self.assertEqual((status, headers.get_content_type(), downloaded), (200, "video/mp4", clip))


if __name__ == "__main__":
    unittest.main()
