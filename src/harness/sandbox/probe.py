"""probe what this machine can run a VM with, needs no admin; only a temp file under the harness home is written and removed."""

from __future__ import annotations

import os
import platform
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable

from pydantic import BaseModel, Field

# fastest first, tcg is the always-available floor
ACCEL_RANK = ["kvm", "hvf", "whpx", "tcg"]

MIN_RAM_BYTES = 4 * 1024**3
MIN_DISK_BYTES = 3 * 1024**3


def _home() -> Path:
    # HARNESS_HOME moves the whole ~/.harness folder (tests, locked down profiles), images and probes included
    from harness.gitprovision import harness_home

    return harness_home()


class Probe(BaseModel):
    # machine facts plus a verdict, json friendly for the ui and for support tickets
    os: str
    arch: str
    guest_arch: str
    accelerators: list[str] = Field(default_factory=list)
    best: str = "tcg"
    speed: str = "slow"
    qemu: str | None = None
    ram_bytes: int | None = None
    disk_free_bytes: int | None = None
    can_exec_from_home: bool | None = None
    hints: list[str] = Field(default_factory=list)


def _run(cmd: list[str], timeout: float = 5.0) -> str:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return ""
    return proc.stdout.strip()


def normalize_arch(machine: str) -> str:
    # guest image arch follows the host cpu, x86_64 covers intel mac, windows and most linux
    machine = machine.lower()
    if machine in ("arm64", "aarch64"):
        return "aarch64"
    return "x86_64"


def _macos_arch() -> str:
    # an x86 python under rosetta lies about the cpu, ask the kernel
    if _run(["sysctl", "-n", "hw.optional.arm64"]) == "1":
        return "aarch64"
    return normalize_arch(platform.machine())


def _kvm(hints: list[str]) -> bool:
    if not Path("/dev/kvm").exists():
        hints.append("no /dev/kvm: enable virtualization in BIOS or the kernel module is missing")
        return False
    if os.access("/dev/kvm", os.R_OK | os.W_OK):
        return True
    hints.append("/dev/kvm exists but is not accessible: ask an admin once to add you to the 'kvm' group")
    return False


def _hvf(hints: list[str]) -> bool:
    if _run(["sysctl", "-n", "kern.hv_support"]) == "1":
        return True
    hints.append("Hypervisor.framework reports no support on this mac")
    return False


def _whpx(hints: list[str]) -> bool:
    # WinHvPlatform answers HypervisorPresent only when the optional feature is on
    try:
        import ctypes

        dll = ctypes.WinDLL("WinHvPlatform")  # type: ignore[attr-defined]
        present = ctypes.c_int(0)
        written = ctypes.c_uint32(0)
        hr = dll.WHvGetCapability(0, ctypes.byref(present), ctypes.sizeof(present), ctypes.byref(written))
        if hr == 0 and present.value:
            return True
    except (OSError, AttributeError):
        pass
    hints.append(
        "Windows Hypervisor Platform is off: ask IT once to enable it, otherwise slow software emulation is used"
    )
    return False


def find_qemu(home: Path) -> str | None:
    # portable copy in the harness home wins over anything on PATH
    name = "qemu-system-x86_64" if normalize_arch(platform.machine()) == "x86_64" else "qemu-system-aarch64"
    exe = name + (".exe" if sys.platform == "win32" else "")
    for candidate in (home / "qemu" / "bin" / exe, home / "qemu" / exe):
        if candidate.is_file():
            return str(candidate)
    return shutil.which(name)


def _ram_bytes() -> int | None:
    try:
        if sys.platform == "darwin":
            return int(_run(["sysctl", "-n", "hw.memsize"]) or 0) or None
        if sys.platform.startswith("linux"):
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) * 1024
        if sys.platform == "win32":
            import ctypes

            class _Mem(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong)] + [
                    (f"f{i}", ctypes.c_ulonglong) for i in range(5)
                ]

            mem = _Mem()
            mem.length = ctypes.sizeof(_Mem)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):  # type: ignore[attr-defined]
                return int(mem.total)
    except (OSError, ValueError):
        pass
    return None


def can_exec_from(directory: Path) -> bool | None:
    # downloaded binaries live in the user dir; noexec mounts and AppLocker both show up here
    directory.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            if sys.platform == "win32":
                src = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "whoami.exe"
                target = Path(tmp) / "probe.exe"
                shutil.copy2(src, target)
                cmd = [str(target)]
            else:
                target = Path(tmp) / "probe.sh"
                target.write_text("#!/bin/sh\nexit 0\n")
                target.chmod(target.stat().st_mode | stat.S_IXUSR)
                cmd = [str(target)]
            return subprocess.run(cmd, capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def probe_machine(
    home: Path | None = None,
    *,
    detectors: dict[str, Callable[[list[str]], bool]] | None = None,
) -> Probe:
    # detectors are injectable so tests can fake any platform
    home = home or _home()
    hints: list[str] = []
    plat = sys.platform
    arch = _macos_arch() if plat == "darwin" else normalize_arch(platform.machine())
    if detectors is None:
        detectors = {}
        if plat.startswith("linux"):
            detectors["kvm"] = _kvm
        elif plat == "darwin":
            detectors["hvf"] = _hvf
        elif plat == "win32":
            detectors["whpx"] = _whpx
    accels = [name for name, fn in detectors.items() if fn(hints)]
    accels.append("tcg")
    accels.sort(key=ACCEL_RANK.index)
    best = accels[0]
    ram = _ram_bytes()
    disk = shutil.disk_usage(home if home.exists() else home.parent if home.parent.exists() else Path.home()).free
    runnable = can_exec_from(home)
    if best == "tcg":
        hints.append("only software emulation (TCG) available: sandbox will work but 10-30x slower")
    if ram is not None and ram < MIN_RAM_BYTES:
        hints.append("less than 4 GB RAM: VM will compete with the host, keep guest memory small")
    if disk < MIN_DISK_BYTES:
        hints.append("less than 3 GB free disk for the image and overlays")
    if runnable is False:
        hints.append("cannot execute files from the user directory (noexec/AppLocker): portable QEMU will not start")
    return Probe(
        os={"darwin": "macos", "win32": "windows"}.get(plat, "linux"),
        arch=arch,
        guest_arch=arch,
        accelerators=accels,
        best=best,
        speed="fast" if best != "tcg" else "slow",
        qemu=find_qemu(home),
        ram_bytes=ram,
        disk_free_bytes=disk,
        can_exec_from_home=runnable,
        hints=hints,
    )
