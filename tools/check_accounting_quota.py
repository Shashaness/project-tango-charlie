"""Verify accounting quota and recovery with disposable local SQLite stores."""

import argparse
import asyncio
import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from distributed.access import AccessStore

QUOTA_BYTES = 64 * 1024**2


def exhaust(store):
    with closing(store.connect()) as db:
        db.isolation_level = None
        page = db.execute("PRAGMA page_size").fetchone()[0]
        db.execute(f"PRAGMA max_page_count={QUOTA_BYTES // page}")
        db.execute("CREATE TABLE fixture_padding (content BLOB NOT NULL)")
        for block in (1024**2, page):
            while True:
                try:
                    db.execute("INSERT INTO fixture_padding VALUES (zeroblob(?))", (block,))
                except sqlite3.OperationalError as error:
                    if error.sqlite_errorcode != sqlite3.SQLITE_FULL:
                        raise
                    break
    # Admission records contain more fields than these synthetic records. Filling the
    # existing accounting leaf page verifies the quota on the mandatory insert path.
    for _ in range(1000):
        try:
            store.event("fixture", "allowed", "quota_probe", actor="fixture")
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode != sqlite3.SQLITE_FULL:
                raise
            return store.events()
    raise RuntimeError("Fixture did not exhaust mandatory accounting")


def recover(store):
    with closing(store.connect()) as db, db:
        db.execute("DROP TABLE fixture_padding")


def exercise():
    with tempfile.TemporaryDirectory(prefix="ptc-accounting-fixture-") as folder:
        path = Path(folder) / "identity.sqlite3"
        store = AccessStore.initialize(path, "local")
        store.event("fixture", "allowed", "history_marker", actor="fixture")
        before = exhaust(store)
        if not before or before[0]["reason"] != "history_marker":
            raise RuntimeError("Accounting history changed when a write failed")
        reached = path.stat().st_size
        recover(store)
        store.event("fixture", "allowed", "recovered", actor="fixture")
        after = store.events()
        if after[:-1] != before or after[-1]["reason"] != "recovered":
            raise RuntimeError("Accounting recovery altered historical records")
        return {
            "configured_bytes": QUOTA_BYTES,
            "database_bytes_at_failure": reached,
            "events_preserved": len(before),
            "failed_write": "SQLITE_FULL",
            "write_after_releasing_fixture_padding": "accepted",
        }


async def exercise_admission():
    from distributed.connection import Connection
    from distributed.server import WorldServer, listen
    from distributed.tls import RuntimeTLS
    from tools.ptc_local_tls import provision

    with tempfile.TemporaryDirectory(prefix="ptc-accounting-admission-") as folder:
        root = Path(folder)
        provision(root)
        store = AccessStore(root / "identity.sqlite3", "local")
        server = WorldServer(
            "tango_charlie", RuntimeTLS.load(root / "server/tls.json", server=True), store
        )
        listener = await listen(server, "127.0.0.1", 0)
        port = listener.sockets[0].getsockname()[1]
        clients = []
        try:

            def client():
                tls = RuntimeTLS.load(root / "client/tls.json", server=False)
                result = Connection("127.0.0.1", port, 3, tls=tls)
                clients.append(result)
                return result

            first = client()
            await asyncio.to_thread(first.open)
            before = exhaust(store)
            await asyncio.to_thread(first.close)
            async with asyncio.timeout(3):
                while server.tasks:
                    await asyncio.sleep(0.01)
            if server.peers or server.registry.avatars or server.queued_bytes:
                raise RuntimeError("Accounting failure left active session resources")
            try:
                await asyncio.to_thread(client().open)
            except ConnectionError:
                pass
            else:
                raise RuntimeError("Admission succeeded without mandatory accounting")
            if server.sessions_allocated != 1 or store.events() != before:
                raise RuntimeError("Failed admission altered accounting history or session state")
            counts = server.telemetry.stats()["events"]
            reasons = (
                "identity_store_unavailable",
                "grant_accounting_unavailable",
                "session_accounting_unavailable",
            )
            if any(not counts.get(f"storage:{reason}:denied") for reason in reasons):
                raise RuntimeError("Accounting failure did not emit all expected storage events")
            recover(store)
            restored = client()
            await asyncio.to_thread(restored.open)
            if server.sessions_allocated != 2 or store.events()[: len(before)] != before:
                raise RuntimeError("Recovered admission failed or changed historical records")
            return {
                "events_preserved": len(before),
                "admission_at_quota": "denied",
                "admission_after_fixture_recovery": "accepted",
                "storage_event_reasons": list(reasons),
                "released_queue_bytes": True,
            }
        finally:
            await asyncio.gather(*(asyncio.to_thread(item.close) for item in clients))
            listener.close()
            await server.close()
            listener.abort_clients()
            await listener.wait_closed()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--admission", action="store_true", help="Also verify mTLS admission")
    args = parser.parse_args()
    print(json.dumps(exercise()))
    if args.admission:
        print(json.dumps(asyncio.run(exercise_admission())))
