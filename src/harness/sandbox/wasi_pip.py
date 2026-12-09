"""pip for the built-in sandbox: pure-python wheels from PyPI, unpacked on the host into the project.

The sandbox itself never gets a network. The host asks pypi.org for a package, takes only a wheel that runs anywhere
(`py3-none-any`), checks its sha256 against the digest PyPI lists, and unpacks it into `.harness/wasi-site` of the
project, which python.wasm sees on its path. Packages with native code (numpy, pandas, lxml, pydantic-core...) have
no such wheel and are refused with a clear message: they cannot run in WebAssembly, the docker or vm backend can.
"""

from __future__ import annotations

import email.parser
import hashlib
import io
import re
import shutil
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from packaging.markers import Marker
from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import InvalidWheelFilename, canonicalize_name, parse_wheel_filename
from packaging.version import InvalidVersion, Version

PYTHON_VERSION = "3.12.0"  # the interpreter in python.wasm, see scripts/fetch_wasi_assets.py
INDEX = "https://pypi.org/pypi/{name}/json"
ALLOWED_HOSTS = ("https://pypi.org/", "https://files.pythonhosted.org/")
MAX_PACKAGES = 60
MAX_WHEEL_BYTES = 50 * 1024 * 1024
MAX_TOTAL_BYTES = 150 * 1024 * 1024
# markers are evaluated for the interpreter inside the sandbox, not for the host
MARKER_ENV = {
    "python_version": "3.12", "python_full_version": PYTHON_VERSION, "implementation_name": "cpython",
    "implementation_version": PYTHON_VERSION, "platform_python_implementation": "CPython", "os_name": "posix",
    "sys_platform": "wasi", "platform_system": "", "platform_machine": "wasm32", "platform_release": "",
    "platform_version": "",
}
NATIVE_HINT = (
    "packages with native code do not run in the built-in sandbox (WebAssembly); "
    "switch the sandbox to docker or vm to use them"
)

FetchJson = Callable[[str], dict]
FetchBytes = Callable[[str], bytes]


class PipError(RuntimeError):
    pass


@dataclass
class Installed:
    name: str
    version: str
    where: str  # "project" or "built-in"
    dist_info: Path


def _http_json(url: str) -> dict:
    import httpx

    resp = httpx.get(url, timeout=30, follow_redirects=False, headers={"Accept": "application/json"})
    if resp.status_code == 404:
        raise PipError("not found on PyPI")
    resp.raise_for_status()
    return resp.json()


def _http_bytes(url: str) -> bytes:
    import httpx

    if not url.startswith(ALLOWED_HOSTS):
        raise PipError(f"refusing to download from {url.split('/')[2] if '//' in url else url}")
    with httpx.stream("GET", url, timeout=120, follow_redirects=False) as resp:
        resp.raise_for_status()
        buf = io.BytesIO()
        for chunk in resp.iter_bytes():
            buf.write(chunk)
            if buf.tell() > MAX_WHEEL_BYTES:
                raise PipError(f"wheel larger than {MAX_WHEEL_BYTES // 1024 // 1024} MB")
        return buf.getvalue()


def installed(*sites: tuple[Path, str]) -> dict[str, Installed]:
    # what is already importable: the project site first, then the packages that ship with the sandbox
    found: dict[str, Installed] = {}
    for site, where in sites:
        if not site.is_dir():
            continue
        for info in sorted(site.glob("*.dist-info")):
            meta = info / "METADATA"
            if not meta.is_file():
                continue
            msg = email.parser.Parser().parsestr(meta.read_text(encoding="utf-8", errors="replace"), headersonly=True)
            name = canonicalize_name(msg.get("Name", ""))
            if name and name not in found:
                found[name] = Installed(msg.get("Name", name), msg.get("Version", "?"), where, info)
    return found


def _pure_wheel(filename: str) -> bool:
    try:
        _, _, _, tags = parse_wheel_filename(filename)
    except InvalidWheelFilename:
        return False
    return any(t.abi == "none" and t.platform == "any" and (t.interpreter.startswith("py3") or t.interpreter == "cp312") for t in tags)


def _pick(name: str, spec: SpecifierSet, meta: dict) -> tuple[Version, dict]:
    releases = meta.get("releases") or {}
    candidates: list[tuple[Version, dict]] = []
    any_match = False
    for raw, files in releases.items():
        try:
            version = Version(raw)
        except InvalidVersion:
            continue
        # pre-releases only when the specifier names one, like pip
        if not spec.contains(version):
            continue
        any_match = any_match or bool(files)
        for f in files or []:
            if f.get("yanked") or f.get("packagetype") != "bdist_wheel" or not _pure_wheel(f.get("filename", "")):
                continue
            requires = f.get("requires_python") or ""
            if requires:
                try:
                    if not SpecifierSet(requires).contains(PYTHON_VERSION, prereleases=True):
                        continue
                except ValueError:
                    continue  # a broken requires_python only skips that file
            candidates.append((version, f))
            break
    if not candidates:
        if any_match:
            raise PipError(f"{name}: no pure-python wheel for python {PYTHON_VERSION}. {NATIVE_HINT}")
        raise PipError(f"{name}: no version matches {spec or 'any'}")
    return max(candidates, key=lambda c: c[0])


def _valid(raw: str) -> bool:
    try:
        Version(raw)
        return True
    except InvalidVersion:
        return False


def _safe_members(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    members = []
    for info in archive.infolist():
        name = info.filename
        parts = Path(name).parts
        if name.startswith("/") or "\\" in name or ".." in parts or (parts and ":" in parts[0]):
            raise PipError(f"unsafe path in wheel: {name}")
        members.append(info)
    return members


def _unpack(data: bytes, site: Path) -> tuple[Path, list[str]]:
    # wheel layout: packages at the root, <dist>.dist-info, optional <dist>.data/{purelib,platlib,scripts,...}
    written: list[str] = []
    dist_info: Path | None = None
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for info in _safe_members(archive):
            if info.is_dir():
                continue
            parts = Path(info.filename).parts
            rel = Path(*parts)
            if parts[0].endswith(".data"):
                if len(parts) < 3 or parts[1] not in ("purelib", "platlib"):
                    continue  # scripts, headers and data files have no use inside the sandbox
                rel = Path(*parts[2:])
            if parts[0].endswith(".dist-info"):
                dist_info = site / parts[0]
            target = site / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            written.append(rel.as_posix())
    if dist_info is None:
        raise PipError("wheel without .dist-info")
    (dist_info / "INSTALLER").write_text("isocode\n", encoding="utf-8")
    return dist_info, written


def _requires(dist_info: Path, extras: set[str]) -> list[Requirement]:
    msg = email.parser.Parser().parsestr((dist_info / "METADATA").read_text(encoding="utf-8", errors="replace"), headersonly=True)
    out = []
    for line in msg.get_all("Requires-Dist") or []:
        try:
            req = Requirement(line)
        except InvalidRequirement:
            continue
        if req.marker is not None:
            envs = [{**MARKER_ENV, "extra": e} for e in sorted(extras)] or [{**MARKER_ENV, "extra": ""}]
            if not any(req.marker.evaluate(env) for env in envs):
                continue
        out.append(req)
    return out


def remove(info: Installed, site: Path) -> None:
    # delete what RECORD lists, then the dist-info itself; only inside the project site
    record = info.dist_info / "RECORD"
    if record.is_file():
        for line in record.read_text(encoding="utf-8", errors="replace").splitlines():
            rel = line.split(",", 1)[0]
            target = (site / rel).resolve()
            if site.resolve() in target.parents and target.is_file():
                target.unlink()
    shutil.rmtree(info.dist_info, ignore_errors=True)
    # drop package folders left empty
    for d in sorted((p for p in site.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        if not any(d.iterdir()):
            d.rmdir()


def install(
    requirements: list[str],
    site: Path,
    builtin_site: Path | None = None,
    *,
    upgrade: bool = False,
    fetch_json: FetchJson = _http_json,
    fetch_bytes: FetchBytes = _http_bytes,
    log: Callable[[str], None] = lambda _line: None,
) -> list[str]:
    """resolve and install; returns "name==version" of what was installed. raises PipError with a readable reason."""
    site.mkdir(parents=True, exist_ok=True)
    sites = [(site, "project")] + ([(builtin_site, "built-in")] if builtin_site else [])
    queue: list[tuple[Requirement, bool]] = []
    for raw in requirements:
        try:
            queue.append((Requirement(raw), True))
        except InvalidRequirement as exc:
            raise PipError(f"bad requirement {raw!r}: {exc}") from exc
    done: dict[str, Version] = {}
    extras_seen: dict[str, set[str]] = {}
    new: list[str] = []
    total = 0
    while queue:
        req, top = queue.pop(0)
        # dependencies were filtered by _requires with their extras, only what the person typed is checked here
        if top and req.marker is not None and not Marker(str(req.marker)).evaluate({**MARKER_ENV, "extra": ""}):
            continue
        name = canonicalize_name(req.name)
        extras = set(req.extras)
        if name in done:
            if done[name] not in req.specifier:
                log(f"warning: {req} conflicts with {name}=={done[name]} already chosen")
            fresh = extras - extras_seen.setdefault(name, set())
            if fresh:
                info = installed(*sites).get(name)
                extras_seen[name] |= fresh
                if info is not None:
                    queue += [(r, False) for r in _requires(info.dist_info, fresh)]
            continue
        have = installed(*sites).get(name)
        if have is not None and _valid(have.version) and Version(have.version) in req.specifier and not (upgrade and top):
            done[name] = Version(have.version)
            extras_seen[name] = extras
            if extras:
                queue += [(r, False) for r in _requires(have.dist_info, extras)]
            log(f"already there: {have.name}=={have.version} ({have.where})")
            continue
        if len(done) >= MAX_PACKAGES:
            raise PipError(f"more than {MAX_PACKAGES} packages to install, stopping")
        try:
            meta = fetch_json(INDEX.format(name=name))
        except PipError as exc:
            raise PipError(f"{req.name}: {exc}") from exc
        except Exception as exc:
            raise PipError(f"{req.name}: PyPI is not reachable ({type(exc).__name__})") from exc
        version, file = _pick(req.name, req.specifier, meta)
        data = fetch_bytes(file["url"])
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise PipError(f"downloads exceed {MAX_TOTAL_BYTES // 1024 // 1024} MB, stopping")
        digest = (file.get("digests") or {}).get("sha256", "")
        if not digest or hashlib.sha256(data).hexdigest() != digest:
            raise PipError(f"{file.get('filename')}: sha256 does not match the digest listed on PyPI")
        if have is not None and have.where == "project":
            remove(have, site)
        dist_info, _ = _unpack(data, site)
        done[name] = version
        extras_seen[name] = extras
        new.append(f"{req.name}=={version}")
        log(f"installed {req.name}=={version}")
        queue += [(r, False) for r in _requires(dist_info, extras)]
    return new


def read_requirements(text: str) -> list[str]:
    # the common subset of requirements.txt: one requirement per line, comments, no options or nested files
    out = []
    for line in text.splitlines():
        line = line.split(" #", 1)[0].strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("-"):
            raise PipError(f"requirements option {line.split()[0]} is not supported in the built-in sandbox")
        out.append(line)
    return out


def safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "", name)
