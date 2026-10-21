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
    assert httpx.put(f"{gw}/v1/admin/updates/files/big.exe", content=b"x" * (2 * 1_048_576), headers=ADMIN).status_code == 413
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
