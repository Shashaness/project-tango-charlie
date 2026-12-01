# M26.2 Shared World Registry and Replication Contracts

Development branch `feature/m26.2-world-registry` starts at published M26.1
commit `cba12a2bcec9fd2419cee25883c1c39745e1d1d9`. Engineering review and user manual acceptance are complete. All 49 tracked assets match the published baseline
byte for byte. The runtime asset contract remains version 1.

## World compatibility and generation

The client sends the descriptor in `hello`. The server checks it before session
allocation and returns its descriptor in `welcome` for reciprocal validation.
Mismatches identify the incompatible field. Protocol 2 replaces the world-label
comparison and adds revisioned snapshots and changes, authority epochs,
activity and server timestamps. The server's world label identifies the running
instance.

```json
{
  "definition": "arrival",
  "definition_revision": 1,
  "layout_sha256": "48b0d35e4ba6421a133879a4417b6b1328828f0382f65fbe3eddee4fd2d94854",
  "coordinates": {"up": "Y", "units": "meters", "rotation": "XYZ_DEGREES", "forward": "+Z", "orientation": "XYZW"},
  "asset_contract": 1,
  "catalog_revision": "5bea18851e2cb17b47a40f6b75a05a574686eb72a4e2efd1c2f3785979360364",
  "protocol": 2,
  "simulation": {"pilot_revision": 1, "tick_hz": 120, "profile": "arrival-q12c"}
}
```

`distributed.catalog` derives rows from Arrival's `world.json`, `objects.json`,
`recovery.json` and `item_products.json`. SHA-256 uses canonical compact JSON with
sorted keys. Paths, formatting, timestamps, display-only properties and machine
render/cache settings are excluded. The client-side exporter resolves GLB anchors,
bounds and collision inputs through the existing Arrival scene. It writes rounded
numeric placements, rounded quaternion components and a collision fingerprint to `distributed/arrival_projection.json`.
After authored placement or collision changes, regenerate it with
`python -m tools.export_network_catalog`. Graphical startup recomputes and checks
the projection before connecting. The dedicated server reads JSON and uses only
the Python standard library. The regression suite starts it with `python -S`,
connects to its TCP listener and terminates it cleanly. A repeat catalog export
produced the same SHA-256. Wire snapshots contain metadata and state.

## Catalog and ownership

The startup inventory has 50 world-persistent rows, with 37 manifest, five
on-change, three continuous and five derived rows. By mobility, the inventory
contains 41 static, five portable, three kinetic and one logical record. It reuses
authored IDs and item product references. The logical `pilot_01` template is distinct from the
session-transient avatar issued at registration.

| Existing object | ID | Mobility | Replication |
| --- | --- | --- | --- |
| Hangar | `hangar_01` | Static | Manifest |
| Personnel door | `personnel_door` | Static | On change |
| White Jeep | `hangar-jeep` | Kinetic | Continuous |
| ATAT-773 | `trolley` | Kinetic | Continuous |
| TC167 | `tc167` | Kinetic | Continuous |
| Rack and installed batteries | `battery_a`, `battery_b`, `battery_original` | Portable | Derived |
| Office access key | `office_key` | Portable | Derived from `office_drawer` |
| Crane access card | `crane_access_card` | Portable | On change |
| CRN-329 station | `crane_station` | Static | Manifest and inspect |

List every registered catalog row with its authored definition and replication
policy from the repository root.

```sh
python3 -c 'from distributed.catalog import load_catalog; print(*((r["id"], r["asset"], r["replication"]) for r in load_catalog()[1].values()), sep=chr(10))'
```

Articulated mobility is available for future machinery. Simulation activity
independently describes inactive, sleeping and active objects. Lifetime determines
whether disconnect can remove an object. For example, `battery_original` is a
world-persistent `atat-industrial` product, installed under `trolley`. Its initial
charge is zero and it has no independent stream or authority. `personnel_door`
starts at `[255.0, 1.5, 4515.0]`, locked, inactive, revision zero and epoch zero.
Its server-side fixture updates mutable state in one revision.

The server registry owns current state. Snapshot registration and subsequent
broadcasts run in order on the same event loop, with no suspension between
snapshot and subscription. A replica stores the latest accepted states and maps
authored IDs to existing local scene objects so rendering and contact reuse the
same scene. Client graphical visibility is independent of subscription or authority.
The session cap remains 16. Persistent objects survive for the process lifetime.
Campaign `ItemRegistry` and schema 6 retain standalone item ownership and
containment. Network clients have no shared item transaction API.

## Replication and authority

Manifest rows have no motion stream. On-change rows publish new state only upon
an accepted mutation. Derived rows keep their own identity and use parent or
containment relationships. Continuous pilot publishers send motion up to 20 Hz
while active. The default sleep thresholds are 0.03 m/s and 0.03 rad/s after a
0.35 s settling interval. The publisher sends a final sleeping pose over TCP,
refreshes at one-second intervals, and wakes at the next available publication
slot. Counters distinguish message categories and mobility/activity.

Simulation grants are separate from ownership. Sequence and tick progression
are scoped to an object and authority epoch. Validation checks session, object,
epoch and sequence before applying motion. Queued client writes carry their
original epoch. Disconnect removes the transient avatar and revokes persistent
grants while preserving their accepted poses.

Group operations validate the complete proposed membership and controller before
mutation. Creation, reassignment, membership changes, revocation and dissolution
advance affected epochs together and publish a single revision. The internal
group motion transaction accepts the complete set of poses together. Controlled
tests use the Jeep and ATAT-773 to exercise this API. There is no client-facing
persistent grant or group motion command.

## Remote presentation

The network replica holds the newest authoritative state. The graphical layer
maintains up to 32 samples per avatar and interpolates positions linearly and
quaternions along the shortest path. Heartbeat midpoint measurements map the
client monotonic clock to the server clock. Presentation uses server-relative
time minus a configurable delay, 100 ms by default. The buffer holds endpoint
poses when a bracket is unavailable, discards stale samples and resets on
spawn, removal, epoch changes, backwards timestamps or a position jump over
4 m. Presentation does not modify replica state, local simulation or authority.

## Verification and measurements

The published baseline passed 559 of 559 tests in 313.008 s. The final
M26.2 tree passed 568 of 568 tests in 313.576 s. Focused coverage includes
compatibility rejection, coherent snapshots and disconnect cleanup, policy
enforcement, sleep and wake, interpolation and clock mapping, stale epochs
and atomic group rollback. Ruff and `git diff --check` passed.

[Regression transcripts](images/m26_2/regressions.txt)

A scripted macOS OpenGL run used an independent dedicated server and two real
graphical clients. Both validated the descriptor and 50 authored mappings,
checked the local Jeep placement and single trolley representation, and moved
and turned independently. Client B observed A's transient removal and a third
client's late join with the persistent catalog intact. The single-player
launcher negotiated protocol 2 over TCP and reaped both child processes. Standalone sandbox and Arrival also rendered and closed through their normal
entry points. Arrival used a temporary save and wrote schema 6. This is automated
verification. The user-performed acceptance is recorded separately below.

[Client A screenshot](images/m26_2/client-a.png) ·
[Client B screenshot](images/m26_2/client-b.png) ·
[OpenGL, server and launcher logs](images/m26_2/opengl-run.txt)

| Localhost metric | Result |
| --- | --- |
| Active motion rates A / B | 18.45 / 18.34 Hz |
| Sleeping motion rates A / B | 0.98 / 0.97 Hz |
| Server accepted motion / forwarded deliveries | 72 / 68 |
| Server traffic in / out, including snapshots | 27,891 / 102,803 bytes |
| Server sampled CPU median / peak | 0.1% / 3.1% |
| Server peak RSS | 28,576 KiB |
| Standalone Arrival camera / client A / client B | 32.6 / 32.2 / 31.7 FPS |

These are short, scripted runs on one host. The baseline rendered the same
Arrival scene without a TCP session. The two graphical clients shared the host
and GPU. CPU and RSS came from periodic `ps` samples. Motion rate windows follow
each publisher's activity. Traffic is application framing and payload, excluding
transport overhead.

The configurable deterministic transport probe sampled a 3 m/s straight path
at 20 Hz and measured error relative to buffered simulation time. All runs used
100 ms interpolation delay and 375 presentation frames. The probe preserves
delivery order and measures latency and jitter, with no packet-loss model.

| One-way delay | Mean error | Max error | Held frames |
| --- | ---: | ---: | ---: |
| 0 ms | ≈0 m | ≈0 m | 0 |
| 50 ms | ≈0 m | ≈0 m | 0 |
| 100 ms | 0.060 m | 0.120 m | 300 |
| 75 ± 45 ms | 0.044 m | 0.180 m | 188 |

[Raw deterministic probe data](images/m26_2/impairment.jsonl)

## Manual acceptance

The user reported all 12 checks passed.

1. **PASS** — Dedicated server starts using protocol 2.
2. **PASS** — Both clients connect successfully.
3. **PASS** — Both clients observe the same airport objects.
4. **PASS** — ATAT-773 appears once, without duplicate geometry.
5. **PASS** — Both avatars move and turn independently.
6. **PASS** — Remote walking and running appear smooth.
7. **PASS** — Remote avatars stop correctly when movement ceases.
8. **PASS** — Movement resumes correctly after standing idle.
9. **PASS** — Disconnecting one client removes only its avatar.
10. **PASS** — ATAT-773 and other authored objects remain.
11. **PASS** — Reconnecting a client restores the shared world view.
12. **PASS** — The single-player launcher starts and shuts down both processes.

### Reproduction commands

From three terminals, use the same repository and Python environment.

```sh
cd "$HOME/Desktop/Project Tango Charlie Network M26.2"
PY="$HOME/Desktop/Project Tango Charlie Network/.venv/bin/python"
"$PY" server.py --bind 127.0.0.1 --port 7766
```

In each client terminal:

```sh
cd "$HOME/Desktop/Project Tango Charlie Network M26.2"
PY="$HOME/Desktop/Project Tango Charlie Network/.venv/bin/python"
"$PY" client.py --host 127.0.0.1 --port 7766 --interpolation-ms 100
```

Use W/S to walk and A/D to turn. Pause, then move again. Check the other window for the remote
pilot's motion and the same authored site landmarks. Close and reopen one
client while the other stays connected. Review exit metrics for sleeping and
active update rates. Test standalone sandbox, Arrival, the launcher and an
impairment probe from the same checkout.

```sh
"$PY" main.py --single-player
"$PY" main.py --sandbox
"$PY" main.py --campaign
"$PY" -m tools.check_network_impairment --delay-ms 75 --jitter-ms 45 --interpolation-ms 100
"$PY" -m unittest discover -s tests
```

## Remaining boundaries

M26.3 can attach the existing Jeep and trolley physics to a server-validated
coupling and occupancy transition, with one controller and coherent pose
publication per grant. Vehicle configuration, controls, collision arbitration
and disconnect behavior need vehicle-specific contracts before that path is
enabled. Spatial subscriptions, shared inventory transactions, persistent AI,
restart recovery, authentication and transport encryption remain future work.

The fixed 100 ms default presentation buffer can hold frames under higher
latency. The delay can be configured at startup. The 4 m discontinuity cutoff
is fixed. Placement changes require explicit projection regeneration. The
server retains world state in memory with broadcast routing and a 16-session
cap. Distributed collision arbitration and production authentication or
encryption remain deferred.
