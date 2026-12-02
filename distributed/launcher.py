"""Supervise the same dedicated server and network client used for LAN tests."""

import json
import os
import selectors
import signal
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .protocol import VERSION

ROOT = Path(__file__).resolve().parents[1]


def ready_port(process, timeout):
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        if not selector.select(timeout):
            raise TimeoutError("Local server did not become ready")
    line = process.stdout.readline(2048)
    if not line.startswith("READY "):
        raise RuntimeError("Local server exited or failed before readiness")
    info = json.loads(line[6:])
    port = info.get("port") if isinstance(info, dict) else None
    if port is None or info.get("v") != VERSION or type(port) is not int or not 1 <= port <= 65535:
        raise RuntimeError("Local server advertised invalid readiness")
    print(line.rstrip(), flush=True)
    return port


def stop(process, sig):
    if process is None or process.poll() is not None:
        return
    try:
        process.send_signal(sig)
        process.wait(timeout=5)
    except ProcessLookupError:
        process.wait()
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def interrupt(_sig, _frame):
    raise KeyboardInterrupt


def provision_local(directory, timeout):
    default_python = Path.home() / ".ptc-pki-venv" / "bin" / "python"
    admin_python = os.environ.get("PTC_PKI_PYTHON") or (
        str(default_python) if default_python.is_file() else sys.executable
    )
    if not Path(admin_python).is_absolute():
        raise ValueError("PTC_PKI_PYTHON must be an absolute interpreter path")
    try:
        subprocess.run(
            [admin_python, "-m", "tools.ptc_local_tls", str(directory)],
            cwd=Path(__file__).resolve().parents[1],
            check=True,
            timeout=timeout,
            capture_output=True,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError(
            "Local TLS provisioning failed. Install requirements-pki.txt in the admin "
            "environment and set PTC_PKI_PYTHON to its absolute Python path."
        ) from error


def run_single_player(startup_timeout=10):
    previous = signal.signal(signal.SIGTERM, interrupt)
    try:
        with TemporaryDirectory(prefix="ptc-local-tls-") as directory:
            directory = Path(directory)
            provision_local(directory, startup_timeout)
            return run_children(directory, startup_timeout)
    except KeyboardInterrupt:
        return 130
    finally:
        signal.signal(signal.SIGTERM, previous)


def run_children(directory, timeout):
    server = client = None
    try:
        server = subprocess.Popen(
            [
                sys.executable,
                str(ROOT / "server.py"),
                "--port",
                "0",
                "--tls-config",
                str(directory / "server" / "tls.json"),
                "--identity-store",
                str(directory / "identity.sqlite3"),
            ],
            stdout=subprocess.PIPE,
            text=True,
        )
        port = ready_port(server, timeout)
        client = subprocess.Popen(
            [
                sys.executable,
                str(ROOT / "client.py"),
                "--port",
                str(port),
                "--tls-config",
                str(directory / "client" / "tls.json"),
            ],
        )
        while True:
            try:
                return client.wait(timeout=0.25)
            except subprocess.TimeoutExpired:
                if server.poll() is not None:
                    raise RuntimeError("Local server exited while the client was running")
    finally:
        stop(client, signal.SIGINT)
        if server is not None:
            stop(server, signal.SIGTERM)
            server.stdout.close()
