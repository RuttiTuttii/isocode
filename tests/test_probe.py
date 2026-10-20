"""probe tests, detectors faked so any platform can be simulated."""

from harness.sandbox.probe import normalize_arch, probe_machine


def test_arch_normalization():
    assert normalize_arch("arm64") == "aarch64"
    assert normalize_arch("AMD64") == "x86_64"
    assert normalize_arch("x86_64") == "x86_64"


def test_best_accelerator_wins_and_tcg_is_floor(tmp_path):
    fast = probe_machine(tmp_path, detectors={"hvf": lambda hints: True})
    assert fast.best == "hvf" and fast.speed == "fast" and fast.accelerators == ["hvf", "tcg"]

    def denied(hints):
        hints.append("no kvm")
        return False

    slow = probe_machine(tmp_path, detectors={"kvm": denied})
    assert slow.best == "tcg" and slow.speed == "slow"
    assert "no kvm" in slow.hints and any("TCG" in h for h in slow.hints)


def test_real_probe_runs_and_serializes(tmp_path):
    result = probe_machine(tmp_path)
    assert result.os in {"macos", "linux", "windows"}
    assert "tcg" in result.accelerators
    assert result.can_exec_from_home is True
    assert result.model_dump_json()
