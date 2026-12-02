"""The live camera scanner (src/components/barcode_scanner) in a real browser, with a fake camera.

Headless Chrome plays a generated video as the camera (--use-file-for-fake-video-capture) and opens
tests/live_scanner/host.html, which plays Streamlit's part around the component. We check that the component reads
the barcode by itself and sends it with Streamlit's component protocol, that "Scan another" sends a second read, and
that a video without a barcode sends nothing.

Needs Google Chrome (or CHROME_BIN), Node 22+ and Pillow; skipped where one is missing (the fast CI job, most
laptops). Marked slow: about 20 seconds.
"""
import functools
import http.server
import json
import os
import shutil
import subprocess
import threading
from pathlib import Path

import numpy as np
import pytest

pytestmark = pytest.mark.slow

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "src" / "components" / "barcode_scanner"
HERE = Path(__file__).resolve().parent / "live_scanner"
CHROME = os.environ.get("CHROME_BIN") or shutil.which("google-chrome") or shutil.which("chromium")


def y4m(path, frames, w=640, h=480, fps=15):
    """Write greyscale PIL images as a Y4M video, the format Chrome's fake camera plays."""
    with open(path, "wb") as f:
        f.write(f"YUV4MPEG2 W{w} H{h} F{fps}:1 Ip A1:1 C420jpeg\n".encode())
        chroma = np.full((h // 2) * (w // 2) * 2, 128, np.uint8).tobytes()
        for frame in frames:
            f.write(b"FRAME\n")
            f.write(np.asarray(frame.convert("L").resize((w, h)), dtype=np.uint8).tobytes())
            f.write(chroma)


def scene(code, background=110, module=3, dx=0, angle=0.0, blur=1.0):
    """A barcode label held in front of the camera: on a background, a little tilted and blurred."""
    from PIL import Image, ImageFilter

    from barcode_images import draw

    img = Image.new("L", (640, 480), background)
    if code:
        label = draw(code, module=module).rotate(angle, expand=True, fillcolor=255)
        img.paste(label, (320 - label.width // 2 + dx, 240 - label.height // 2))
    return img.filter(ImageFilter.GaussianBlur(blur))


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    if not CHROME or not shutil.which("node"):
        pytest.skip("needs Google Chrome and Node")
    pytest.importorskip("PIL")
    root = tmp_path_factory.mktemp("live")
    shutil.copytree(COMPONENT, root / "component")
    shutil.copy(HERE / "host.html", root / "host.html")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    handler.log_message = lambda *args: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield root, f"http://127.0.0.1:{server.server_address[1]}/host.html"
    server.shutdown()


def run(site, name, frames, wait_ms, click_again=False):
    root, url = site
    video = root / f"{name}.y4m"
    y4m(video, frames)
    args = ["node", str(HERE / "driver.mjs"), str(video), url, str(wait_ms)] + (["again"] if click_again else [])
    done = subprocess.run(args, capture_output=True, text=True, timeout=wait_ms / 1000 + 60,
                          env={**os.environ, "CHROME_BIN": CHROME})
    if done.returncode == 77:
        pytest.skip("needs Node 22+ (WebSocket)")
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_reads_a_moving_tilted_barcode_by_itself(site):
    frames = [scene(None)] * 15 + [scene("3017620422003", dx=int(6 * np.sin(i / 3)), angle=2 * np.sin(i / 5))
                                   for i in range(90)]
    out = run(site, "moving", frames, 20000)
    assert out["types"][0] == "streamlit:componentReady"
    assert [v["code"] for v in out["values"]] == ["3017620422003"]
    assert out["values"][0]["dataType"] == "json" and out["values"][0]["format"] == "ean_13"
    assert out["status"].startswith("Read 3017620422003")
    assert out["checks"] == [True, False, True, "042100005264"]  # check digits and UPC-E in the browser code


def test_reads_on_a_dark_background_and_scans_again(site):
    frames = [scene("5000159484695", background=35, dx=int(8 * np.sin(i / 4)), angle=4 * np.sin(i / 6), blur=1.3)
              for i in range(75)]
    out = run(site, "dark", frames, 20000, click_again=True)
    assert [v["code"] for v in out["values"]] == ["5000159484695", "5000159484695"]
    assert out["values"][0]["at"] < out["values"][1]["at"]  # a new read, so the app treats it as new


def test_reads_a_small_ean8(site):
    frames = [scene("96385074", background=150, module=2, dx=int(5 * np.sin(i / 4)), angle=-3, blur=0.9)
              for i in range(75)]
    out = run(site, "ean8", frames, 20000)
    assert [v["code"] for v in out["values"]] == ["96385074"]


def test_sends_nothing_without_a_barcode(site):
    out = run(site, "empty", [scene(None)] * 45, 6000)
    assert out["values"] == []
    assert "Point the camera" in out["status"]
