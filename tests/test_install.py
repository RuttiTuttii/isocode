"""installer tests with a local offline bundle."""

import hashlib
import json
import lzma

import pytest

from harness.sandbox.install import InstallError, install_image


def _bundle(tmp_path, corrupt=False):
    b = tmp_path / "bundle"
    b.mkdir(parents=True)
    qcow = b"QCOW-DATA" * 100
    files = {"vmlinuz": b"kernel", "initrd.img": b"initrd", "rootfs.qcow2.xz": lzma.compress(qcow)}
    entries = []
    for name, data in files.items():
        (b / f"x86_64-{name}").write_bytes(data + (b"!" if corrupt and name == "vmlinuz" else b""))
        entries.append({"name": name, "asset": f"x86_64-{name}", "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)})
    (b / "manifest.json").write_text(json.dumps({"version": "t", "images": [{"arch": "x86_64", "files": entries}]}))
    return b, qcow


def test_install_from_bundle_unpacks_xz(tmp_path):
    bundle, qcow = _bundle(tmp_path)
    target = install_image(str(bundle), home=tmp_path / "home", arch="x86_64")
    assert (target / "rootfs.qcow2").read_bytes() == qcow
    assert (target / "vmlinuz").read_bytes() == b"kernel"
    assert not list(target.parent.glob("*.staging"))


def test_checksum_mismatch_refuses_and_keeps_old_install(tmp_path):
    good, _ = _bundle(tmp_path / "a")
    home = tmp_path / "home"
    install_image(str(good), home=home, arch="x86_64")
    bad, _ = _bundle(tmp_path / "b", corrupt=True)
    with pytest.raises(InstallError, match="checksum"):
        install_image(str(bad), home=home, arch="x86_64")
    assert (home / "images" / "x86_64" / "vmlinuz").read_bytes() == b"kernel"
    assert not (home / "images" / "x86_64.staging").exists()


def test_unknown_arch_is_an_error(tmp_path):
    bundle, _ = _bundle(tmp_path)
    with pytest.raises(InstallError, match="no image"):
        install_image(str(bundle), home=tmp_path / "h", arch="aarch64")
