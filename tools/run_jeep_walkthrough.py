"""Launch the isolated two-client Jeep walkthrough. Run as a module from the repository."""

import argparse
import asyncio
import json
import math
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack, closing
from pathlib import Path

from distributed.access import AccessStore
from distributed.catalog import load_catalog
from distributed.collision import InvalidCollision
from distributed.protocol import encode, message, read_frame
from distributed.replica import Replica
from distributed.stations import transform
from distributed.tls import RuntimeTLS
from tools.ptc_local_tls import provision

ROOT = Path(__file__).resolve().parents[1]
# West and east of the authored Jeep, facing its respective door.
WALKTHROUGH_SPAWNS = {
    0: ((81.77, 0.0, 4750.158), 90),
    1: ((85.77, 0.0, 4750.158), -90),
}


def set_recovered_spawns(registry):
    """Move the two walkthrough starts beside the recovered Jeep when both are safe."""
    jeep = registry.objects["hangar-jeep"]
    station = jeep.definition["stations"][0]
    center = jeep.state["position"]
    placements = []
    try:
        for name in ("Exit.R", "Exit.L"):
            x, y, z = station["exits"][name]
            point = transform(jeep.state, (math.copysign(2.0, x), y, z))
            if not registry.collision.contains(point):
                return
            point[1] = registry.collision.floor(point)
            registry.collision.validate_spawn(point, registry.collision_state)
            yaw = math.degrees(math.atan2(center[0] - point[0], center[2] - point[2]))
            placements.append((point, yaw))
    except InvalidCollision:
        return
    for slot, (point, yaw) in enumerate(placements):
        registry.spawns[slot] = point
        registry.spawn_headings[slot] = yaw


def stop(process):
    if process.poll() is None:
        process.send_signal(signal.SIGINT)
        try:
            process.wait(timeout=4)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def start(stack, log, program, *args):
    out = stack.enter_context(log.open("w", encoding="utf-8"))
    process = subprocess.Popen(
        [sys.executable, "-u", program, *map(str, args)],
        cwd=ROOT,
        stdout=out,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    stack.callback(stop, process)
    return process


def ready_port(server, log):
    deadline = time.monotonic() + 12
    while server.poll() is None and time.monotonic() < deadline:
        for line in log.read_text().splitlines():
            if line.startswith("READY "):
                return json.loads(line[6:])["port"]
        time.sleep(0.05)
    raise RuntimeError(f"Coordinator did not become ready. See {log}")


async def inspect_final(port, config):
    tls = RuntimeTLS.load(config, server=False)
    compatibility, catalog = load_catalog()
    async with asyncio.timeout(8):
        reader, writer = await asyncio.open_connection(
            "127.0.0.1", port, ssl=tls.context, server_hostname=tls.server_name
        )
        try:
            tls.peer(writer, client=False)
            writer.write(encode(message("hello", compatibility=compatibility)))
            await writer.drain()
            welcome, _ = await read_frame(reader)
            snapshot, _ = await read_frame(reader)
            if welcome["type"] != "welcome" or snapshot["type"] != "snapshot":
                raise RuntimeError(f"Observer could not read snapshot: {welcome['type']}")
            replica = Replica(catalog)
            replica.initialize(snapshot)
            writer.write(encode(message("disconnect")))
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()
    return replica.objects["hangar-jeep"]


def launch_coordinator(stack, log, private, *options):
    server = start(
        stack,
        log,
        "-m",
        "tools.run_jeep_walkthrough",
        "--coordinator",
        "--tls-config",
        private / "server/tls.json",
        "--identity-store",
        private / "identity.sqlite3",
        "--bind",
        "127.0.0.1",
        "--port",
        0,
        *options,
    )
    return server, ready_port(server, log)


def run_clients(stack, logs, private, server, port, suffix=""):
    clients = [
        start(
            stack,
            logs / f"client-{label}{suffix}.log",
            "client.py",
            "--tls-config",
            private / folder / "tls.json",
            "--host",
            "127.0.0.1",
            "--port",
            port,
        )
        for label, folder in (("a", "client"), ("b", "client-2"))
    ]
    while server.poll() is None and any(client.poll() is None for client in clients):
        if any(client.poll() not in (None, 0) for client in clients):
            raise RuntimeError(f"A graphical client failed. See {logs}")
        time.sleep(0.2)
    if server.poll() is not None or any(client.returncode != 0 for client in clients):
        raise RuntimeError(f"A walkthrough process failed. See {logs}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--restart", action="store_true", help="Run the parked recovery walkthrough"
    )
    args = parser.parse_args()
    logs = Path(tempfile.mkdtemp(prefix="ptc-jeep-evidence-"))
    print(f"Local revision and accounting logs are in {logs}", flush=True)
    with tempfile.TemporaryDirectory(prefix="ptc-jeep-tls-") as directory, ExitStack() as stack:
        private = Path(directory)
        provision(private, ("CHAR-000", "NPC-001", None))
        store = private / "identity.sqlite3"
        recovery = private / "recovery.sqlite3"
        observer = private / "client-3/tls.json"
        try:
            options = ("--checkpoint-store", recovery) if args.restart else ()
            if args.restart:
                print(
                    "Phase 1: Drive, set the parking brake, exit the Jeep and close both windows.",
                    flush=True,
                )
            server, port = launch_coordinator(
                stack,
                logs / "server.log",
                private,
                *options,
                *(("--initialize-checkpoint-store",) if args.restart else ()),
            )
            run_clients(stack, logs, private, server, port)
            jeep = asyncio.run(inspect_final(port, observer))
            if args.restart:
                with closing(sqlite3.connect(recovery.as_uri() + "?mode=ro", uri=True)) as db:
                    saved = db.execute(
                        "SELECT placement, generation FROM objects WHERE world_object = ?",
                        (jeep["id"],),
                    ).fetchone()
                state = jeep["state"]
                if (
                    saved is None
                    or jeep.get("occupancy")
                    or jeep.get("quarantined")
                    or json.loads(saved[0])["position"] != state["position"]
                ):
                    raise RuntimeError("The final parked Jeep has no committed checkpoint")
                print(
                    f"Checkpoint generation {saved[1]} committed at {state['position']}.",
                    flush=True,
                )
                stop(server)
                if server.returncode:
                    raise RuntimeError(f"Coordinator shutdown failed. See {logs}")
                server, port = launch_coordinator(
                    stack, logs / "server-restart.log", private, *options
                )
                recovered = asyncio.run(inspect_final(port, observer))
                if (
                    recovered["state"]["position"] != state["position"]
                    or any(
                        not math.isclose(a, b, abs_tol=1e-9)
                        for a, b in zip(
                            recovered["state"]["orientation"], state["orientation"], strict=True
                        )
                    )
                    or recovered["authority"] is not None
                    or recovered.get("occupancy")
                    or recovered.get("quarantined")
                    or recovered["epoch"] != 0
                ):
                    raise RuntimeError("Restarted Jeep does not match its parked checkpoint")
                (logs / "restart-snapshot.json").write_text(json.dumps(recovered, indent=2) + "\n")
                print(
                    "Phase 2: The coordinator restored the Jeep. Re-enter and drive it, then "
                    "park and exit before closing both windows.",
                    flush=True,
                )
                run_clients(stack, logs, private, server, port, suffix="-restart")
                jeep = asyncio.run(inspect_final(port, observer))
            grants = {}
            for event in AccessStore(store, "local").events():
                if event["object"] == jeep["id"] and event["event"] in (
                    "simulation_grant_created",
                    "simulation_grant_ended",
                ):
                    grants.setdefault(event["grant"], []).append(event["event"])
            final = {
                "revision": jeep["revision"],
                "state": jeep["state"],
                "occupant": jeep.get("occupancy"),
                "authority": jeep["authority"],
                "quarantined": jeep.get("quarantined", False),
                "grant_accounting": grants,
            }
            (logs / "final-snapshot.json").write_text(json.dumps(final, indent=2) + "\n")
            print(json.dumps(final, indent=2), flush=True)
            if (
                final["occupant"]
                or final["authority"]
                or final["quarantined"]
                or sorted(grants.values())
                != [["simulation_grant_created", "simulation_grant_ended"]] * 2
            ):
                print("Walkthrough incomplete. Expected two ended grants and a vacant parked Jeep.")
            print("Coordinator remains live. Press Ctrl+C to stop it.", flush=True)
            server.wait()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    if sys.argv[1:2] == ["--coordinator"]:
        from server import main as coordinator

        coordinator(
            sys.argv[2:],
            spawn_overrides=WALKTHROUGH_SPAWNS,
            recovered_spawns=set_recovered_spawns,
        )
    else:
        main()
