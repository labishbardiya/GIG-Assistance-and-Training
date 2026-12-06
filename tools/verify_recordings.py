"""Exercise the recording UI in Chrome with synthetic inputs and a disposable database."""

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from playwright.sync_api import sync_playwright

from measure_clip import measure

ROOT = Path(__file__).resolve().parents[1]


def records(url):
    with urlopen(f"{url}/api/attempts", timeout=5) as response:
        return json.load(response)


def record(page, url, item, arm, ribbon=False):
    page.goto(url)
    page.locator("#unit").fill(item)
    page.locator("#participant").fill("synthetic")
    page.locator("#confirmed").check()
    page.locator(f'input[name=mode][value="{arm}"]').check()
    page.locator("#approved").check()
    if ribbon:
        page.locator("#source").select_option(label="Pi ribbon camera (CSI)")
    page.locator("#preview-btn").click()
    page.wait_for_function("document.querySelector('#preview').readyState >= 2")
    page.locator("#start").click()
    page.locator("#stop").wait_for(state="visible")
    page.wait_for_timeout(1500)  # Give the real MediaRecorder time to encode the fixture.
    page.locator("#stop").click()
    page.locator("#declaration").select_option("hold")


def verify_clip(url, row, directory):
    with urlopen(f"{url}/api/attempts/{row['id']}/clip", timeout=5) as response:
        clip = directory / f"{row['item_id']}.webm"
        clip.write_bytes(response.read())
    info = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "json", str(clip)
    ])
    assert {stream["codec_type"] for stream in json.loads(info)["streams"]} == {"audio", "video"}
    subprocess.run([
        "ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(clip),
        "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"
    ], check=True)
    assert measure(clip)["average_recorded_fps"] > 0


def exercise(browser, url, directory):
    context = browser.new_context(permissions=["camera", "microphone"])
    page = context.new_page()
    picture = subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=640x480",
        "-frames:v", "1", "-c:v", "mjpeg", "-f", "image2pipe", "-"
    ])
    # Stub only the bridge frame response. Browser canvas, microphone and encoder stay live.
    page.route("http://127.0.0.1:8766/frame.jpg", lambda route: route.fulfill(
        content_type="image/jpeg", headers={"Access-Control-Allow-Origin": url}, body=picture
    ))
    for item, arm in [("head", "glasses"), ("phone", "phone"), ("ribbon", "glasses")]:
        record(page, url, item, arm, ribbon=item == "ribbon")
        page.locator("#save").click()
        page.get_by_text(f"Attempt saved for {item}.", exact=True).wait_for()
        row, = [row for row in records(url) if row["item_id"] == item]
        verify_clip(url, row, directory)
        print(f"PASS {item}: saved clip decodes with video and audio", flush=True)

    record(page, url, "retry", "glasses")
    page.route("**/clip", lambda route: route.abort() if route.request.method == "PUT" else route.continue_())
    page.locator("#save").click()
    page.get_by_text("Retry save", exact=True).wait_for()
    original, = [row for row in records(url) if row["item_id"] == "retry"]
    assert not original["has_clip"]
    page.reload()
    button = page.get_by_text("Retry save", exact=True)
    button.wait_for()
    page.unroute("**/clip")
    button.click()
    page.get_by_text("Attempt saved for retry.", exact=True).wait_for()
    restored, = [row for row in records(url) if row["item_id"] == "retry"]
    assert restored["id"] == original["id"] and restored["has_clip"]
    verify_clip(url, restored, directory)
    print("PASS interrupted upload: same record, one decodable clip after reload and retry")
    context.close()


def main():
    with TemporaryDirectory(prefix="gig-recordings-") as temp, sync_playwright() as playwright:
        directory = Path(temp)
        with subprocess.Popen(
            [sys.executable, "-u", str(ROOT / "app.py"), "--port", "0", "--data-dir", temp],
            stdout=subprocess.PIPE, text=True,
        ) as server:
            try:
                startup = server.stdout.readline().strip()
                if not startup.startswith("GIG drill: http://127.0.0.1:"):
                    raise RuntimeError(f"Unexpected startup message: {startup!r}")
                url = startup.split(" ", 2)[2].rstrip("/")
                browser = playwright.chromium.launch(channel="chrome", args=[
                    "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
                    "--autoplay-policy=no-user-gesture-required"
                ])
                try:
                    exercise(browser, url, directory)
                finally:
                    browser.close()
            finally:
                server.terminate()


if __name__ == "__main__":
    main()
