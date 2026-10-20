"""spike: run CPython and pytest inside a WebAssembly sandbox (wasmtime), no Docker, no admin rights.
usage: python scripts/spikes/wasi_python_spike.py <dir with python-3.12.0.wasm, wasi-lib/usr/local, wasi-site>
see docs/SANDBOX_WASI.md for where the assets come from and what was measured."""
import sys, time, threading, tempfile, os
from pathlib import Path
import wasmtime
from wasmtime import Engine, Store, Module, Linker, WasiConfig, Config

D = Path(sys.argv[1])
WASM = D / "python-3.12.0.wasm"
LIB = D / "wasi-lib" / "usr" / "local"         # holds lib/python3.12
SITE = D / "wasi-site"

cfg = Config(); cfg.epoch_interruption = True
engine = Engine(cfg)
t0 = time.time()
module = Module.from_file(engine, str(WASM))
print(f"module compiled in {time.time()-t0:.1f}s")

def run_py(workdir: Path, code: str, args=(), timeout_s=60, mem_mb=512):
    out = tempfile.NamedTemporaryFile(delete=False); err = tempfile.NamedTemporaryFile(delete=False)
    out.close(); err.close()
    linker = Linker(engine); linker.define_wasi()
    store = Store(engine)
    store.set_limits(memory_size=mem_mb * 1024 * 1024)
    store.set_epoch_deadline(1)
    wasi = WasiConfig()
    wasi.argv = ["python", "-c", code, *args]
    wasi.env = [("PYTHONHOME", "/usr/local"), ("PYTHONPATH", "/site"), ("PYTHONDONTWRITEBYTECODE", "1")]
    wasi.preopen_dir(str(LIB), "/usr/local")       # stdlib, read-mostly
    wasi.preopen_dir(str(SITE), "/site")           # pytest etc
    wasi.preopen_dir(str(workdir), "/workspace")   # the only writable project dir
    wasi.stdout_file = out.name; wasi.stderr_file = err.name
    store.set_wasi(wasi)
    timer = threading.Timer(timeout_s, engine.increment_epoch); timer.start()
    code_ = 0; started = time.time()
    try:
        inst = linker.instantiate(store, module)
        inst.exports(store)["_start"](store)
    except wasmtime.ExitTrap as e:
        code_ = e.code
    except wasmtime.Trap as e:
        code_ = 124 if "interrupt" in str(e).lower() else 1
        Path(err.name).write_text(Path(err.name).read_text() + f"\n[trap] {str(e)[:200]}")
    finally:
        timer.cancel()
    return code_, Path(out.name).read_text(), Path(err.name).read_text(), time.time() - started

work = Path(tempfile.mkdtemp(prefix="wasi-work-"))
(work / "greet.py").write_text("def greet(name):\n    return f'Hello, {name}!'\n")
(work / "test_greet.py").write_text("from greet import greet\n\ndef test_greet():\n    assert greet('World') == 'Hello, World!'\n")
(work / "secret_probe.py").write_text("import os\nprint('visible dirs:', [d for d in ('/workspace','/usr/local','/site','/etc','/Users','/tmp') if os.path.exists(d)])\ntry:\n    open('/etc/passwd').read(); print('READ /etc/passwd')\nexcept Exception as e: print('blocked /etc/passwd:', type(e).__name__)\ntry:\n    import socket; s=socket.socket(); s.connect(('1.1.1.1',80)); print('NETWORK OK')\nexcept Exception as e: print('network blocked:', type(e).__name__)\ntry:\n    import subprocess; subprocess.run(['ls']); print('SUBPROCESS OK')\nexcept Exception as e: print('subprocess blocked:', type(e).__name__)\n")

def show(title, res):
    code, out, err, dt = res
    print(f"\n== {title}: exit {code} in {dt:.1f}s"); print(out.strip()[-500:]); 
    if err.strip(): print("stderr:", err.strip()[-300:])

PRE = "import os,sys;os.chdir('/workspace');sys.path.insert(0,'/workspace');"
show("hello", run_py(work, "import sys;print(sys.version.split()[0], sys.platform)"))
show("unittest", run_py(work, PRE + "import unittest,test_greet;print('ok')"))
show("pytest", run_py(work, PRE + "import pytest;sys.exit(pytest.main(['-q','-s','-p','no:cacheprovider','-p','no:faulthandler','-p','no:logging','/workspace']))", timeout_s=120))
show("isolation probe", run_py(work, PRE + "exec(open('/workspace/secret_probe.py').read())"))
(work / "loop.py").write_text("while True: pass\n")
show("infinite loop (timeout 3s)", run_py(work, PRE + "exec(open('/workspace/loop.py').read())", timeout_s=3))
