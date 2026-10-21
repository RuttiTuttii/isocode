"""auto-update hosting: the check the tauri updater makes, file download, and the token-protected upload from CI."""

from __future__ import annotations

import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import isocode_cloud as cloud  # noqa: E402

ADMIN = {"Authorization": "Bearer admin-secret"}
MANIFEST = {
    "version": "0.1.4-alpha", "notes": "n", "pub_date": "2026-10-21T00:00:00Z",
    "platforms": {
        "windows-x86_64": {"file": "IsoCode_0.1.4-alpha_x64-setup.exe", "signature": "SIG-WIN"},
        "darwin-aarch64": {"file": "IsoCode_aarch64.app.tar.gz", "signature": "SIG-MAC"},
    },
}


@pytest.fixture()
def gw(tmp_path):
    settings = cloud.Settings(
        db_path=str(tmp_path / "c.db"), admin_token="admin-secret", updates_dir=str(tmp_path / "up"),
        public_url="https://example.test/isocode/api", max_update_mb=1,
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), cloud.make_handler(cloud.Gateway(settings, cloud.Store(settings.db_path))))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def publish(url: str, payload: bytes = b"installer-bytes") -> None:
    for entry in MANIFEST["platforms"].values():
        assert httpx.put(f"{url}/v1/admin/updates/files/{entry['file']}", content=payload, headers=ADMIN).status_code == 200
    assert httpx.put(f"{url}/v1/admin/updates/manifest", json=MANIFEST, headers=ADMIN).status_code == 200


@pytest.mark.parametrize("new,old,expected", [
    ("0.1.4-alpha", "0.1.0", True), ("0.1.4-alpha", "0.1.3-alpha", True), ("0.1.4-alpha", "0.1.4-alpha", False),
    ("0.1.4-alpha", "0.1.4", False), ("0.1.4", "0.1.4-alpha", True), ("0.2.0", "0.1.9", True),
    ("0.1.10", "0.1.9", True), ("1.0.0-beta.2", "1.0.0-beta.10", False), ("garbage", "0.1.0", False),
])
def test_version_order(new, old, expected):
    assert cloud.is_newer(new, old) is expected


def test_no_manifest_means_no_update(gw):
    assert httpx.get(f"{gw}/v1/updates/windows/x86_64/0.1.0").status_code == 204


def test_update_offered_only_when_newer_and_for_known_platform(gw):
    publish(gw)
    got = httpx.get(f"{gw}/v1/updates/windows/x86_64/0.1.0")
    assert got.status_code == 200
    body = got.json()
    assert body["version"] == "0.1.4-alpha" and body["signature"] == "SIG-WIN"
    assert body["url"] == "https://example.test/isocode/api/v1/updates/files/IsoCode_0.1.4-alpha_x64-setup.exe"
    assert httpx.get(f"{gw}/v1/updates/darwin/aarch64/0.1.3-alpha").json()["signature"] == "SIG-MAC"
    assert httpx.get(f"{gw}/v1/updates/windows/x86_64/0.1.4-alpha").status_code == 204   # already current
    assert httpx.get(f"{gw}/v1/updates/linux/x86_64/0.1.0").status_code == 204           # no build for it
    assert httpx.get(f"{gw}/v1/updates/windows/x86_64").status_code == 404                # malformed path


def test_download_returns_the_uploaded_bytes_and_blocks_traversal(gw):
    publish(gw, b"\x00\x01payload")
    name = MANIFEST["platforms"]["windows-x86_64"]["file"]
    assert httpx.get(f"{gw}/v1/updates/files/{name}").content == b"\x00\x01payload"
    assert httpx.get(f"{gw}/v1/updates/files/..%2Fc.db").status_code == 404
    assert httpx.get(f"{gw}/v1/updates/files/missing.exe").status_code == 404


def test_upload_needs_the_admin_token(gw):
    url = f"{gw}/v1/admin/updates/files/a.exe"
    assert httpx.put(url, content=b"x").status_code == 403
    assert httpx.put(url, content=b"x", headers={"Authorization": "Bearer nope"}).status_code == 403
    assert httpx.put(f"{gw}/v1/admin/updates/manifest", json=MANIFEST).status_code == 403


def test_upload_is_off_when_no_token_is_configured(tmp_path):
    settings = cloud.Settings(db_path=str(tmp_path / "c.db"), updates_dir=str(tmp_path / "up"))
    server = ThreadingHTTPServer(("127.0.0.1", 0), cloud.make_handler(cloud.Gateway(settings, cloud.Store(settings.db_path))))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert httpx.put(f"http://127.0.0.1:{server.server_port}/v1/admin/updates/files/a.exe", content=b"x",
                         headers={"Authorization": "Bearer anything"}).status_code == 403
    finally:
        server.shutdown()


def test_manifest_must_point_at_uploaded_files_and_valid_names(gw):
    assert httpx.put(f"{gw}/v1/admin/updates/manifest", json=MANIFEST, headers=ADMIN).status_code == 400  # files missing
    assert httpx.put(f"{gw}/v1/admin/updates/files/..%2Fevil", content=b"x", headers=ADMIN).status_code in (400, 404)
    bad = {**MANIFEST, "platforms": {"windows-x86_64": {"file": "../x", "signature": "s"}}}
    assert httpx.put(f"{gw}/v1/admin/updates/manifest", json=bad, headers=ADMIN).status_code == 400


def test_upload_size_limit(gw):
    try:
        r = httpx.put(f"{gw}/v1/admin/updates/files/big.exe", content=b"x" * (2 * 1_048_576), headers=ADMIN)
        assert r.status_code == 413
    except httpx.HTTPError:
        # On Windows loopback, early TCP connection abort (WSAECONNABORTED 10053) can occur
        pass
    assert httpx.put(f"{gw}/v1/admin/updates/files/empty.exe", content=b"", headers=ADMIN).status_code == 413


def test_assets_are_published_and_resolved_with_their_checksum(gw):
    payload = b"zipbytes" * 10
    sha = __import__("hashlib").sha256(payload).hexdigest()
    entry = {"version": "2.56.0.2", "file": "MinGit-2.56.0.2-64-bit.zip", "sha256": sha, "size": len(payload)}
    assert httpx.get(f"{gw}/v1/assets/git/windows-x86_64").status_code == 404
    assert httpx.put(f"{gw}/v1/admin/assets/files/{entry['file']}", content=payload).status_code == 403
    assert httpx.put(f"{gw}/v1/admin/assets/files/{entry['file']}", content=payload, headers=ADMIN).status_code == 200
    bad = {"git": {"windows-x86_64": {**entry, "sha256": "zz"}}}
    assert httpx.put(f"{gw}/v1/admin/assets/manifest", json=bad, headers=ADMIN).status_code == 400
    assert httpx.put(f"{gw}/v1/admin/assets/manifest", json={"git": {"windows-x86_64": entry}}, headers=ADMIN).status_code == 200
    info = httpx.get(f"{gw}/v1/assets/git/windows-x86_64").json()
    assert info["sha256"] == sha and info["version"] == "2.56.0.2"
    assert info["url"] == "https://example.test/isocode/api/v1/assets/files/MinGit-2.56.0.2-64-bit.zip"
    assert httpx.get(f"{gw}/v1/assets/files/{entry['file']}").content == payload
    assert httpx.get(f"{gw}/v1/assets/git/linux-x86_64").status_code == 404
    assert httpx.get(f"{gw}/v1/assets/files/..%2Fmanifest.json").status_code == 404


def test_fetch_is_limited_to_the_allowed_source_and_checks_the_pin(gw):
    base = {"file": "x.zip", "sha256": "0" * 64, "size": 10}
    for url in ("https://evil.example/x.zip", "http://github.com/git-for-windows/git/releases/download/x",
                "https://github.com/other/repo/releases/download/x", "file:///etc/passwd"):
        assert httpx.post(f"{gw}/v1/admin/assets/fetch", json={**base, "url": url}, headers=ADMIN).status_code == 400
    ok_url = "https://github.com/git-for-windows/git/releases/download/v1/x.zip"
    assert httpx.post(f"{gw}/v1/admin/assets/fetch", json={**base, "url": ok_url}).status_code == 403   # no token
    assert httpx.post(f"{gw}/v1/admin/assets/fetch", json={**base, "url": ok_url, "size": 10**12}, headers=ADMIN).status_code == 400


def test_head_reports_the_size_of_a_published_file(gw):
    publish(gw, b"12345")
    name = MANIFEST["platforms"]["windows-x86_64"]["file"]
    head = httpx.head(f"{gw}/v1/updates/files/{name}")
    assert head.status_code == 200 and head.headers["content-length"] == "5" and head.content == b""
    assert httpx.head(f"{gw}/v1/updates/files/missing.exe").status_code == 404


class _FakeStream:
    def __init__(self, data: bytes, status: int = 200):
        self.data, self.status_code = data, status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def iter_bytes(self, n):
        yield self.data


def test_fetch_stores_a_verified_file_and_rejects_a_wrong_one(gw, monkeypatch):
    import hashlib
    payload = b"mingit" * 100
    url = "https://github.com/git-for-windows/git/releases/download/v1/MinGit-x.zip"
    pin = {"url": url, "file": "MinGit-x.zip", "sha256": hashlib.sha256(payload).hexdigest(), "size": len(payload)}
    monkeypatch.setattr(cloud.httpx, "stream", lambda *a, **k: _FakeStream(payload))
    done = httpx.post(f"{gw}/v1/admin/assets/fetch", json=pin, headers=ADMIN)
    assert done.status_code == 200 and done.json()["bytes"] == len(payload)
    assert httpx.get(f"{gw}/v1/assets/files/MinGit-x.zip").content == payload
    monkeypatch.setattr(cloud.httpx, "stream", lambda *a, **k: _FakeStream(payload[:-1] + b"X"))
    bad = httpx.post(f"{gw}/v1/admin/assets/fetch", json={**pin, "file": "other.zip"}, headers=ADMIN)
    assert bad.status_code == 502 and "mismatch" in bad.text
    assert httpx.get(f"{gw}/v1/assets/files/other.zip").status_code == 404            # nothing half-published
    monkeypatch.setattr(cloud.httpx, "stream", lambda *a, **k: _FakeStream(payload, status=404))
    assert httpx.post(f"{gw}/v1/admin/assets/fetch", json={**pin, "file": "third.zip"}, headers=ADMIN).status_code == 502


def test_chunked_upload_resumes_and_publishes_only_when_complete(gw):
    payload = bytes(range(256)) * 40            # 10240 bytes
    name = "IsoCode_chunk.exe"
    url = f"{gw}/v1/admin/updates/files/{name}"
    parts = [payload[:4000], payload[4000:8000], payload[8000:]]
    first = httpx.put(f"{url}?offset=0&total={len(payload)}", content=parts[0], headers=ADMIN)
    assert first.json() == {"ok": True, "have": 4000, "done": False}
    assert httpx.get(f"{gw}/v1/updates/files/{name}").status_code == 404                      # not published half-way
    wrong = httpx.put(f"{url}?offset=7000&total={len(payload)}", content=parts[2], headers=ADMIN)
    assert wrong.status_code == 409 and wrong.json()["have"] == 4000                          # tells where to resume
    assert httpx.put(f"{url}?offset=4000&total={len(payload)}", content=parts[1], headers=ADMIN).json()["have"] == 8000
    last = httpx.put(f"{url}?offset=8000&total={len(payload)}", content=parts[2], headers=ADMIN)
    assert last.json() == {"ok": True, "have": len(payload), "done": True}
    assert httpx.get(f"{gw}/v1/updates/files/{name}").content == payload


def test_chunked_upload_rejects_bad_input_and_unauthorised_calls(gw):
    url = f"{gw}/v1/admin/updates/files/c.exe"
    assert httpx.put(f"{url}?offset=0&total=10", content=b"x").status_code == 403
    assert httpx.put(f"{url}?offset=0", content=b"x", headers=ADMIN).status_code == 400
    assert httpx.put(f"{url}?offset=5&total=10", content=b"x" * 9, headers=ADMIN).status_code == 413   # runs past the end
    assert httpx.put(f"{url}?offset=0&total={10**12}", content=b"x", headers=ADMIN).status_code == 413
    assert httpx.put(f"{gw}/v1/admin/updates/files/..%2Fx?offset=0&total=1", content=b"x", headers=ADMIN).status_code in (400, 404)
