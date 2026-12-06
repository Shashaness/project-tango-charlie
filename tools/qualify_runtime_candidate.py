"""Qualify the production coordinator on ephemeral loopback with disposable stores."""

import argparse
import asyncio
import hashlib
import json
import platform
import signal
import sqlite3
import sys
from collections import Counter
from pathlib import Path

from distributed.replica import Replica
from tools import check_network_capacity as capacity

SHORT = ((1, 12), (2, 12), (7, 12), (7, 24), (10, 12), (13, 12), (16, 12))
SUSTAINED = ((7, 300), (16, 1800))


def digest(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


class MeasuredReplica(Replica):
    applied = 0

    def apply(self, frame):
        revision = self.revision
        super().apply(frame)
        if frame["type"] == "state" and self.revision > revision:
            self.applied += 1


class Qualification:
    def __init__(self, raw_log):
        self.raw_log = raw_log

    def command(self, folder):
        self.snapshot = folder / "canonical.json"
        return [
            "-m",
            "tools.qualify_runtime_candidate",
            "--coordinator",
            str(self.snapshot),
            "--checkpoint-store",
            str(folder / "recovery.sqlite3"),
            "--initialize-checkpoint-store",
        ]

    @staticmethod
    def observer_replica():
        return MeasuredReplica(capacity.load_catalog()[1])

    @staticmethod
    def sql(stdout):
        return next(json.loads(line[4:]) for line in stdout if line.startswith("SQL "))

    async def converge(self, process, workers, observers, replicas, suspended):
        # Existing pending publications and acknowledgements drain while clients stay connected.
        await asyncio.sleep(0.25)
        deadline = asyncio.get_running_loop().time() + 5
        while asyncio.get_running_loop().time() < deadline:
            self.snapshot.unlink(missing_ok=True)
            process.send_signal(signal.SIGUSR1)
            while not self.snapshot.exists():
                if process.returncode is not None or asyncio.get_running_loop().time() >= deadline:
                    raise RuntimeError("Coordinator canonical snapshot unavailable")
                await asyncio.sleep(0.02)
            canonical = json.loads(self.snapshot.read_text())
            rows = {row["id"]: row for row in canonical["objects"]}

            for task in observers:
                if task.done():
                    task.result()
                    raise RuntimeError("Observer disconnected before convergence")
            results = []
            for index, worker in enumerate(workers):
                # A seven-session row deliberately suspends one controller during the run.
                if index == 0 and suspended and worker.failure and worker.avatar not in rows:
                    continue
                with worker.lock:
                    own = rows.get(worker.avatar)
                    other = {
                        key: row
                        for key, row in worker.replica.objects.items()
                        if key != worker.avatar
                    }
                    expected = {key: row for key, row in rows.items() if key != worker.avatar}
                    accepted = worker.prediction.accepted
                    exact = (
                        not worker.failure
                        and own is not None
                        and other == expected
                        and worker.accepted_state == own["state"]
                        and accepted
                        == (own["state"]["sequence"], own["state"]["tick"], own["revision"])
                    )
                    results.append(
                        {
                            "role": "controller",
                            "converged": exact,
                            "remote_sha256": digest(other),
                            "accepted": accepted,
                            "owner_state_sha256": digest(worker.accepted_state),
                            "applied_state_frames": worker.routed,
                        }
                    )
            results.extend(
                {
                    "role": "observer",
                    "converged": replica.objects == rows,
                    "replica_sha256": digest(replica.objects),
                    "applied_state_frames": replica.applied,
                }
                for replica in replicas
            )
            expected_count = len(workers) + len(replicas) - int(suspended)
            if len(results) == expected_count and all(result["converged"] for result in results):
                return {
                    "revision": canonical["revision"],
                    "canonical_sha256": digest(rows),
                    "objects": len(rows),
                    "clients": results,
                    "expected_suspended_controllers": len(workers) + len(replicas) - len(results),
                    "confirmed_remote_state_applications": sum(
                        result["applied_state_frames"] for result in results
                    ),
                }
            await asyncio.sleep(0.15)
        raise RuntimeError(f"Replica convergence timed out: {results}")


def coordinator(snapshot, argv):
    # The probe is confined to the disposable runner. Production uses its normal entry point.
    from distributed.server import WorldServer
    from server import main

    original_init = WorldServer.__init__
    original_connect = sqlite3.connect
    counts = Counter()

    def trace(statement):
        operation = statement.split(maxsplit=1)[0].upper()
        counts[operation] += 1

    def connect(*args, **kwargs):
        connection = original_connect(*args, **kwargs)
        connection.set_trace_callback(trace)
        counts["connection_opens"] += 1
        return connection

    def init(world, *args, **kwargs):
        original_init(world, *args, **kwargs)

        def snapshot_world():
            revision, objects = world.registry.snapshot()
            temporary = snapshot.with_suffix(".tmp")
            temporary.write_text(json.dumps({"revision": revision, "objects": objects}))
            temporary.replace(snapshot)

        asyncio.get_running_loop().add_signal_handler(signal.SIGUSR1, snapshot_world)

    WorldServer.__init__ = init
    sqlite3.connect = connect
    try:
        main(argv)
    finally:
        print("SQL " + json.dumps(counts), flush=True)


async def trial(output, count, duration):
    raw_log = output.with_name(f"{output.stem}-{count}-{duration}.server.log")
    row = {
        "platform": platform.system(),
        "controllers": min(count, 7),
        "observers": max(0, count - 7),
        "seconds": duration,
        "server_log": raw_log.name,
    }
    try:
        result = await capacity.run(count, duration, qualification=Qualification(raw_log))
        row["result"] = result
        capacity.check_sustained(result)
        if result["final"]["checkpoints"]["failures"]:
            raise RuntimeError("Recovery-store checkpoint failure")
    except Exception as exc:
        row.update(status="failed", error=f"{type(exc).__name__}: {exc}")
    else:
        row["status"] = "passed"
    with output.open("a") as stream:
        stream.write(json.dumps(row) + "\n")
    return row["status"] == "passed"


async def matrix(output):
    with output.open("x"):
        pass
    passed = [await trial(output, count, duration) for count, duration in SHORT]
    for count, duration in SUSTAINED:
        if all(passed):
            passed.append(await trial(output, count, duration))
        else:
            with output.open("a") as stream:
                stream.write(
                    json.dumps(
                        {
                            "platform": platform.system(),
                            "controllers": min(count, 7),
                            "observers": max(0, count - 7),
                            "seconds": duration,
                            "status": "gated",
                        }
                    )
                    + "\n"
                )


if __name__ == "__main__":
    if sys.argv[1:2] == ["--coordinator"]:
        coordinator(Path(sys.argv[2]), sys.argv[3:])
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("output", type=Path)
        asyncio.run(matrix(parser.parse_args().output))
