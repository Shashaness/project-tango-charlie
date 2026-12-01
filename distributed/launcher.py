"""Supervise the same dedicated server and network client used for LAN tests."""

import json
import selectors
import signal
import subprocess
import sys
from pathlib import Path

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


def run_single_player(startup_timeout=10):
    previous = signal.signal(signal.SIGTERM, interrupt)
    server = client = None
    try:
        server = subprocess.Popen(
            [sys.executable, str(ROOT / "server.py"), "--port", "0"],
            stdout=subprocess.PIPE,
            text=True,
        )
        port = ready_port(server, startup_timeout)
        client = subprocess.Popen([sys.executable, str(ROOT / "client.py"), "--port", str(port)])
        while True:
            try:
                return client.wait(timeout=0.25)
            except subprocess.TimeoutExpired:
                if server.poll() is not None:
                    raise RuntimeError("Local server exited while the client was running")
    except KeyboardInterrupt:
        return 130
    finally:
        signal.signal(signal.SIGTERM, previous)
        stop(client, signal.SIGINT)
        if server is not None:
            stop(server, signal.SIGTERM)
            server.stdout.close()
