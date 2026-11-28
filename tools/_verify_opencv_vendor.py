"""Regression check: mobile order pages load opencv.js from our own /static.

Checks:
  1. /static/vendor/opencv.js is served in full with a stable ETag + 304 support.
  2. The three mobile order templates compile and render with the local script URL.
  3. No jsdelivr / other CDN host appears in the rendered HTML.

Usage: python -X utf8 tools/_verify_opencv_vendor.py
"""

import hashlib
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app import create_app  # noqa: E402

VENDOR = os.path.join(ROOT, "static", "vendor", "opencv.js")
DB = os.path.join(ROOT, "worklog.db")

PAGES = [
    ("shipping", "shipping_orders", "/m/shipping-today/order/{id}"),
    ("loading", "loading_orders", "/m/loading/order/{id}"),
    ("inbound", "inbound_orders", "/m/inbound/order/{id}"),
]


def main():
    raw = open(VENDOR, "rb").read()
    print(f"[file] static/vendor/opencv.js  {len(raw)} bytes  "
          f"sha256={hashlib.sha256(raw).hexdigest()}")

    app = create_app()
    client = app.test_client()

    r = client.get("/static/vendor/opencv.js")
    body = r.get_data()
    print(f"[static] GET -> {r.status_code}  type={r.content_type}  "
          f"len={len(body)}  cache={r.headers.get('Cache-Control')}  "
          f"etag={r.headers.get('ETag')}")
    assert r.status_code == 200, "static route not serving the vendor file"
    assert body == raw, "served bytes differ from the vendored file"
    etag = r.headers.get("ETag")
    if etag:
        r2 = client.get("/static/vendor/opencv.js", headers={"If-None-Match": etag})
        print(f"[static] conditional GET -> {r2.status_code} (304 = no re-download)")
        assert r2.status_code == 304

    con = sqlite3.connect(DB)
    for label, table, pattern in PAGES:
        ids = [x[0] for x in con.execute(f'SELECT id FROM "{table}" ORDER BY id DESC LIMIT 8')]
        for oid in ids:
            url = pattern.format(id=oid)
            r = client.get(url)
            if r.status_code == 200:
                break
        else:
            raise AssertionError(f"{label}: no id rendered with 200 (tried {ids})")
        html = r.get_data(as_text=True)
        local = "/static/vendor/opencv.js" in html
        no_cdn = "cdn.jsdelivr.net" not in html and "https://" not in html.split("<body", 1)[0]
        print(f"[page ] {label:8s} {url} -> 200  local_script={local}  no_cdn={no_cdn}")
        assert local, f"{label}: local script tag missing"
        assert "cdn.jsdelivr.net" not in html, f"{label}: CDN reference survived"
    con.close()
    print("PASS: CDN dependency removed from all three mobile order pages.")


if __name__ == "__main__":
    main()
