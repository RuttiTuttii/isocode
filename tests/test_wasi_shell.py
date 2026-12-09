"""the shell of the built-in sandbox: parsing, builtins and routing, without python.wasm."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from harness.sandbox.wasi_shell import Result, Shell, ShellError, parse


def _shell(root: Path, seen: list | None = None) -> Shell:
    calls = seen if seen is not None else []

    def python(args, stdin, shell, env, timeout):
        calls.append(("python", args, stdin, shell.sandbox_path(shell.cwd), dict(env)))
        return Result(0, f"py:{' '.join(args)}:{stdin.upper()}")

    def pip(args, stdin, shell, env, timeout):
        calls.append(("pip", args))
        return Result(0, "pip ok\n")

    return Shell(root, python, pip, time.monotonic() + 30)


def test_parse_operators_quotes_and_redirects():
    steps = parse("a 'b c' \"d $X\" && e | f > out.txt 2>&1 ; g || h", {"X": "1"})
    assert [s.op for s in steps] == ["", "&&", ";", "||"]
    assert [w.text for w in steps[0].pipeline[0].argv] == ["a", "b c", "d 1"]
    pipe = steps[1].pipeline
    assert [w.text for w in pipe[1].argv] == ["f"]
    assert [(r.fd, r.target) for r in pipe[1].redirects] == [(1, "out.txt"), (2, "&1")]


def test_quoted_operators_stay_words_and_unsupported_syntax_is_refused():
    assert [w.text for w in parse("echo '|' \"&&\" a\\;b")[0].pipeline[0].argv] == ["echo", "|", "&&", "a;b"]
    for bad in ("echo $(id)", "echo `id`", "sleep 1 &", "(cd x)", "cat <<EOF", "ls |", "&& ls", "echo 'open"):
        with pytest.raises(ShellError):
            parse(bad)


def test_env_prefix_and_bare_assignment(tmp_path: Path):
    seen: list = []
    sh = _shell(tmp_path, seen)
    sh.run("PYTHONPATH=src python -m app")
    assert seen[-1][4] == {"PYTHONPATH": "src"}
    sh.run("NAME=world")
    assert sh.run("echo hello $NAME").out == "hello world\n"


def test_pipes_feed_stdin_and_redirects_write_files(tmp_path: Path):
    (tmp_path / "data.txt").write_text("b\na\nb\nc\n")
    sh = _shell(tmp_path)
    assert sh.run("cat data.txt | sort | uniq -c").out == "      1 a\n      2 b\n      1 c\n"
    assert sh.run("echo hi | python -c x").out == "py:-c x:HI\n"
    sh.run("mkdir -p out && echo one > out/f.txt && echo two >> out/f.txt")
    assert (tmp_path / "out" / "f.txt").read_text() == "one\ntwo\n"
    res = sh.run("cat missing.txt 2> err.txt")
    assert res.code == 1 and "no such file" in (tmp_path / "err.txt").read_text()
    assert sh.run("cat missing.txt 2>/dev/null").err == ""
    assert sh.run("wc -l < data.txt").out.strip() == "4"


def test_and_or_and_exit_codes(tmp_path: Path):
    sh = _shell(tmp_path)
    assert sh.run("false && echo never").out == ""
    assert sh.run("false || echo fallback").out == "fallback\n"
    assert sh.run("true; false").code == 1
    assert sh.run("exit 3; echo never").code == 3
    assert sh.run("false; echo $?").out == "1\n"
    (tmp_path / "pkg").mkdir()
    # each step is expanded when it runs, not when the line is read
    assert sh.run("cd pkg && echo $PWD; X=2; echo $X").out == "/workspace/pkg\n2\n"


def test_cd_glob_and_paths_stay_inside_the_project(tmp_path: Path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "a.py").write_text("x = 1\n")
    (tmp_path / "pkg" / "b.py").write_text("y = 2\n")
    sh = _shell(tmp_path)
    assert sh.run("cd pkg && pwd && ls *.py").out == "/workspace/pkg\na.py\nb.py\n"
    assert sh.run("cat /workspace/pkg/a.py").out == "x = 1\n"
    for cmd in ("cat ../../etc/passwd", "cat /etc/passwd", "ls ~", "rm -rf /workspace", "cd /tmp"):
        res = _shell(tmp_path).run(cmd)
        assert res.code != 0, cmd
    assert (tmp_path / "pkg").exists()


def test_text_builtins(tmp_path: Path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "m.py").write_text("def add(a, b):\n    return a + b\n# TODO later\n")
    (tmp_path / "README.md").write_text("todo: docs\n")
    sh = _shell(tmp_path)
    assert sh.run("grep -rn TODO .").out == "src/m.py:3:# TODO later\n"
    assert sh.run("grep -ril todo .").out == "README.md\nsrc/m.py\n"
    assert sh.run("grep -c return src/m.py").out == "1\n"
    assert sh.run("grep nothing src/m.py").code == 1
    assert sh.run("grep 'add\\|todo' -i README.md").out == "todo: docs\n"
    assert sh.run("find . -name '*.py'").out == "./src/m.py\n"
    assert sh.run("find . -type d -maxdepth 1").out == ".\n./src\n"
    assert sh.run("head -n 1 src/m.py").out == "def add(a, b):\n"
    assert sh.run("tail -1 src/m.py").out == "# TODO later\n"
    assert sh.run("cat src/m.py | wc -l").out.strip() == "3"
    assert sh.run("printf '%s=%d\\n' a 1 b 2").out == "a=1\nb=2\n"
    assert sh.run("test -f src/m.py && [ -d src ] && test a != b").code == 0


def test_file_builtins(tmp_path: Path):
    sh = _shell(tmp_path)
    sh.run("mkdir -p a/b && touch a/b/x.txt && cp -r a c && mv c/b/x.txt c/y.txt")
    assert (tmp_path / "c" / "y.txt").exists() and (tmp_path / "a" / "b" / "x.txt").exists()
    assert sh.run("rm a").code == 1
    sh.run("rm -rf a c")
    assert not (tmp_path / "a").exists() and not (tmp_path / "c").exists()
    assert sh.run("rm -rf .").code == 1


def test_routing_to_python_pip_and_sh(tmp_path: Path):
    seen: list = []
    sh = _shell(tmp_path, seen)
    sh.run("python3 -m pip install rich && pip3 list && pytest -q && bash -c 'python x.py'")
    assert [c[0] for c in seen] == ["pip", "pip", "python", "python"]
    assert seen[0][1] == ["install", "rich"]
    assert seen[2][1] == ["-m", "pytest", "-q"]
    unknown = sh.run("curl https://example.com")
    assert unknown.code == 127 and "docker or vm" in unknown.err
