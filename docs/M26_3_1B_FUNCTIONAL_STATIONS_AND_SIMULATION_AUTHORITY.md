# M26.3.1B Functional stations and simulation authority

This development slice starts from accepted runtime checkpoint `a5b8e2394960a0871b1a494c953607827c46518a`. It adds the stationary driver station to the existing Arrival object `hangar-jeep`. The Jeep, stable character record, and session avatar retain independent identities. The authenticated character lease, occupancy, pedestrian authority, and driver grant are separate relationships.

## Protocol v4

The first frame must identify as protocol 4. Protocol 3 peers are rejected before gameplay admission. The v4 compatibility descriptor and catalog digest cover the station projection. The coordinator loads checked-in headless data and the graphical client verifies that projection against the authored scene. The v3 specification describes the previous checkpoint. [Protocol v3](PTC_PROTOCOL_V3.md)

| Message | Exact payload fields beyond `v` and `type` |
| --- | --- |
| `station_enter`, `station_exit` | `request`, `world_instance`, `object_id`, `station_id`, `epoch`, `revision`. These carry a per-session request counter, the current world instance, the station target, the expected avatar authority epoch, and the expected vehicle row revision. |
| `station_result` | `request`, `object_id`, `station_id`, `accepted`, `code`, `revision`. Accepted outcomes reference the committed revision. Denials report the current world revision. |
| `changes` | `objects`, `revision`, and optional `removed` session avatar IDs. Entry and voluntary exit carry both rows at one revision. Abnormal release carries the vacant vehicle and removed avatar at one revision. |
| `snapshot` | Existing initial sync envelope. Occupied snapshots contain both rows with the same relation. |

Frame, identifier, integer, finite vector and unit quaternion validation remain mandatory. An object can advertise bounded `stations`. Each station defines `id`, local `position` and XYZW `orientation`, named `entries` and `exits`, `presentation`, `eligibility`, `authorization`, `capabilities`, `policy`, interaction `reach`, and authored `supported` evidence. Occupied rows share an `occupancy` record containing `object_id`, `station_id`, `avatar`, `character`, `session`, and `grant`. Existing row `authority` and `epoch` fields bind publication to each scope. The replica validates station definitions and paired occupancy against the prospective row set before applying it. Manifest world kinetics have typed pose and motion fields. The pilot wire state retains its animation clip and the existing update, acknowledgement, correction and reconciliation path.

The first station is `driver` and advertises exclusive `drive` under `character_lease`, with seated presentation and authored parked eligibility. An occupied seat, a current vehicle grant, a grouped vehicle or an existing occupant binding precludes a new claim. Shared policy is representable in definitions. Grant arbitration for shared stations is reserved for a future slice. Existing movement group eligibility remains restricted. An occupied session avatar participates in the station transaction only through its verified character lease and reciprocal vehicle binding.

## Eligibility and transitions

- The coordinator derives the character from the live authenticated session and character lease. Requests also require the current world instance, avatar epoch, station revision, and an eligible target. Recovery in progress prevents a station transaction.
- Entry requires the supported authored vehicle position and orientation, the projected parking brake and zero linear and angular velocity. The canonical avatar must be grounded and safely placed. Its eye must be within the existing 2.4 m interaction reach of an authored `Entry.L` or `Entry.R`. A clear pedestrian path to an eligible outside anchor and the same bounded feet-to-anchor reach prevent entry through intervening geometry.
- Exit requires the current occupant, matching station and driver binding, and the same supported parked state. The coordinator tries the authored `Exit.L` and `Exit.R` anchors in deterministic order. The projected ground must be within the existing pedestrian step height and walkable slope. The grounded pilot capsule must clear solids and other walking pilots. If both exits fail, the seat and grant remain active.
- Entry places the avatar at the authored `DriverSeat` pose and suspends walking authority. The Jeep receives a new scoped grant and fresh epoch, and the avatar receives its own fresh epoch. Exit releases the grant, retains the Jeep state, and restores walking authority at the selected exit with a fresh pedestrian motion budget and epochs. Vehicle movement publication is disabled throughout this slice.

The existing collision projection supplies support and clearance without running Jeep physics on the coordinator. Abnormal termination fences the driver grant and removes the session avatar, which defers placement to existing safe grounded recovery or normal spawn during a new authenticated session. The Jeep retains its last accepted state.

## Transaction and accounting

The coordinator prevalidates and stages both replacement rows, encodes the transition and outcome, and prepares the next registry mapping. It durably records a grant creation or release using the existing C1 accounting path before exposing successful voluntary transitions. The final eligibility check, accounting operation, registry commit, revision stamp and replication queueing are synchronous on the coordinator event loop. The initiator's canonical batch precedes its result. An exact replay of the most recent request returns the cached result. Older or altered requests at or below the high-water mark yield `stale_request` and cannot create another grant or grant record.

A durable accounting failure prevents a successful transaction and uses the existing fail-closed termination path. Abnormal termination fences the grant even if terminal accounting storage is unavailable, with storage failure reported through existing telemetry. The same cleanup path covers transport loss, normal exit from the client, session expiry or termination, principal and credential changes, CRL revocation, grant withdrawal and coordinator shutdown. A process crash between durable accounting and the in-memory commit can leave a historical grant creation without a terminal event for that world instance. The next instance starts with a vacant station and a fresh session and epoch namespace. Historical accounting cannot restore a live grant.

Station occupancy, driver grants and vehicle poses remain in L0. Existing grounded pilot recovery keeps its accepted persistence compatibility contract and excludes seated poses. Vehicle checkpoints are reserved for M26.3.1D.

## Graphical acceptance

The graphical client sends an intent on Enter, pauses local walking publication while the intent is pending or the avatar is seated, and renders occupancy only after applying the canonical rows. Local and remote avatars use the existing seated rendering profile. The existing control status shows station denials. The console prints the vehicle revision and occupant after the replica has applied each transition.

Use a checkout or isolated copy with the B source and the accepted Arrival assets. If the workspace contains in-progress Hangar assets, use matching accepted assets in the isolated copy. The isolated regression source created for this review is identified by `/private/tmp/ptc-m2631b-latest` on the development machine. From that machine's project root with the existing graphical and security dependencies available, start the coordinator and both clients:

```sh
project=$(pwd)
export PTC_PYTHON="$project/.venv/bin/python"
export PTC_STAGE="$(cat /private/tmp/ptc-m2631b-latest)/source"
export PYTHONPATH="$PTC_STAGE:/private/tmp/ptc-s71-offline.fzTKVY/runtime/lib/python3.14/site-packages"
export PTC_TLS_DIR="$(mktemp -d /private/tmp/ptc-stations-gui.XXXXXXXX)"
cd "$PTC_STAGE"
"$PTC_PYTHON" -c 'import sys; from pathlib import Path; from tools.ptc_local_tls import provision; provision(Path(sys.argv[1]), ("CHAR-000", "NPC-001"))' "$PTC_TLS_DIR"
"$PTC_PYTHON" server.py --tls-config "$PTC_TLS_DIR/server/tls.json" --identity-store "$PTC_TLS_DIR/identity.sqlite3" --bind 127.0.0.1 --port 0 > "$PTC_TLS_DIR/server.log" 2>&1 &
PTC_SERVER_PID=$!
```

When `server.log` contains a `READY` line, run these commands from the same shell. The second certificate binds a separate authored AI-character identity for this isolated graphical exercise.

```sh
PTC_PORT=$("$PTC_PYTHON" -c 'import json,sys; print(next(json.loads(line[6:])["port"] for line in open(sys.argv[1]) if line.startswith("READY ")))' "$PTC_TLS_DIR/server.log")
"$PTC_PYTHON" client.py --tls-config "$PTC_TLS_DIR/client/tls.json" --host 127.0.0.1 --port "$PTC_PORT" > "$PTC_TLS_DIR/client-a.log" 2>&1 &
"$PTC_PYTHON" client.py --tls-config "$PTC_TLS_DIR/client-2/tls.json" --host 127.0.0.1 --port "$PTC_PORT" > "$PTC_TLS_DIR/client-b.log" 2>&1 &
```

1. Walk both characters to opposite sides of the parked Jeep in the hangar near Arrival X=84, Z=4750. Confirm both see the same vacant Jeep and both logs start with the same `STATION REPLICA` revision.
2. Press Enter in A. Confirm seated rendering locally and in B. At the door, press Enter in B and confirm `STATION OCCUPIED` with no new accepted revision.
3. Press Enter in A to exit. Check grounded placement and resumed walking. Press Enter in B, and confirm A sees B seated in the same Jeep.
4. Close B using Escape. In A, confirm B disappears, the seat becomes vacant and the Jeep remains in place. Check matching revision and occupant lines in both logs for transitions prior to B's disconnect. A must also report the final vacant revision.
5. With A still running, inspect the local accounting database. Expect one creation and one end for each distinct Jeep grant and two grant groups in total.

```sh
rg 'STATION REPLICA' "$PTC_TLS_DIR"/client-*.log
"$PTC_PYTHON" - "$PTC_TLS_DIR/identity.sqlite3" <<'PY'
import sqlite3
import sys
with sqlite3.connect(sys.argv[1]) as db:
    rows = db.execute("""
        SELECT sum(json_extract(event, '$.event') = 'simulation_grant_created'),
               sum(json_extract(event, '$.event') = 'simulation_grant_ended')
        FROM accounting
        WHERE json_extract(event, '$.object') = 'hangar-jeep'
          AND json_extract(event, '$.event') IN ('simulation_grant_created', 'simulation_grant_ended')
        GROUP BY json_extract(event, '$.grant')
    """).fetchall()
    print(f"Jeep grant creation/end counts: {rows}")
    assert rows == [(1, 1), (1, 1)]
PY
```

Close A and stop the loopback coordinator with `kill "$PTC_SERVER_PID"` in the launch shell. Keep credentials and logs in the disposable local directory. The standalone B instructions are retained for reference. The owner completed the combined B/C walkthrough below.

## Targeted regression results

| Verification | Result |
| --- | --- |
| Station transactions and two-client transport on macOS loopback | 13 passed. Covers authenticated entry and exit, simultaneous and repeated claims, out-of-range and unsafe denials, old epochs and revisions, accounting failure, blocked publications, late join, suspension and revocation, transport loss, and coordinator shutdown. |
| Networking, AAA and runtime regressions | 117 passed. Includes v3 rejection, v4 compatibility, existing pedestrian reconciliation, TLS and PKI, resource limits, world registry and collision authority, persistent SQLite, checkpoints, terminal accounting, and focused recovery. |
| Standalone ground and vehicle regressions | 78 passed across ground vehicle and operations, towing, vehicle, player control, terrain compatibility and VTOL. |
| Authored projection | Verified against the accepted Arrival assets. All 50 authored IDs are present and the v4 catalog digest is `ff0e2e58fe601703e204d5053f9fed1bbfb3c6531b5953c74b0180da282629cb`. The grounded-pilot recovery digest matches E.3. The two-character local TLS fixture loaded successfully. |
| Interactive graphical acceptance | Accepted by the owner in the combined B/C walkthrough. All 12 criteria passed. |

## Owner-confirmed combined B/C acceptance

The owner completed the two-client interactive walkthrough and accepted all 12 criteria. Both clients observed the same Jeep, occupant, steering, wheel and suspension presentation. Exclusive seat denial passed. Both characters drove and transferred authority after parking at a changed location and exiting to walking control.

The final observer snapshot recorded revision 4569, a vacant and unquarantined Jeep at approximately (83.285, 0.5975, 4766.617), and two driver grants with one creation and one end each. Local copies of the available logs and snapshot are preserved in the Git-ignored `cache/m26-3-1bc-owner-walkthrough/` directory.


## M26.3.1C review gate

After B review, evaluate one authorized execution owner for the Jeep and seated avatar, using the existing client Jeep physics. Define exact movement members and typed vehicle publication, validate scope, epoch, sequencing and complete batch membership, and derive the occupied avatar pose in that same batch. Add remote Jeep motion rendering, safe parked exit, stale-publication fencing and authenticated control transfer. Trolley coupling, aircraft integration, shared-station arbitration and vehicle restart recovery remain outside this slice. The production backlog remains deferred. [Engineering TODO](PTC_ENGINEERING_TODO.md)
