"""pip of the built-in sandbox against a fake PyPI: wheels are built in the test, nothing goes to the network."""

from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path

import pytest

from harness.sandbox import wasi_pip
from harness.sandbox.wasi_pip import PipError


def _wheel(name: str, version: str, requires: list[str] = (), files: dict[str, str] | None = None, extra: dict | None = None) -> bytes:
    buf = io.BytesIO()
    dist = f"{name.replace('-', '_')}-{version}.dist-info"
    meta = f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n" + "".join(f"Requires-Dist: {r}\n" for r in requires)
    body = files if files is not None else {f"{name.replace('-', '_')}/__init__.py": f"VERSION = '{version}'\n"}
    with zipfile.ZipFile(buf, "w") as z:
        for path, text in body.items():
            z.writestr(path, text)
        z.writestr(f"{dist}/METADATA", meta)
        z.writestr(f"{dist}/RECORD", "".join(f"{p},,\n" for p in body) + f"{dist}/METADATA,,\n")
        for path, text in (extra or {}).items():
            z.writestr(path, text)
    return buf.getvalue()


class FakeIndex:
    def __init__(self):
        self.projects: dict[str, dict] = {}
        self.blobs: dict[str, bytes] = {}
        self.fetched: list[str] = []

    def add(self, name: str, version: str, data: bytes | None = None, tag: str = "py3-none-any", digest: str | None = None, **kw):
        data = data if data is not None else _wheel(name, version, **kw)
        filename = f"{name.replace('-', '_')}-{version}-{tag}.whl"
        url = f"https://files.pythonhosted.org/{filename}"
        self.blobs[url] = data
        entry = {"filename": filename, "url": url, "packagetype": "bdist_wheel", "yanked": False,
                 "digests": {"sha256": digest or hashlib.sha256(data).hexdigest()}, "requires_python": ""}
        self.projects.setdefault(name.lower(), {"releases": {}})["releases"].setdefault(version, []).append(entry)

    def json(self, url: str) -> dict:
        name = url.split("/pypi/")[1].split("/")[0]
        if name not in self.projects:
            raise PipError("not found on PyPI")
        return self.projects[name]

    def bytes(self, url: str) -> bytes:
        self.fetched.append(url)
        return self.blobs[url]


def _install(index: FakeIndex, reqs: list[str], site: Path, builtin: Path | None = None, **kw):
    return wasi_pip.install(reqs, site, builtin, fetch_json=index.json, fetch_bytes=index.bytes, **kw)


def test_installs_latest_pure_wheel_with_dependencies_and_markers(tmp_path: Path):
    index = FakeIndex()
    index.add("app", "1.0")
    index.add("app", "2.0", requires=["dep>=1", "winonly; sys_platform == 'win32'", "extra-dep; extra == 'fast'"])
    index.add("dep", "1.5")
    site = tmp_path / "site"
    assert _install(index, ["app"], site) == ["app==2.0", "dep==1.5"]
    assert (site / "app" / "__init__.py").read_text() == "VERSION = '2.0'\n"
    assert (site / "app-2.0.dist-info" / "INSTALLER").read_text() == "isocode\n"
    # a second run finds everything in place
    assert _install(index, ["app"], site) == []
    assert _install(index, ["app==1.0"], site) == ["app==1.0"]
    assert not (site / "app-2.0.dist-info").exists()


def test_extras_pull_their_dependencies(tmp_path: Path):
    index = FakeIndex()
    index.add("app", "1.0", requires=["fast-dep; extra == 'fast'"])
    index.add("fast-dep", "0.1")
    assert _install(index, ["app[fast]"], tmp_path / "s") == ["app==1.0", "fast-dep==0.1"]


def test_native_only_packages_are_refused_with_a_reason(tmp_path: Path):
    index = FakeIndex()
    index.add("numpy", "2.0", tag="cp312-cp312-manylinux_2_17_x86_64")
    with pytest.raises(PipError, match="no pure-python wheel.*docker or vm"):
        _install(index, ["numpy"], tmp_path / "s")
    with pytest.raises(PipError, match="not found"):
        _install(index, ["nothing-here"], tmp_path / "s")


def test_digest_mismatch_and_unsafe_paths_are_refused(tmp_path: Path):
    index = FakeIndex()
    index.add("bad", "1.0", digest="0" * 64)
    with pytest.raises(PipError, match="sha256"):
        _install(index, ["bad"], tmp_path / "s")
    evil = FakeIndex()
    evil.add("evil", "1.0", files={"../escape.py": "x"})
    with pytest.raises(PipError, match="unsafe path"):
        _install(evil, ["evil"], tmp_path / "s2")
    assert not (tmp_path / "escape.py").exists()


def test_builtin_packages_count_and_data_dirs_unpack(tmp_path: Path):
    builtin = tmp_path / "builtin"
    (builtin / "pytest-9.0.dist-info").mkdir(parents=True)
    (builtin / "pytest-9.0.dist-info" / "METADATA").write_text("Name: pytest\nVersion: 9.0\n")
    index = FakeIndex()
    index.add("plug", "1.0", requires=["pytest>=8"], files={}, extra={"plug-1.0.data/purelib/plug.py": "OK = 1\n", "plug-1.0.data/scripts/plug": "#!"})
    site = tmp_path / "site"
    assert _install(index, ["plug"], site, builtin) == ["plug==1.0"]
    assert (site / "plug.py").read_text() == "OK = 1\n"
    assert not (site / "plug").exists()
    found = wasi_pip.installed((site, "project"), (builtin, "built-in"))
    assert found["pytest"].where == "built-in" and found["plug"].where == "project"


def test_remove_deletes_recorded_files_only(tmp_path: Path):
    index = FakeIndex()
    index.add("app", "1.0")
    site = tmp_path / "site"
    _install(index, ["app"], site)
    (site / "keep.py").write_text("x")
    wasi_pip.remove(wasi_pip.installed((site, "project"))["app"], site)
    assert not (site / "app").exists() and (site / "keep.py").exists()


def test_requirements_file_subset():
    assert wasi_pip.read_requirements("# c\nrich>=13  # pretty\n\nrequests\n") == ["rich>=13", "requests"]
    with pytest.raises(PipError):
        wasi_pip.read_requirements("-e .\n")
