"""vm backend: portable qemu, user-mode networking, qcow2 overlays, no admin anywhere.

host talks to the guest agent (guest_agent.py) over a hostfwd'd localhost port,
files travel as tar blobs, so no shared folders are needed on any platform.
"""

from __future__ import annotations

import base64
import io
import json
import secrets
import shutil
import socket
import subprocess
import tarfile
import time
from pathlib import Path

from harness.sandbox.guest_agent import DEFAULT_PORT, safe_extract
from harness.sandbox.probe import find_qemu, probe_machine
from harness.sandbox.types import ExecResult

_IGNORED = {".git", "node_modules", ".venv", "__pycache__"}


def _home() -> Path:
    # HARNESS_HOME moves the whole ~/.harness folder (tests, locked down profiles), images and probes included
    from harness.gitprovision import harness_home

    return harness_home()


def _skip(parts: tuple[str, ...]) -> bool:
    # harness state (db, config) never enters the guest; only worker artifacts under .harness/worker do
    if any(part in _IGNORED for part in parts):
        return True
    if len(parts) > 1 and parts[0] == ".harness" and parts[1] != "worker":
        return True
    return parts[-1].endswith((".db", ".db-wal", ".db-shm")) if parts else False


def image_dir(home: Path, arch: str) -> Path:
    # layout: <home>/images/<arch>/{vmlinuz,initrd.img,rootfs.qcow2}
    return home / "images" / arch


def free_port() -> int:
    # bind to 0 so parallel sandboxes never fight for a port
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def build_qemu_args(
    qemu: str,
    *,
    arch: str,
    accel: str,
    image: Path,
    overlay: Path,
    host_port: int,
    token: str,
    memory_mb: int = 2048,
    cpus: int = 2,
    network: str = "none",
) -> list[str]:
    # pure function, easy to test: no filesystem or process access in here
    hw = accel != "tcg"
    machine = "virt,highmem=off" if arch == "aarch64" else "q35"
    cpu = "host" if hw else "max"
    accel_arg = accel if hw else "tcg,thread=multi"
    # restrict=on drops all guest-initiated traffic, hostfwd stays so the agent is reachable
    netdev = f"user,id=n0,restrict={'on' if network == 'none' else 'off'},hostfwd=tcp:127.0.0.1:{host_port}-:{DEFAULT_PORT}"
    console = "ttyAMA0" if arch == "aarch64" else "ttyS0"
    return [
        qemu,
        "-machine", machine,
        "-accel", accel_arg,
        "-cpu", cpu,
        "-smp", str(cpus),
        "-m", str(memory_mb),
        "-display", "none",
        "-serial", "null",
        "-no-reboot",
        "-kernel", str(image / "vmlinuz"),
        "-initrd", str(image / "initrd.img"),
        "-append", f"root=/dev/vda rw console={console} quiet",
        "-drive", f"file={overlay},if=virtio,format=qcow2,cache=writeback",
        "-netdev", netdev,
        "-device", "virtio-net-pci,netdev=n0" if arch != "aarch64" else "virtio-net-device,netdev=n0",
        "-device", "virtio-rng-pci" if arch != "aarch64" else "virtio-rng-device",
        "-fw_cfg", f"name=opt/harness/token,string={token}",
    ]


def _qemu_img(qemu: str) -> str:
    # qemu-img ships next to the system binary in portable builds
    path = Path(qemu)
    sibling = path.with_name("qemu-img" + path.suffix)
    return str(sibling) if sibling.is_file() else (shutil.which("qemu-img") or "qemu-img")


def fingerprint(workdir: Path) -> str:
    # cheap change detector for the host tree: path + size + mtime of every shipped file
    import hashlib

    h = hashlib.sha1()
    for path in sorted(workdir.rglob("*")):
        rel = path.relative_to(workdir)
        if _skip(rel.parts) or not path.is_file():
            continue
        st = path.stat()
        h.update(f"{rel}:{st.st_size}:{st.st_mtime_ns}\n".encode())
    return h.hexdigest()


def pack_workspace(workdir: Path) -> bytes:
    # tar of the project without heavy or secret-ish dirs, vm gets a clean tree
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        tar.add(
            workdir, arcname=".",
            filter=lambda info: None if _skip(Path(info.name).parts) else info,
        )
    return buf.getvalue()


class VmSandbox:
    # satisfies SandboxRunner plus snapshot/restore, guest boots lazily on start()
    name = "vm"
    supports_snapshots = True

    def __init__(
        self,
        workdir: str | Path,
        home: str | Path | None = None,
        network: str = "none",
        memory_mb: int = 2048,
        cpus: int = 2,
        boot_timeout_s: float = 240.0,
    ):
        self.workdir = Path(workdir).resolve()
        self.home = Path(home) if home else _home()
        self.network = network
        self.memory_mb = memory_mb
        self.cpus = cpus
        self.boot_timeout_s = boot_timeout_s
        self.run_id = secrets.token_hex(4)
        self.token = secrets.token_hex(16)
        self.state = self.home / "vms" / self.run_id
        self.proc: subprocess.Popen | None = None
        self.port = 0
        self._synced = ""
        self._probe = probe_machine(self.home)

    # ---- lifecycle -------------------------------------------------------
    def _paths(self) -> tuple[Path, Path, Path]:
        image = image_dir(self.home, self._probe.guest_arch)
        return image, image / "rootfs.qcow2", self.state / "disk.qcow2"

    def _require_assets(self) -> tuple[str, Path, Path, Path]:
        qemu = find_qemu(self.home)
        if not qemu:
            raise RuntimeError("qemu not found; run `harness sandbox install` or place portable qemu in ~/.harness/qemu")
        image, base, overlay = self._paths()
        for name in ("vmlinuz", "initrd.img", "rootfs.qcow2"):
            if not (image / name).is_file():
                raise RuntimeError(f"vm image incomplete: missing {image / name}")
        return qemu, image, base, overlay

    def _boot(self, fresh_overlay: bool) -> None:
        qemu, image, base, overlay = self._require_assets()
        self.state.mkdir(parents=True, exist_ok=True)
        if fresh_overlay:
            qemu_img = _qemu_img(qemu)
            subprocess.run(
                [qemu_img, "create", "-f", "qcow2", "-b", str(base), "-F", "qcow2", str(overlay)],
                check=True, capture_output=True,
            )
        self.port = free_port()
        args = build_qemu_args(
            qemu, arch=self._probe.guest_arch, accel=self._probe.best, image=image, overlay=overlay,
            host_port=self.port, token=self.token, memory_mb=self.memory_mb, cpus=self.cpus, network=self.network,
        )
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self._wait_ready()

    def _wait_ready(self) -> None:
        deadline = time.monotonic() + self.boot_timeout_s * (6 if self._probe.best == "tcg" else 1)
        while time.monotonic() < deadline:
            if self.proc and self.proc.poll() is not None:
                err = (self.proc.stderr.read() if self.proc.stderr else b"").decode(errors="replace")[:800]
                raise RuntimeError(f"qemu exited early: {err}")
            try:
                if self._call({"op": "ping"}, timeout=3).get("ok"):
                    return
            except (OSError, ValueError):
                time.sleep(0.5)
        self._kill()
        raise RuntimeError("guest agent did not come up in time")

    def start(self) -> None:
        if not self.workdir.is_dir():
            raise RuntimeError(f"workdir missing: {self.workdir}")
        self._boot(fresh_overlay=True)
        try:
            self.sync_in()
        except RuntimeError:
            self.destroy()
            raise

    def sync_in(self) -> None:
        # host edits (the worker writes patches there) reach the guest before commands run
        print_fp = fingerprint(self.workdir)
        if print_fp == self._synced:
            return
        data = base64.b64encode(pack_workspace(self.workdir)).decode()
        resp = self._call({"op": "put_tar", "data": data}, timeout=300)
        if not resp.get("ok"):
            raise RuntimeError(f"pushing the workspace failed: {resp.get('error')}")
        self._synced = print_fp

    def _kill(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=10)
        self.proc = None

    def stop(self) -> None:
        # graceful poweroff first so qcow2 is consistent, then make sure the process is gone
        if self.proc and self.proc.poll() is None:
            try:
                self._call({"op": "poweroff"}, timeout=5)
                self.proc.wait(timeout=20)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                pass
        self._kill()

    def destroy(self) -> None:
        self.stop()
        shutil.rmtree(self.state, ignore_errors=True)

    # ---- guest rpc -------------------------------------------------------
    def _call(self, req: dict, timeout: float = 130.0) -> dict:
        req = {**req, "token": self.token}
        with socket.create_connection(("127.0.0.1", self.port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall((json.dumps(req) + "\n").encode())
            data = b""
            while not data.endswith(b"\n"):
                chunk = sock.recv(65536)
                if not chunk:
                    break
                data += chunk
        return json.loads(data)

    def exec(self, cmd: list[str] | str, timeout_s: float = 120.0) -> ExecResult:
        import shlex

        if self.proc is not None:
            self.sync_in()
        inner = shlex.join(cmd) if isinstance(cmd, list) else cmd
        resp = self._call({"op": "exec", "cmd": inner, "timeout": timeout_s}, timeout=timeout_s + 15)
        if not resp.get("ok"):
            raise RuntimeError(f"guest exec failed: {resp.get('error')}")
        return ExecResult(
            cmd=inner, exit_code=resp["exit_code"], stdout=resp["stdout"], stderr=resp["stderr"],
            duration_ms=resp["duration_ms"], timed_out=resp["timed_out"],
        )

    # ---- files and snapshots --------------------------------------------
    def pull_workspace(self, dest: str | Path) -> None:
        # bring the guest tree back as files, git-bus then diffs or bundles it on the host
        resp = self._call({"op": "get_tar", "path": "."}, timeout=300)
        if not resp.get("ok"):
            raise RuntimeError(f"pull failed: {resp.get('error')}")
        with tarfile.open(fileobj=io.BytesIO(base64.b64decode(resp["data"])), mode="r:gz") as tar:
            safe_extract(tar, str(dest))

    def _snapshot_file(self, name: str) -> Path:
        if not name.replace("-", "").replace("_", "").isalnum():
            raise ValueError(f"bad snapshot name: {name}")
        return self.state / f"snap-{name}.qcow2"

    def snapshot(self, name: str) -> str:
        # cold snapshot: clean poweroff, copy the overlay, boot again; slow but always consistent
        target = self._snapshot_file(name)
        self.stop()
        shutil.copy2(self._paths()[2], target)
        self._boot(fresh_overlay=False)
        return str(target)

    def restore(self, name: str) -> None:
        source = self._snapshot_file(name)
        if not source.is_file():
            raise KeyError(f"unknown snapshot: {name}")
        self.stop()
        shutil.copy2(source, self._paths()[2])
        self._synced = ""  # guest went back in time, host tree may have moved on
        self._boot(fresh_overlay=False)
