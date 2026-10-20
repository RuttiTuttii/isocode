"""vm backend tests: qemu argv is pure, the guest agent runs for real over a localhost socket."""

import threading
from pathlib import Path

import pytest

from harness.sandbox.guest_agent import make_server
from harness.sandbox.vm import VmSandbox, build_qemu_args, pack_workspace


def _args(**kw):
    base = dict(arch="x86_64", accel="hvf", image=Path("/i"), overlay=Path("/o.qcow2"), host_port=5555, token="t")
    base.update(kw)
    return build_qemu_args("qemu", **base)


def test_qemu_args_hw_accel_and_network_policy():
    args = _args()
    assert args[args.index("-accel") + 1] == "hvf" and args[args.index("-cpu") + 1] == "host"
    netdev = args[args.index("-netdev") + 1]
    assert "restrict=on" in netdev and "hostfwd=tcp:127.0.0.1:5555-:7070" in netdev
    assert "restrict=off" in _args(network="slirp")[_args(network="slirp").index("-netdev") + 1]


def test_qemu_args_tcg_and_aarch64():
    tcg = _args(accel="tcg")
    assert tcg[tcg.index("-accel") + 1] == "tcg,thread=multi" and tcg[tcg.index("-cpu") + 1] == "max"
    arm = _args(arch="aarch64", accel="hvf")
    assert arm[arm.index("-machine") + 1].startswith("virt")
    assert "virtio-net-device,netdev=n0" in arm


def test_pack_workspace_skips_git_and_deps(tmp_path):
    (tmp_path / "a.txt").write_text("x")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("secret")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "m.js").write_text("m")
    import io, tarfile

    names = tarfile.open(fileobj=io.BytesIO(pack_workspace(tmp_path)), mode="r:gz").getnames()
    assert "./a.txt" in names and not any(".git" in n or "node_modules" in n for n in names)


@pytest.fixture
def guest(tmp_path):
    ws = tmp_path / "guest-ws"
    ws.mkdir()
    server = make_server("127.0.0.1", 0, "tok", str(ws))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    host_dir = tmp_path / "host"
    host_dir.mkdir()
    (host_dir / "hello.txt").write_text("hi")
    sb = VmSandbox(host_dir, home=tmp_path / "home")
    sb.port, sb.token = server.server_address[1], "tok"
    yield sb, ws
    server.shutdown()


def test_exec_and_file_roundtrip_through_agent(guest, tmp_path):
    import base64

    sb, ws = guest
    sb._call({"op": "put_tar", "data": base64.b64encode(pack_workspace(sb.workdir)).decode()})
    assert (ws / "hello.txt").read_text() == "hi"
    res = sb.exec("cat hello.txt && echo err >&2; exit 3")
    assert (res.exit_code, res.stdout, res.stderr.strip(), res.ok) == (3, "hi", "err", False)
    sb.exec("echo new > made.txt")
    out = tmp_path / "pulled"
    out.mkdir()
    sb.pull_workspace(out)
    assert (out / "made.txt").read_text().strip() == "new"


def test_agent_rejects_bad_token_and_timeouts(guest):
    sb, _ = guest
    sb.token = "wrong"
    assert sb._call({"op": "ping"}) == {"ok": False, "error": "bad token"}
    sb.token = "tok"
    assert sb.exec("sleep 5", timeout_s=0.3).timed_out


def test_start_without_assets_fails_clearly(tmp_path):
    sb = VmSandbox(tmp_path, home=tmp_path / "empty-home")
    with pytest.raises(RuntimeError, match="qemu not found|image incomplete"):
        sb.start()


def test_snapshot_names_are_validated(tmp_path):
    sb = VmSandbox(tmp_path, home=tmp_path / "h")
    with pytest.raises(ValueError):
        sb._snapshot_file("../evil")
    with pytest.raises(KeyError):
        sb.restore("missing")


def test_safe_extract_blocks_escapes_and_symlinks(tmp_path):
    import io, tarfile

    from harness.sandbox.guest_agent import safe_extract

    def archive(name, linkname=None):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            info = tarfile.TarInfo(name)
            if linkname:
                info.type, info.linkname = tarfile.SYMTYPE, linkname
            tar.addfile(info, None if linkname else io.BytesIO(b""))
        buf.seek(0)
        return tarfile.open(fileobj=buf)

    with pytest.raises(ValueError):
        safe_extract(archive("../evil"), str(tmp_path))
    with pytest.raises(ValueError):
        safe_extract(archive("ok", "../../etc/passwd"), str(tmp_path))


def test_harness_state_stays_out_but_worker_artifacts_go_in(tmp_path):
    import io, tarfile

    for rel in (".harness/harness.db", ".harness/worker/n1.md", "src/app.db", "src/app.py"):
        f = tmp_path / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("x")
    names = tarfile.open(fileobj=io.BytesIO(pack_workspace(tmp_path)), mode="r:gz").getnames()
    assert "./.harness/worker/n1.md" in names and "./src/app.py" in names
    assert "./.harness/harness.db" not in names and "./src/app.db" not in names
