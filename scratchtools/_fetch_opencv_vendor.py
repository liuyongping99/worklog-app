"""One-off: vendor opencv.js into static/vendor/ and cut the CDN dependency.

Evidence for the version choice:
  templates/mobile/*.html pinned "@techstark/opencv-js@4.10.0", but that exact
  version does not exist on npm / jsdelivr (404). The closest published build is
  4.10.0-release.1. Verify with:
    https://registry.npmjs.org/@techstark%2Fopencv-js
    https://data.jsdelivr.com/v1/package/npm/@techstark/opencv-js

Integrity: the bytes are fetched from jsdelivr, then cross-checked against
dist/opencv.js inside the npm tarball whose sha512 is pinned by the registry's
dist.integrity field. The file is written only if both hashes match.

Usage: python -X utf8 tools/_fetch_opencv_vendor.py
"""

import base64
import hashlib
import io
import json
import os
import tarfile
import urllib.request

VERSION = "4.10.0-release.1"
PKG = "@techstark/opencv-js"
REGISTRY = "https://registry.npmjs.org/@techstark%2Fopencv-js"
CDN = f"https://cdn.jsdelivr.net/npm/{PKG}@{VERSION}/dist/opencv.js"
DEST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "static", "vendor", "opencv.js")
UA = {"User-Agent": "Mozilla/5.0 (worklog-app vendor fetch)"}


def fetch(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
        return r.read()


def main():
    meta = json.loads(fetch(REGISTRY))
    version = meta["versions"][VERSION]
    integrity = version["dist"]["integrity"]
    algo, expected_b64 = integrity.split("-", 1)
    assert algo == "sha512", integrity
    expected = base64.b64decode(expected_b64)

    print(f"[1/4] registry: {VERSION} tarball={version['dist']['tarball']}")
    tarball = fetch(version["dist"]["tarball"])
    digest = hashlib.new(algo, tarball).digest()
    assert digest == expected, "npm tarball integrity mismatch"
    print(f"      tarball {len(tarball)} bytes, sha512 OK ({integrity})")

    with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:gz") as tf:
        member = tf.getmember("package/dist/opencv.js")
        print(f"      package/dist/opencv.js in tarball: {member.size} bytes")
        from_tar = tf.extractfile(member).read()

    print(f"[2/4] jsdelivr: {CDN}")
    from_cdn = fetch(CDN)
    print(f"      {len(from_cdn)} bytes")

    a = hashlib.sha256(from_tar).hexdigest()
    b = hashlib.sha256(from_cdn).hexdigest()
    assert a == b, f"source mismatch: npm={a} cdn={b}"
    print(f"[3/4] cross-check OK  sha256={a}")

    # Single-file build guard: the Emscripten payload must be embedded, otherwise
    # a sibling .wasm / .data file would also need vendoring.
    low = from_cdn.lower()
    embedded = b"data:application/octet-stream;base64," in low
    external_wasm = b".wasm" in low
    print(f"      embedded wasm payload: {embedded}; references a sibling .wasm: {external_wasm}")
    assert embedded, "expected an embedded wasm payload; inspect the build before vendoring"

    os.makedirs(os.path.dirname(DEST), exist_ok=True)
    with open(DEST, "wb") as f:
        f.write(from_cdn)
    print(f"[4/4] wrote {DEST} ({len(from_cdn)} bytes, "
          f"{len(from_cdn) / 1024 / 1024:.2f} MiB)")


if __name__ == "__main__":
    main()
