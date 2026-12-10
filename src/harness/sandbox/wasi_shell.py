"""a small posix-like shell for the built-in sandbox: no host processes, every command is a builtin or python.wasm.

Understood: `;`, `&&`, `||`, pipes `|`, redirects (`>`, `>>`, `<`, `2>`, `2>>`, `2>&1`, `&>`), single and double
quotes, backslash escapes, `$VAR` / `${VAR}`, `VAR=value cmd` prefixes, globs in unquoted words, `sh -c` / `bash -c`.
Not understood (a clear error, never a guess): subshells, `$(...)`, backticks, background `&`, here-docs.
Every path is resolved inside the project folder, `/workspace` is its name inside the sandbox.
"""

from __future__ import annotations

import fnmatch
import re
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

WORKSPACE = "/workspace"
# what the model is told, so it plans commands this sandbox can actually run
BUILTINS = (
    "python", "python3", "pytest", "pip", "pip3", "cd", "pwd", "echo", "printf", "cat", "ls", "head", "tail", "wc",
    "grep", "find", "sort", "uniq", "mkdir", "rm", "cp", "mv", "touch", "test", "[", "true", "false", "which", "env",
    "sleep", "exit", "sh", "bash", ":",
)
_OPS = ("2>&1", "1>&2", ">&2", "&&", "||", ">>", "2>>", "2>", "&>", ";", "|", ">", "<")
_UNSUPPORTED = {"(": "subshells", ")": "subshells", "&": "background jobs", "<<": "here-docs"}
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
OUTPUT_CAP = 2_000_000  # bytes of text one builtin may produce, a runaway `cat` must not eat the host memory


class ShellError(ValueError):
    pass


@dataclass
class Word:
    text: str
    glob: bool = False  # had unquoted *, ? or [ and may expand


@dataclass
class Redirect:
    fd: int  # 0 stdin, 1 stdout, 2 stderr, 3 both
    target: str  # a path, or "&1" for 2>&1
    append: bool = False


@dataclass
class Command:
    argv: list[Word] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    redirects: list[Redirect] = field(default_factory=list)


@dataclass
class Step:
    op: str  # how it joins the previous step: "", ";", "&&", "||"
    pipeline: list[Command]


# ---- tokenizer and parser ----------------------------------------------------------------------------


def _tokens(source: str, env: dict[str, str]) -> list[tuple[str, Word]]:
    # ("op", Word(op)) or ("word", Word): quoting decides what is an operator, so shlex is not enough here
    out: list[tuple[str, Word]] = []
    i, n = 0, len(source)
    buf: list[str] = []
    glob = False
    started = False

    def flush() -> None:
        nonlocal buf, glob, started
        if started:
            out.append(("word", Word("".join(buf), glob)))
        buf, glob, started = [], False, False

    def expand(at: int) -> int:
        # $VAR or ${VAR} at source[at] == "$", returns the next index
        nonlocal started
        if at + 1 < n and source[at + 1] == "{":
            end = source.find("}", at + 2)
            if end < 0:
                raise ShellError("unclosed ${")
            buf.append(env.get(source[at + 2 : end], ""))
            started = True
            return end + 1
        if at + 1 < n and source[at + 1] == "(":
            raise ShellError("command substitution $(...) is not supported in the built-in sandbox")
        m = _NAME.match(source, at + 1)
        if m:
            buf.append(env.get(m.group(0), ""))
            started = True
            return m.end()
        if at + 1 < n and source[at + 1] == "?":
            buf.append(env.get("?", "0"))
            started = True
            return at + 2
        buf.append("$")
        started = True
        return at + 1

    while i < n:
        ch = source[i]
        if ch in " \t\n":
            flush()
            i += 1
            continue
        if ch == "#" and not started:
            break  # a comment runs to the end of the line
        if ch == "'":
            end = source.find("'", i + 1)
            if end < 0:
                raise ShellError("unclosed single quote")
            buf.append(source[i + 1 : end])
            started = True
            i = end + 1
            continue
        if ch == '"':
            i += 1
            started = True
            while i < n and source[i] != '"':
                c = source[i]
                if c == "\\" and i + 1 < n and source[i + 1] in '"\\$`':
                    buf.append(source[i + 1])
                    i += 2
                elif c == "$":
                    i = expand(i)
                elif c == "`":
                    raise ShellError("backtick substitution is not supported in the built-in sandbox")
                else:
                    buf.append(c)
                    i += 1
            if i >= n:
                raise ShellError("unclosed double quote")
            i += 1
            continue
        if ch == "\\":
            if i + 1 < n:
                buf.append(source[i + 1])
                started = True
            i += 2
            continue
        if ch == "`":
            raise ShellError("backtick substitution is not supported in the built-in sandbox")
        if ch == "$":
            i = expand(i)
            continue
        if ch == "<" and source.startswith("<<", i):
            raise ShellError("here-docs are not supported in the built-in sandbox, write the file first")
        op = next((o for o in _OPS if source.startswith(o, i)), None)
        # "2>" only counts as an operator at the start of a word
        if op and op[0] in "12" and started:
            op = None
        if op:
            flush()
            out.append(("op", Word(op)))
            i += len(op)
            continue
        if ch in "()&":
            raise ShellError(f"{_UNSUPPORTED[ch]} ({ch!r}) are not supported in the built-in sandbox")
        if ch in "*?[":
            glob = True
        buf.append(ch)
        started = True
        i += 1
    flush()
    return out


def parse(source: str, env: dict[str, str] | None = None) -> list[Step]:
    tokens = _tokens(source, env or {})
    steps: list[Step] = []
    pipeline: list[Command] = [Command()]
    op = ""
    i = 0
    while i < len(tokens):
        kind, word = tokens[i]
        cmd = pipeline[-1]
        if kind == "word":
            # VAR=value before the command name sets its environment
            m = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)=(.*)", word.text, re.DOTALL)
            if m and not cmd.argv:
                cmd.env[m.group(1)] = m.group(2)
            else:
                cmd.argv.append(word)
            i += 1
            continue
        tok = word.text
        if tok in (">", ">>", "<", "2>", "2>>", "&>"):
            if i + 1 >= len(tokens) or tokens[i + 1][0] != "word":
                raise ShellError(f"redirect {tok} needs a file name")
            fd = {">": 1, ">>": 1, "<": 0, "2>": 2, "2>>": 2, "&>": 3}[tok]
            cmd.redirects.append(Redirect(fd, tokens[i + 1][1].text, append=tok.endswith(">>")))
            i += 2
            continue
        if tok in ("2>&1", "1>&2", ">&2"):
            cmd.redirects.append(Redirect(2, "&1") if tok == "2>&1" else Redirect(1, "&2"))
            i += 1
            continue
        if not cmd.argv and not cmd.env:
            raise ShellError(f"syntax error near {tok!r}")
        if tok == "|":
            pipeline.append(Command())
        else:
            steps.append(Step(op, pipeline))
            pipeline, op = [Command()], tok
        i += 1
    last = pipeline[-1]
    if last.argv or last.env:
        steps.append(Step(op, pipeline))
    elif op in ("&&", "||") or len(pipeline) > 1:
        raise ShellError("command missing after an operator")
    return steps


def split_steps(source: str) -> list[tuple[str, str]]:
    # top-level ; && || with quotes respected, so each step is expanded only when it runs ($?, $PWD after cd)
    out: list[tuple[str, str]] = []
    op, start, i, n = "", 0, 0, len(source)
    quote = ""
    while i < n:
        ch = source[i]
        if quote:
            if ch == "\\" and quote == '"':
                i += 2
                continue
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch in "'\"":
            quote = ch
        elif ch == "\\":
            i += 2
            continue
        elif ch == "#" and (i == 0 or source[i - 1] in " \t\n;"):
            break
        elif source.startswith(("&&", "||"), i) or ch in ";\n":
            sep = source[i : i + 2] if source.startswith(("&&", "||"), i) else ";"
            chunk = source[start:i].strip()
            if not chunk:
                if sep == ";" and not out and op == "":
                    start = i + 1
                    i += 1
                    continue
                raise ShellError(f"syntax error near {sep!r}")
            out.append((op, chunk))
            op = sep
            i += len(sep)
            start = i
            continue
        i += 1
    if quote:
        raise ShellError("unclosed quote")
    chunk = source[start:i].strip()
    if chunk:
        out.append((op, chunk))
    elif op in ("&&", "||"):
        raise ShellError("command missing after an operator")
    return out


# ---- execution ---------------------------------------------------------------------------------------


@dataclass
class Result:
    code: int = 0
    out: str = ""
    err: str = ""
    timed_out: bool = False


# python.wasm and pip are run by the sandbox, the shell only routes to them
Runner = Callable[[list[str], str, "Shell", dict[str, str], float], Result]


def _closed(rel: str) -> bool:
    from harness.sandbox.worker import _is_protected_path

    return _is_protected_path(rel) or rel == ".harness" or rel.startswith(".harness/")


class Shell:
    def __init__(self, root: Path, python: Runner, pip: Runner, deadline: float):
        self.root = root.resolve()
        self.cwd = self.root
        self.python = python
        self.pip = pip
        self.deadline = deadline
        self.env: dict[str, str] = {"HOME": WORKSPACE, "PWD": WORKSPACE, "?": "0"}
        self.depth = 0

    # ---- paths ----

    def path(self, raw: str) -> Path:
        # every path stays inside the project; /workspace is its name inside the sandbox
        if raw == WORKSPACE or raw.startswith(WORKSPACE + "/"):
            target = (self.root / raw[len(WORKSPACE) :].lstrip("/")).resolve()
        elif raw.startswith(("/", "~")):
            raise ShellError(f"{raw}: only paths inside the project ({WORKSPACE}) are reachable")
        else:
            target = (self.cwd / raw).resolve()
        if target != self.root and self.root not in target.parents:
            raise ShellError(f"{raw}: path outside the project")
        # keys, git internals, harness state and the config are closed here as in the file tools
        if target != self.root and _closed(target.relative_to(self.root).as_posix()):
            raise ShellError(f"{raw}: protected path")
        return target

    def sandbox_path(self, path: Path) -> str:
        rel = path.relative_to(self.root).as_posix()
        return WORKSPACE if rel == "." else f"{WORKSPACE}/{rel}"

    def show(self, path: Path) -> str:
        # how a path is printed back: relative to cwd when possible
        try:
            return path.relative_to(self.cwd).as_posix() or "."
        except ValueError:
            return self.sandbox_path(path)

    def expand(self, words: list[Word]) -> list[str]:
        args: list[str] = []
        for w in words:
            if w.glob:
                hits = self._glob(w.text)
                args += hits or [w.text]  # no match keeps the word, like bash without nullglob
            else:
                args.append(w.text)
        return args

    def _glob(self, pattern: str) -> list[str]:
        if pattern.startswith("/") and not pattern.startswith(WORKSPACE):
            return []
        base = self.root if pattern.startswith(WORKSPACE) else self.cwd
        rel = pattern[len(WORKSPACE) :].lstrip("/") if pattern.startswith(WORKSPACE) else pattern
        try:
            found = sorted(base.glob(rel))
        except (ValueError, NotImplementedError):
            return []
        out = []
        for p in found:
            if p.name.startswith(".") and not Path(rel).name.startswith("."):
                continue
            r = p.resolve()
            if r == self.root or self.root in r.parents:
                out.append(self.sandbox_path(p) if pattern.startswith(WORKSPACE) else p.relative_to(base).as_posix())
        return out

    # ---- run ----

    def left(self) -> float:
        return self.deadline - time.monotonic()

    def run(self, source: str) -> Result:
        self.depth += 1
        if self.depth > 8:
            raise ShellError("sh -c nested too deep")
        try:
            chunks = split_steps(source)
            for _, chunk in chunks:
                parse(chunk, {})  # syntax errors before anything runs, values are expanded later
            total = Result()
            last = 0
            for op, chunk in chunks:
                if op == "&&" and last != 0 or op == "||" and last == 0:
                    continue
                if self.left() <= 0:
                    total.timed_out, last = True, 124
                    break
                steps = parse(chunk, self.env)
                res = self._pipeline(steps[0].pipeline) if steps else Result()
                total.out += res.out
                total.err += res.err
                if res.code == -1:  # exit builtin
                    total.code = int(self.env.get("__exit", "0"))
                    self.env["?"] = str(total.code)
                    return total
                last = res.code
                self.env["?"] = str(last)
                if res.timed_out:
                    total.timed_out = True
                    break
            total.code = last
            return total
        finally:
            self.depth -= 1

    def _pipeline(self, commands: list[Command]) -> Result:
        data = ""
        err = ""
        res = Result()
        for idx, cmd in enumerate(commands):
            res = self._command(cmd, data)
            err += res.err
            data = res.out
            if res.timed_out:
                break
        return Result(res.code, data, err, res.timed_out)

    def _command(self, cmd: Command, stdin: str) -> Result:
        try:
            for r in cmd.redirects:
                if r.fd == 0:
                    stdin = self._read_file(r.target)
            argv = self.expand(cmd.argv)
            if not argv:
                self.env.update(cmd.env)  # bare VAR=value sets the shell variable
                return Result()
            res = self._dispatch(argv, stdin, cmd.env)
        except ShellError as exc:
            res = Result(1, "", f"{exc}\n")
        except (OSError, UnicodeError) as exc:
            res = Result(1, "", f"{cmd.argv[0].text if cmd.argv else 'sh'}: {exc}\n")
        return self._apply(cmd.redirects, res)

    def _read_file(self, raw: str) -> str:
        if raw == "/dev/null":
            return ""
        return self.path(raw).read_text(encoding="utf-8", errors="replace")

    def _apply(self, redirects: list[Redirect], res: Result) -> Result:
        for r in redirects:
            if r.fd == 2 and r.target == "&1":
                res.out, res.err = res.out + res.err, ""
            elif r.fd == 1 and r.target == "&2":
                res.out, res.err = "", res.err + res.out
            elif r.fd in (1, 2, 3):
                text = {1: res.out, 2: res.err, 3: res.out + res.err}[r.fd]
                if r.target != "/dev/null":
                    try:
                        target = self.path(r.target)
                    except ShellError as exc:
                        return Result(1, "", f"{exc}\n")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with target.open("a" if r.append else "w", encoding="utf-8") as fh:
                        fh.write(text)
                if r.fd in (1, 3):
                    res.out = ""
                if r.fd in (2, 3):
                    res.err = ""
        return res

    def _dispatch(self, argv: list[str], stdin: str, env: dict[str, str]) -> Result:
        name, args = argv[0], argv[1:]
        if name in ("python", "python3") or re.fullmatch(r"python3\.\d+", name):
            if args[:2] == ["-m", "pip"]:
                return self.pip(args[2:], stdin, self, env, self.left())
            return self.python(args, stdin, self, env, self.left())
        if name == "pytest":
            return self.python(["-m", "pytest", *args], stdin, self, env, self.left())
        if name in ("pip", "pip3"):
            return self.pip(args, stdin, self, env, self.left())
        if name in ("sh", "bash"):
            return self._sh(args)
        fn = getattr(self, "_b_" + {"[": "test", ":": "true"}.get(name, name), None)
        if fn is None or name not in BUILTINS:
            hint = "the built-in sandbox has no full Linux; for other tools switch the sandbox to docker or vm"
            return Result(127, "", f"{name}: command not found ({hint}). available: {', '.join(BUILTINS)}\n")
        return fn(args, stdin)

    def _sh(self, args: list[str]) -> Result:
        flags = [a for a in args if a.startswith("-")]
        rest = [a for a in args if not a.startswith("-")]
        if any("c" in f for f in flags) and rest:
            return self.run(rest[0])
        if rest:
            return self.run(self.path(rest[0]).read_text(encoding="utf-8"))
        return Result(2, "", "sh: an interactive shell is not available, use sh -c 'command'\n")

    # ---- builtins: each takes (args, stdin) and returns a Result ----

    def _b_true(self, args: list[str], stdin: str) -> Result:
        return Result()

    def _b_false(self, args: list[str], stdin: str) -> Result:
        return Result(1)

    def _b_exit(self, args: list[str], stdin: str) -> Result:
        self.env["__exit"] = args[0] if args and args[0].isdigit() else self.env.get("?", "0")
        return Result(-1)

    def _b_cd(self, args: list[str], stdin: str) -> Result:
        target = self.path(args[0]) if args and args[0] != "~" else self.root
        if not target.is_dir():
            return Result(1, "", f"cd: {args[0]}: no such directory\n")
        self.cwd = target
        self.env["PWD"] = self.sandbox_path(target)
        return Result()

    def _b_pwd(self, args: list[str], stdin: str) -> Result:
        return Result(0, self.sandbox_path(self.cwd) + "\n")

    def _b_echo(self, args: list[str], stdin: str) -> Result:
        newline, escapes = True, False
        while args and args[0] in ("-n", "-e", "-ne", "-en", "-E"):
            newline = newline and "n" not in args[0]
            escapes = escapes or "e" in args[0]
            args = args[1:]
        text = " ".join(args)
        if escapes:
            text = text.encode("utf-8").decode("unicode_escape", errors="replace")
        return Result(0, text + ("\n" if newline else ""))

    def _b_printf(self, args: list[str], stdin: str) -> Result:
        if not args:
            return Result(1, "", "printf: usage: printf FORMAT [ARG...]\n")
        fmt = args[0].encode("utf-8").decode("unicode_escape", errors="replace")
        values = args[1:]
        specs = len(re.findall(r"%[-+ 0#]*\d*(?:\.\d+)?[sdifx]", fmt))
        if not specs:
            return Result(0, fmt)
        out = ""
        for start in range(0, max(len(values), 1), specs):
            chunk = values[start : start + specs]
            chunk += [""] * (specs - len(chunk))
            conv = []
            for spec, v in zip(re.findall(r"%[-+ 0#]*\d*(?:\.\d+)?([sdifx])", fmt), chunk, strict=False):
                conv.append((float(v or 0) if spec == "f" else int(v or 0)) if spec in "difx" else v)
            out += fmt.replace("%i", "%d") % tuple(conv)
        return Result(0, out)

    def _files_or_stdin(self, args: list[str], stdin: str) -> list[tuple[str, str]]:
        names = [a for a in args if a != "-"] or None
        if not names:
            return [("-", stdin)]
        return [(a, self._read_file(a)) for a in names]

    def _b_cat(self, args: list[str], stdin: str) -> Result:
        out, err, code = "", "", 0
        for raw in [a for a in args if not a.startswith("-") or a == "-"] or ["-"]:
            if raw == "-":
                out += stdin
                continue
            p = self.path(raw)
            if not p.is_file():
                err += f"cat: {raw}: no such file\n"
                code = 1
                continue
            out += p.read_text(encoding="utf-8", errors="replace")
            if len(out) > OUTPUT_CAP:
                return Result(1, out[:OUTPUT_CAP], err + "cat: output cut at 2 MB\n")
        return Result(code, out, err)

    @staticmethod
    def _count(args: list[str], default: int) -> tuple[int, list[str], bool]:
        n, rest, from_start = default, [], False
        i = 0
        while i < len(args):
            a = args[i]
            if a == "-n" and i + 1 < len(args):
                v = args[i + 1]
                from_start = v.startswith("+")
                n = int(v.lstrip("+-"))
                i += 2
                continue
            if re.fullmatch(r"-\d+", a):
                n = int(a[1:])
            elif re.fullmatch(r"-n[+-]?\d+", a):
                from_start = a[2:].startswith("+")
                n = int(a[2:].lstrip("+-"))
            else:
                rest.append(a)
            i += 1
        return n, rest, from_start

    def _b_head(self, args: list[str], stdin: str) -> Result:
        n, rest, _ = self._count(args, 10)
        out = ""
        for _, text in self._files_or_stdin(rest, stdin):
            out += "".join(text.splitlines(keepends=True)[:n])
        return Result(0, out)

    def _b_tail(self, args: list[str], stdin: str) -> Result:
        n, rest, from_start = self._count(args, 10)
        out = ""
        for _, text in self._files_or_stdin(rest, stdin):
            lines = text.splitlines(keepends=True)
            out += "".join(lines[n - 1 :] if from_start else lines[-n:] if n else [])
        return Result(0, out)

    def _b_wc(self, args: list[str], stdin: str) -> Result:
        flags = "".join(a[1:] for a in args if a.startswith("-") and a != "-") or "lwc"
        files = [a for a in args if not a.startswith("-") or a == "-"]
        rows = []
        for name, text in self._files_or_stdin(files, stdin):
            parts = []
            if "l" in flags:
                parts.append(str(text.count("\n")))
            if "w" in flags:
                parts.append(str(len(text.split())))
            if "c" in flags or "m" in flags:
                parts.append(str(len(text.encode("utf-8")) if "c" in flags else len(text)))
            rows.append(" ".join(parts) + ("" if name == "-" else f" {name}"))
        return Result(0, "\n".join(rows) + "\n")

    def _b_grep(self, args: list[str], stdin: str) -> Result:
        opts: set[str] = set()
        pattern: str | None = None
        files: list[str] = []
        i = 0
        while i < len(args):
            a = args[i]
            if a == "-e" and i + 1 < len(args):
                pattern = args[i + 1]
                i += 2
                continue
            if a.startswith("--include="):
                opts.add("include:" + a.split("=", 1)[1])
            elif a.startswith("-") and len(a) > 1 and not a.startswith("--"):
                opts.update(a[1:])
            elif pattern is None:
                pattern = a
            else:
                files.append(a)
            i += 1
        if pattern is None:
            return Result(2, "", "grep: usage: grep [-inrvclEF] PATTERN [FILE...]\n")
        flags = re.IGNORECASE if "i" in opts else 0
        try:
            rx = re.compile(re.escape(pattern) if "F" in opts else _bre_to_re(pattern, "E" in opts), flags)
        except re.error as exc:
            return Result(2, "", f"grep: bad pattern: {exc}\n")
        include = next((o.split(":", 1)[1] for o in opts if o.startswith("include:")), "")
        sources: list[tuple[str, str]] = []
        if not files:
            sources = [("-", stdin)] if "r" not in opts and "R" not in opts else self._walk_text(".", include)
        else:
            for f in files:
                p = self.path(f)
                if p.is_dir():
                    if "r" not in opts and "R" not in opts:
                        return Result(2, "", f"grep: {f}: is a directory\n")
                    sources += self._walk_text(f, include)
                elif p.is_file():
                    sources.append((f, p.read_text(encoding="utf-8", errors="replace")))
                else:
                    return Result(2, "", f"grep: {f}: no such file\n")
        many = len(sources) > 1 or "r" in opts or "R" in opts
        out: list[str] = []
        hits_total = 0
        for name, text in sources:
            hits = 0
            for no, line in enumerate(text.splitlines(), 1):
                found = bool(rx.search(line)) != ("v" in opts)
                if not found:
                    continue
                hits += 1
                if "l" in opts or "c" in opts or "q" in opts:
                    continue
                prefix = (f"{name}:" if many else "") + (f"{no}:" if "n" in opts else "")
                out.append(prefix + line)
            hits_total += hits
            if "l" in opts and hits:
                out.append(name)
            if "c" in opts:
                out.append((f"{name}:" if many else "") + str(hits))
            if sum(len(x) for x in out) > OUTPUT_CAP:
                break
        text = "" if "q" in opts else "\n".join(out) + ("\n" if out else "")
        return Result(0 if hits_total else 1, text)

    def _walk_text(self, raw: str, include: str) -> list[tuple[str, str]]:
        base = self.path(raw)
        found = []
        for p in sorted(base.rglob("*")):
            if any(part in (".git", "__pycache__", "node_modules", ".harness") for part in p.relative_to(base).parts):
                continue
            if not p.is_file() or (include and not fnmatch.fnmatch(p.name, include)):
                continue
            # a file symlink may lead out of the project or to a closed file: rglob does not check that
            real = p.resolve()
            if (real != self.root and self.root not in real.parents) or _closed(real.relative_to(self.root).as_posix()):
                continue
            try:
                data = p.read_bytes()
            except OSError:
                continue
            if b"\0" in data[:4096] or len(data) > 2_000_000:
                continue
            found.append((self.show(p), data.decode("utf-8", errors="replace")))
        return found

    def _b_ls(self, args: list[str], stdin: str) -> Result:
        flags = "".join(a[1:] for a in args if a.startswith("-"))
        paths = [a for a in args if not a.startswith("-")] or ["."]
        out, err, code = [], "", 0
        for raw in paths:
            p = self.path(raw)
            if not p.exists():
                err += f"ls: {raw}: no such file or directory\n"
                code = 2
                continue
            entries = sorted(p.iterdir(), key=lambda e: e.name) if p.is_dir() else [p]
            if "a" not in flags and "A" not in flags:
                entries = [e for e in entries if not e.name.startswith(".")]
            if len(paths) > 1 and p.is_dir():
                out.append(f"{raw}:")
            for e in entries:
                if "l" in flags:
                    kind = "d" if e.is_dir() else "-"
                    size = e.stat().st_size if e.is_file() else 0
                    out.append(f"{kind} {size:>10} {e.name}{'/' if e.is_dir() else ''}")
                else:
                    out.append(e.name + ("/" if "F" in flags and e.is_dir() else ""))
        return Result(code, "\n".join(out) + ("\n" if out else ""), err)

    def _b_find(self, args: list[str], stdin: str) -> Result:
        roots: list[str] = []
        i = 0
        while i < len(args) and not args[i].startswith("-"):
            roots.append(args[i])
            i += 1
        name = iname = kind = None
        maxdepth = None
        while i < len(args):
            a, v = args[i], args[i + 1] if i + 1 < len(args) else None
            if a in ("-name", "-iname", "-type", "-maxdepth") and v is None:
                return Result(1, "", f"find: {a} needs a value\n")
            if a == "-name":
                name = v
            elif a == "-iname":
                iname = v
            elif a == "-type":
                kind = v
            elif a == "-maxdepth":
                maxdepth = int(v or 0)
            elif a in ("-print",):
                i += 1
                continue
            else:
                return Result(1, "", f"find: {a} is not supported (use -name, -iname, -type f|d, -maxdepth)\n")
            i += 2
        out = []
        for raw in roots or ["."]:
            base = self.path(raw)
            items = [base, *sorted(base.rglob("*"))] if base.is_dir() else [base]
            for p in items:
                rel = p.relative_to(base).parts
                if ".git" in rel:
                    continue
                if maxdepth is not None and len(rel) > maxdepth:
                    continue
                if kind == "f" and not p.is_file() or kind == "d" and not p.is_dir():
                    continue
                if name and not fnmatch.fnmatchcase(p.name, name):
                    continue
                if iname and not fnmatch.fnmatch(p.name.lower(), iname.lower()):
                    continue
                shown = raw.rstrip("/") + ("/" + "/".join(rel) if rel else "")
                out.append(shown)
        return Result(0, "\n".join(out) + ("\n" if out else ""))

    def _b_sort(self, args: list[str], stdin: str) -> Result:
        flags = "".join(a[1:] for a in args if a.startswith("-"))
        lines = []
        for _, text in self._files_or_stdin([a for a in args if not a.startswith("-")], stdin):
            lines += text.splitlines()
        if "n" in flags:
            def key(s: str) -> float:
                m = re.match(r"\s*-?\d+(\.\d+)?", s)
                return float(m.group(0)) if m else 0.0
            lines.sort(key=key, reverse="r" in flags)
        else:
            lines.sort(reverse="r" in flags)
        if "u" in flags:
            lines = list(dict.fromkeys(lines))
        return Result(0, "\n".join(lines) + ("\n" if lines else ""))

    def _b_uniq(self, args: list[str], stdin: str) -> Result:
        count = "-c" in args
        out: list[tuple[int, str]] = []
        for _, text in self._files_or_stdin([a for a in args if not a.startswith("-")], stdin):
            for line in text.splitlines():
                if out and out[-1][1] == line:
                    out[-1] = (out[-1][0] + 1, line)
                else:
                    out.append((1, line))
        rows = [f"{n:>7} {s}" if count else s for n, s in out]
        return Result(0, "\n".join(rows) + ("\n" if rows else ""))

    def _b_mkdir(self, args: list[str], stdin: str) -> Result:
        parents = any(a.startswith("-") and "p" in a for a in args)
        for raw in [a for a in args if not a.startswith("-")]:
            p = self.path(raw)
            if p.exists() and not parents:
                return Result(1, "", f"mkdir: {raw}: already exists\n")
            p.mkdir(parents=parents, exist_ok=parents)
        return Result()

    def _b_rm(self, args: list[str], stdin: str) -> Result:
        flags = "".join(a[1:] for a in args if a.startswith("-"))
        err, code = "", 0
        for raw in [a for a in args if not a.startswith("-")]:
            p = self.path(raw)
            if p == self.root:
                return Result(1, "", "rm: refusing to remove the project root\n")
            if p.is_dir() and not p.is_symlink():
                if "r" not in flags and "R" not in flags:
                    err += f"rm: {raw}: is a directory\n"
                    code = 1
                    continue
                shutil.rmtree(p)
            elif p.exists() or p.is_symlink():
                p.unlink()
            elif "f" not in flags:
                err += f"rm: {raw}: no such file\n"
                code = 1
        return Result(code, "", err)

    def _copy_or_move(self, args: list[str], move: bool) -> Result:
        flags = "".join(a[1:] for a in args if a.startswith("-"))
        paths = [a for a in args if not a.startswith("-")]
        if len(paths) < 2:
            return Result(1, "", f"{'mv' if move else 'cp'}: need a source and a target\n")
        *sources, target_raw = paths
        target = self.path(target_raw)
        if len(sources) > 1 and not target.is_dir():
            return Result(1, "", f"{target_raw}: not a directory\n")
        for raw in sources:
            src = self.path(raw)
            if not src.exists():
                return Result(1, "", f"{raw}: no such file\n")
            dest = target / src.name if target.is_dir() else target
            if move:
                shutil.move(str(src), str(dest))
            elif src.is_dir():
                if "r" not in flags and "R" not in flags and "a" not in flags:
                    return Result(1, "", f"cp: {raw} is a directory (use -r)\n")
                shutil.copytree(src, dest, dirs_exist_ok=True)
            else:
                shutil.copy2(src, dest)
        return Result()

    def _b_cp(self, args: list[str], stdin: str) -> Result:
        return self._copy_or_move(args, move=False)

    def _b_mv(self, args: list[str], stdin: str) -> Result:
        return self._copy_or_move(args, move=True)

    def _b_touch(self, args: list[str], stdin: str) -> Result:
        for raw in [a for a in args if not a.startswith("-")]:
            p = self.path(raw)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.touch()
        return Result()

    def _b_test(self, args: list[str], stdin: str) -> Result:
        if args and args[-1] == "]":
            args = args[:-1]
        negate = bool(args) and args[0] == "!"
        if negate:
            args = args[1:]
        if len(args) == 2 and args[0] in ("-f", "-d", "-e", "-s", "-z", "-n"):
            op, v = args
            if op == "-z":
                ok = v == ""
            elif op == "-n":
                ok = v != ""
            else:
                p = self.path(v)
                ok = {"-f": p.is_file, "-d": p.is_dir, "-e": p.exists, "-s": lambda: p.is_file() and p.stat().st_size > 0}[op]()
        elif len(args) == 3 and args[1] in ("=", "==", "!="):
            ok = (args[0] == args[2]) != (args[1] == "!=")
        elif len(args) == 3 and args[1] in ("-eq", "-ne", "-lt", "-le", "-gt", "-ge"):
            a, b = int(args[0]), int(args[2])
            ok = {"-eq": a == b, "-ne": a != b, "-lt": a < b, "-le": a <= b, "-gt": a > b, "-ge": a >= b}[args[1]]
        elif len(args) == 1:
            ok = args[0] != ""
        else:
            return Result(2, "", "test: supported: -f -d -e -s -z -n, = != and -eq -ne -lt -le -gt -ge\n")
        return Result(0 if ok != negate else 1)

    def _b_which(self, args: list[str], stdin: str) -> Result:
        out = [f"/usr/bin/{a}" for a in args if a in BUILTINS]
        return Result(0 if len(out) == len(args) else 1, "\n".join(out) + ("\n" if out else ""))

    def _b_env(self, args: list[str], stdin: str) -> Result:
        shown = {k: v for k, v in self.env.items() if not k.startswith("__") and k != "?"}
        return Result(0, "".join(f"{k}={v}\n" for k, v in sorted(shown.items())))

    def _b_sleep(self, args: list[str], stdin: str) -> Result:
        wanted = float(args[0]) if args else 0.0
        time.sleep(max(0.0, min(wanted, self.left())))
        return Result(124 if wanted > self.left() else 0, timed_out=wanted > self.left())


def _bre_to_re(pattern: str, extended: bool) -> str:
    # grep without -E: \| \( \) \+ \? are the operators, bare ones are literal
    if extended:
        return pattern
    out = []
    i = 0
    while i < len(pattern):
        c = pattern[i]
        if c == "\\" and i + 1 < len(pattern) and pattern[i + 1] in "|()+?{}":
            out.append(pattern[i + 1])
            i += 2
            continue
        if c in "|()+?{}":
            out.append("\\" + c)
        else:
            out.append(c)
        i += 1
    return "".join(out)
