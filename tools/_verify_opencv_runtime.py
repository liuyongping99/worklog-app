# -*- coding: utf-8 -*-
"""Headless-Edge runtime check for the vendored static/vendor/opencv.js.

Why this exists: the old CDN URL pinned a version that does not exist (404), so
`cv` was never defined and mobile_blur.js always took the "放行" fallback. After
vendoring, this proves the wasm actually initializes in a browser and that the
Laplacian-variance computation works.

2026-11-26 follow-up: static/js/mobile_blur.js was fixed to use the 3-arg
meanStdDev(src, mean, stddev) form, release every Mat in a finally block, and
wait up to 3s for cv.Mat before falling back. The end-to-end gate is covered by
tests/test_mobile_shipping_blur_client.py (real Edge + local files).

Usage: python -X utf8 tools/_verify_opencv_runtime.py
"""

import json
import os
import sys
import tempfile

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENDOR_URL = "file:///" + os.path.join(ROOT, "static", "vendor", "opencv.js").replace("\\", "/")
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"

PAGE = """<!doctype html><meta charset="utf-8"><title>opencv runtime check</title>
<canvas id="c" width="80" height="80"></canvas>
<script src="__VENDOR__"></script>
"""

PROBE = """() => {
  const canvas = document.getElementById('c');
  const ctx = canvas.getContext('2d');
  function variance(blur) {
    ctx.clearRect(0, 0, 80, 80);
    ctx.filter = blur ? 'blur(3px)' : 'none';
    ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, 80, 80);
    ctx.fillStyle = '#000';
    for (let y = 0; y < 80; y += 8) ctx.fillRect(0, y, 80, 4);
    ctx.filter = 'none';
    try {
      const src = cv.imread(canvas);
      const gray = new cv.Mat();
      cv.cvtColor(src, gray, cv.COLOR_RGBA2GRAY);
      const lap = new cv.Mat();
      cv.Laplacian(gray, lap, cv.CV_64F);
      // 4.10.0 build: meanStdDev(src, mean, stddev) writes into output Mats.
      // The old one-arg form used by mobile_blur.js throws BindingError.
      const mean = new cv.Mat();
      const stddev = new cv.Mat();
      cv.meanStdDev(lap, mean, stddev);
      const v = stddev.data64F[0] ** 2;
      src.delete(); gray.delete(); lap.delete(); mean.delete(); stddev.delete();
      return v;
    } catch (e) {
      return {error: String(e), stack: (e && e.stack) ? String(e.stack).slice(0, 300) : ''};
    }
  }
  return {sharp: variance(false), blurred: variance(true), cv64f: cv.CV_64F};
}"""


def main():
    hp = os.path.join(tempfile.gettempdir(), "opencv_vendor_runtime.html")
    with open(hp, "w", encoding="utf-8") as f:
        f.write(PAGE.replace("__VENDOR__", VENDOR_URL))

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=EDGE, headless=True, args=["--no-sandbox"])
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto("file:///" + hp.replace("\\", "/"), wait_until="load", timeout=120000)
        print("[load] typeof cv =", page.evaluate("typeof cv"))
        page.wait_for_function("typeof cv !== 'undefined' && cv && typeof cv.Mat === 'function'",
                               timeout=90000)
        print("[ready] cv.Mat is a function -> wasm runtime initialized")
        result = page.evaluate(PROBE)
        print("[probe]", json.dumps(result, ensure_ascii=False)[:800])
        assert isinstance(result["sharp"], (int, float)) and isinstance(result["blurred"], (int, float)), \
            "Laplacian path threw inside cv; mobile_blur.js would silently fall back"
        print("[gate ] mobile_blur.js threshold=80 -> sharp would pass=%s, blurred would pass=%s"
              % (result["sharp"] >= 80, result["blurred"] >= 80))
        assert result["sharp"] > result["blurred"], "blur variance should be lower than sharp"
        assert not errors, "page errors: %r" % errors
        browser.close()
    print("PASS: vendored opencv.js is functional offline (file://, no network).")


if __name__ == "__main__":
    main()
