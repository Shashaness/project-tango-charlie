"""Measure ordinary PTC traffic on fixed, disposable loopback sessions."""

import argparse
import asyncio
import json
import math
import os
import signal
import statistics
import sys
import tempfile
import time
from collections import deque
from pathlib import Path

from distributed.access import AccessStore
from distributed.catalog import load_catalog
from distributed.connection import Connection
from distributed.protocol import encode, message, read_frame
from distributed.tls import RuntimeTLS
from tools.ptc_local_tls import provision

ROOT = Path(__file__).resolve().parents[1]
CHARACTERS = ("CHAR-000", *(f"NPC-{number:03d}" for number in range(1, 7)))


async def observer(port, tls, timeout, rtts, ready, *, replica=None):
    reader, writer = await asyncio.open_connection(
        "127.0.0.1",
        port,
        ssl=tls.context,
        server_hostname=tls.server_name,
        ssl_handshake_timeout=5,
        ssl_shutdown_timeout=1,
    )
    try:
        tls.peer(writer, client=False)
        compatibility, _ = load_catalog()
        writer.write(encode(message("hello", compatibility=compatibility)))
        async with asyncio.timeout(4):
            for kind in ("welcome", "snapshot"):
                value, _ = await read_frame(reader)
                if value["type"] != kind:
                    raise RuntimeError("Observer admission failed")
            if replica is not None:
                replica.initialize(value)
        ready.set()
        deadline = time.monotonic() + timeout
        nonce = 0
        while replica is not None or nonce < int(timeout):
            start = time.monotonic()
            writer.write(encode(message("ping", nonce=nonce)))
            async with asyncio.timeout(3):
                while True:
                    value, _ = await read_frame(reader)
                    if value["type"] == "pong":
                        rtts.append((time.monotonic() - start) * 1000)
                        break
                    if replica is not None:
                        replica.apply(value)
            if replica is None and time.monotonic() >= deadline:
                break
            nonce += 1
            await asyncio.sleep(max(0, start + 1 - time.monotonic()))
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass


class MeasuredConnection(Connection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.samples = deque(maxlen=1801)
        self.recoveries = []
        self.recovery_origin = None
        self.recovery_pending = None
        self.accepted_state = None
        self.track_acceptance = False

    def simulation_state(self, spawn, sequence, tick, displacement, velocity):
        def restore(state):
            correction = self.correction
            self.recovery_origin = state.copy(), displacement
            self.recovery_pending = {
                "rejected_sequence": correction["sequence"],
                "rejected_tick": correction["tick"],
                "accepted_sequence": correction["accepted_sequence"],
                "accepted_tick": correction["accepted_tick"],
                "epoch": correction["epoch"],
                "correction": correction["correction"],
                "received": self.correction_received,
                "restored": time.monotonic(),
            }
            self.recoveries.append(self.recovery_pending)
            return math.dist(spawn["position"], state["position"])

        restored = self.restore_pending(restore)
        if self.recovery_origin is None:
            state, origin = spawn, 0
        else:
            state, origin = self.recovery_origin
        x, y, z = state["position"]
        result = state | {
            "sequence": max(sequence, state["sequence"] + 1),
            "tick": max(tick, state["tick"]),
            "position": [x, y, z + displacement - origin],
        }
        if not restored:
            result["linear_velocity"] = [0, 0, velocity]
        return result

    async def _send(self, writer, value):
        await super()._send(writer, value)
        if value["type"] == "resume_motion":
            recovery = next(
                (
                    row
                    for row in reversed(self.recoveries)
                    if row["correction"] == value["correction"]
                ),
                None,
            )
            if recovery is not None:
                recovery["resume_sent"] = time.monotonic()

    def _accept(self, value):
        if value["type"] == "pong" and value["nonce"] == self.ping_nonce:
            self.samples.append((time.monotonic() - self.ping_at) * 1000)
        before = self.acknowledgments
        submitted = None
        if self.track_acceptance and value["type"] == "motion_ack":
            with self.lock:
                submitted = next(
                    (
                        row
                        for row, _ in self.prediction.sent
                        if row["sequence"] == value["accepted_sequence"]
                    ),
                    None,
                )
        super()._accept(value)
        if self.track_acceptance and self.acknowledgments > before:
            self.accepted_state = submitted
        recovery = self.recovery_pending
        if (
            self.acknowledgments > before
            and recovery is not None
            and "resume_sent" in recovery
            and "advanced" not in recovery
            and value["accepted_sequence"] > recovery["accepted_sequence"]
        ):
            recovery["advanced"] = time.monotonic()
            recovery["first_accepted_sequence"] = value["accepted_sequence"]
            recovery["first_accepted_tick"] = value["accepted_tick"]
            recovery["recovery_ms"] = 1000 * (recovery["advanced"] - recovery["received"])


def percentile(samples, proportion):
    rows = sorted(samples)
    return rows[round((len(rows) - 1) * proportion)] if rows else None


def size(path):
    return sum(file.stat().st_size for file in path.parent.glob(path.name + "*"))


async def run(count, duration, *, inject_recovery=False, qualification=None):
    with tempfile.TemporaryDirectory(prefix="ptc-capacity-") as temporary:
        folder = Path(temporary)
        controls = min(count, len(CHARACTERS))
        provision(folder, CHARACTERS[:controls] + (None,) * (count - controls))
        identity = folder / "identity.sqlite3"
        access = AccessStore(identity, "local")
        initial_bytes = size(identity)
        security = folder / "security.jsonl"
        log = folder / "server.log"
        replicas = []
        command = [str(ROOT / "server.py")]
        if qualification is not None:
            command = qualification.command(folder)
        with log.open("wb") as stream:
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                *command,
                "--port",
                "0",
                "--tls-config",
                str(folder / "server/tls.json"),
                "--identity-store",
                str(identity),
                "--security-log",
                str(security),
                stdout=asyncio.subprocess.PIPE,
                stderr=stream,
            )
            workers = []
            observers = []
            rtts = []
            rss = None
            try:
                ready = await asyncio.wait_for(process.stdout.readline(), 8)
                if not ready.startswith(b"READY "):
                    raise RuntimeError(log.read_text())
                port = json.loads(ready[6:])["port"]
                for index in range(1, count + 1):
                    name = "client" if index == 1 else f"client-{index}"
                    tls = RuntimeTLS.load(folder / name / "tls.json", server=False)
                    if index <= controls:
                        worker = MeasuredConnection("127.0.0.1", port, 8, tls=tls)
                        worker.track_acceptance = qualification is not None
                        workers.append(worker)
                        await asyncio.to_thread(worker.open)
                    else:
                        observed = asyncio.Event()
                        replica = None
                        if qualification is not None:
                            replica = qualification.observer_replica()
                            replicas.append(replica)
                        observers.append(
                            asyncio.create_task(
                                observer(port, tls, duration, rtts, observed, replica=replica)
                            )
                        )
                        await asyncio.wait_for(observed.wait(), 5)
                start = time.monotonic()
                sequence = 0
                spawns = [worker.snapshot()[worker.avatar]["state"] for worker in workers]
                stop_tick = int(duration * 0.6 * 120)
                suspension_delay = None
                sustained = duration >= 300
                next_sample = 30 if sustained else duration * 0.5
                while time.monotonic() - start < duration:
                    elapsed = time.monotonic() - start
                    sequence += 1
                    tick = int(elapsed * 120)
                    motion_time = min(tick, stop_tick) / 120
                    if sustained:
                        phase = math.tau * min((tick % 3600) / 120, 18) / 6
                        displacement, velocity = 1 - math.cos(phase), math.tau / 6 * math.sin(phase)
                    else:
                        displacement = max(0, motion_time - 0.01)
                        velocity = int(2 <= tick < stop_tick)
                    for worker, row in zip(workers, spawns):
                        if worker.failure:
                            if worker is workers[0] and suspension_delay is not None:
                                continue
                            raise RuntimeError(worker.failure)
                        state = worker.simulation_state(row, sequence, tick, displacement, velocity)
                        if (
                            inject_recovery
                            and elapsed >= 2
                            and worker is workers[0]
                            and not worker.motion_rejections
                        ):
                            state["linear_velocity"] = [0, 0, 7]
                        worker.publish(state)
                    if elapsed >= next_sample:
                        ps = await asyncio.create_subprocess_exec(
                            "ps",
                            "-o",
                            "rss=",
                            "-p",
                            str(process.pid),
                            stdout=asyncio.subprocess.PIPE,
                        )
                        stdout, _ = await ps.communicate()
                        rss = int(stdout.strip()) * 1024
                        if sustained and rss > 128 * 1024**2:
                            raise RuntimeError("Sustained server RSS exceeded 128 MiB")
                        next_sample += 30 if sustained else duration
                    if count == 7 and suspension_delay is None and elapsed >= duration * 0.75:
                        event = next(
                            row for row in access.events() if row["session"] == workers[0].session
                        )
                        changed = time.monotonic()
                        access.set_enabled(event["principal"], False)
                        # Continue ordinary motion and check the termination after this iteration.
                        suspension_delay = -changed
                    if suspension_delay is not None and suspension_delay < 0 and workers[0].failure:
                        suspension_delay += time.monotonic()
                    await asyncio.sleep(1 / 60)
                convergence = None
                if qualification is None:
                    await asyncio.gather(*observers)
                else:
                    convergence = await qualification.converge(
                        process, workers, observers, replicas, suspension_delay is not None
                    )
                if count == 7 and (suspension_delay is None or not 0 < suspension_delay <= 2):
                    raise RuntimeError("Local suspension did not terminate within two seconds")
            finally:
                for task in observers:
                    task.cancel()
                await asyncio.gather(*observers, return_exceptions=True)
                await asyncio.gather(*(asyncio.to_thread(worker.close) for worker in workers))
                if process.returncode is None:
                    process.send_signal(signal.SIGTERM)
                await asyncio.wait_for(process.wait(), 10)
                if qualification is not None:
                    qualification.raw_log.write_bytes(log.read_bytes())
        logs = log.read_text().splitlines()
        metrics = [json.loads(line.split("Metrics ", 1)[1]) for line in logs if " Metrics " in line]
        stdout = (await process.stdout.read()).decode().splitlines()
        final = next(
            json.loads(line.split("Final metrics ", 1)[1])
            for line in (*logs, *stdout)
            if "Final metrics " in line
        )
        stats = [worker.stats() for worker in workers]
        control_rtt = [row["rtt_mean_ms"] for row in stats if row["ping_samples"]]
        all_rtts = rtts + [sample for worker in workers for sample in worker.samples]
        emit = dict(
            sessions=count,
            motion_publishers=controls,
            seconds=duration,
            tls_ms=statistics.median(row["transport_ms"] for row in stats),
            admission_ms=statistics.median(row["application_handshake_ms"] for row in stats),
            control_mean_rtt_ms=statistics.mean(control_rtt) if control_rtt else None,
            heartbeat_p50_ms=percentile(all_rtts, 0.5),
            heartbeat_p95_ms=percentile(all_rtts, 0.95),
            heartbeat_p99_ms=percentile(all_rtts, 0.99),
            active_hz=statistics.mean(row["motion_hz"].get("active", 0) for row in stats),
            sleeping_hz=statistics.mean(
                row["motion_hz"]["sleeping"] for row in stats if "sleeping" in row["motion_hz"]
            )
            if any("sleeping" in row["motion_hz"] for row in stats)
            else None,
            validation_mean_us=(
                final["validation_ns"] / final["validation_attempts"] / 1000
                if final["validation_attempts"]
                else None
            ),
            motion_rejections=sum(worker.motion_rejections for worker in workers),
            recoveries=[
                {"events": worker.recoveries, "final_failure": worker.failure} for worker in workers
            ],
            acknowledgment_frames=sum(row["motion_acknowledgments"] for row in stats),
            acknowledgment_bytes=sum(row["motion_ack_bytes"] for row in stats),
            prediction_history_peak=max(row["prediction_history_peak"] for row in stats),
            cpu_percent=100 * final["cpu_seconds"] / final["seconds"],
            rss_sample_bytes=rss,
            peak_rss_bytes=final["peak_rss_bytes"],
            database_growth=size(identity) - initial_bytes,
            security_lines=sum(1 for _ in security.open()) if security.exists() else 0,
            suspension_seconds=suspension_delay,
            active_metrics=metrics,
            final=final,
        )
        if qualification is not None:
            emit["convergence"] = convergence
            emit["sql"] = qualification.sql(stdout)
        print(json.dumps(emit), flush=True)
        return emit


def check_sustained(result):
    final = result["final"]
    shutdown = final["admission"]
    security = final["security"]
    if (
        result["motion_rejections"] != 0
        or result["active_hz"] < 17
        or (result["sleeping_hz"] or 0) < 0.8
        or result["heartbeat_p99_ms"] is None
        or result["heartbeat_p99_ms"] > 150
        or result["cpu_percent"] > 70
        or result["peak_rss_bytes"] > 128 * 1024**2
        or any(
            security[key]
            for key in (
                "sink_dropped",
                "sink_failed",
                "sink_abandoned",
                "sink_pending",
                "aggregate_pending",
                "aggregate_abandoned",
            )
        )
        or security["sink_deadline_expired"]
        or security["generated_occurrences"]
        != (security["individual_occurrences"] + security["aggregated_occurrences"])
        or security["sink_written_occurrences"]
        != (security["generated_occurrences"] + security["sink_lifecycle_occurrences"])
        or any(final[key] for key in ("sessions", "application_tasks", "queued_bytes"))
        or shutdown["pending"]
        or shutdown["managed"]
        or final["objects"] != len(load_catalog()[1])
    ):
        raise RuntimeError("Sustained local development gate failed; inspect final metrics")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sessions", type=int, choices=(1, 2, 7, 16), nargs="+", default=(1, 2, 7, 16)
    )
    parser.add_argument("--seconds", type=int, default=8)
    parser.add_argument(
        "--gated-sustained",
        action="store_true",
        help="Run seven sessions for five minutes, then 16 for thirty if the first gate passes",
    )
    args = parser.parse_args()
    if args.seconds not in (*range(6, 31), 300, 1800):
        parser.error("Use 6–30 seconds, 300 seconds, or 1800 seconds")
    if not hasattr(os, "getuid"):
        parser.error("A POSIX loopback host is required")
    if args.gated_sustained:
        for count, seconds in ((7, 300), (16, 1800)):
            check_sustained(asyncio.run(run(count, seconds)))
    else:
        for count in dict.fromkeys(args.sessions):
            asyncio.run(run(count, args.seconds))


if __name__ == "__main__":
    main()
