# M26.1 Client and server foundation

The development line is the [PTC networking repository](https://github.com/Shashaness/project-tango-charlie-network). GitHub's same-owner fork request resolved to the original repository. The development line uses an independent public repository seeded with the unchanged public history at `c5fe2b3848a6d1e2b6a11e518e10a5fa7b35de66`. The Desktop checkout on `feature/m26-distributed-world` retains all original tags. GitHub rejected publication of the original `milestone-20.4` tag under its email privacy protection. Its original local tag object is retained. The publication checkpoint is `m26.1-client-server-foundation` on the networking repository. The development branch is retained.

## Run the demonstration

Use the existing Python environment and PTC client dependencies. Commands assume `.venv` is installed in the networking checkout.

```sh
.venv/bin/python server.py --bind 127.0.0.1 --port 7766 --world tango_charlie --log-level INFO
.venv/bin/python client.py --host 127.0.0.1 --port 7766 --timeout 8
.venv/bin/python main.py --single-player
```

Use two terminal windows for independent clients. Each window title includes its session prefix. W/S walks, A/D turns, Shift runs, Space jumps, mouse drag orbits, the scroll wheel zooms, and Esc disconnects. Move one avatar while the other client observes. Repeat in the other direction, then close one window and connect again to the same dedicated server.

The launcher starts a dedicated loopback server with an OS-assigned port, reads its structured `READY` line, and starts a separate client using that port. Child diagnostics are visible in the terminal. Closing the launched window, or signalling the launcher, ends both children. Closing a client connected to an independently started server leaves that server running.

The server is a development process for a trusted machine or private LAN. Specify a particular private address for LAN testing and run the client with that address. Wildcard and public bind addresses are rejected. There is no authentication or encryption. Do not forward this port. Existing standalone sandbox and Arrival commands remain compatibility and regression paths. Single-player is the same network pilot demo, with no campaign save integration.

## Protocol 1

The transport carries unsigned four-byte big-endian lengths followed by UTF-8 JSON of at most 64 KiB. The schemas are transport-independent. Version 1 assigns the connection a world label, unique world-instance ID, and session ID. The server issues another ID for each registered avatar. Subsequent state frames inherit the world/session binding established by the TCP stream. They carry the object ID and a monotonically increasing per-object sequence, plus the client simulation tick at 120 Hz. The frame schema rejects missing and extra fields, unknown message types, incompatible versions, non-finite vectors, invalid quaternions, malformed encodings and duplicate JSON keys.

| Message | Direction and purpose |
| --- | --- |
| `hello` | Client requests the protocol version. |
| `welcome`, `snapshot` | Server identifies the world/session and delivers the existing network object registry. |
| `register`, `registered` | Client requests the approved pilot asset. Server assigns and publishes its new object. |
| `authority` | Server identifies the owning simulation session and authority group. |
| `update`, `state` | Owner sends state. Server accepts monotonic state from its assigned writer and broadcasts it to the other sessions. |
| `ping`, `pong` | Heartbeat and application round-trip measurement. |
| `error` | Version/schema, invalid object or unauthorized writer feedback. |
| `disconnect`, `removed` | Client ends its session and server removes its transient avatar for remaining peers. |

The registry caps the demo at 16 connections and one registered avatar per session. Owner and containment fields are separate from authority and are null in the demo. Each avatar is its own authority group. There is no transfer or multi-object group mutation. Only the assigned session can submit a state, and duplicate/stale updates are rejected. The server maintains last accepted state and stops writing through a peer when its bounded queue fills. A heartbeat timeout eventually removes dropped connections. All peers receive the small registry. A later UDP state channel can reuse the state schema and sequence checks while registration, transactions and authority messages remain reliable.

The dedicated server process uses only the Python standard library. It imports no game world, GLB loader, OpenGL, GLFW or graphics/input module. The client keeps socket work on a background event loop. The render thread publishes only the newest pending local pose and reads the newest received replica view. It runs the existing pilot controller against local geometry. Remote avatars use that pose and approved pilot artwork through a read-only render path.

Vehicle controls, aircraft controls, collisions between peers, object interaction, inventory writes, equipment, quests and campaign progress are outside this network slice. Spawn positions are for a shared demo layout. The server `--world` option labels the instance and does not select a different layout. No assets or save formats change.

## User acceptance

On December 1, 2026, the user confirmed a successful two-client graphical demonstration and authorized publication. The checks and measurements below are separate automated verification.

## Automated and graphical verification

The full suite passed 551 of 551 on the published baseline and 559 of 559 with the M26 changes, including all eight new tests. All 49 tracked asset files in the networking checkout match the baseline blobs byte-for-byte. The separate Desktop virtual environment uses the tested runtime dependency versions.

```sh
.venv/bin/python -m unittest discover -s tests -p test_distributed_world.py
.venv/bin/python -m unittest discover -s tests
```

The suite exercises fragmentation, coalescing, malformed frames, non-finite state, version mismatch, session/registration and snapshot behavior, cross-client routing, unauthorized and stale writes, graceful shutdown with a live socket, and launcher subprocess cleanup. The headless server startup test uses Python `-S`. A runner needs permission to bind ephemeral IPv4 loopback ports.

The OpenGL measurement used Apple M3 Pro and OpenGL 4.1 Metal on one host. Two independently started graphical clients connected to one dedicated server. Scripted local inputs moved and turned both avatars at different times. Each window observed the other's final position and quaternion. One disconnected, its replica disappeared, and a third graphical client joined the same live server with a new identity. A separate invocation of the actual single-player command opened a graphical client over TCP and removed both children on external shutdown. Network verification used disposable sessions. A separate release smoke check opened and closed the graphical standalone sandbox, started a fresh Arrival campaign with a disposable save, and resumed that save. Both Arrival runs wrote schema 6. The original campaign saves were undisturbed.

| Measurement | Observed |
| --- | --- |
| Standalone render baseline | 59.6 FPS, 13.42 ms mean render call |
| Simultaneous clients A and B | 50.2 and 48.5 FPS, 16.70 and 17.09 ms mean render call |
| Published update rate | 119 over 8.736 s for A and 218 over 13.936 s for B, including initialization, or 13.6 and 15.6 updates/s |
| Server receive and forwarding | 351 accepted states and 305 forwarded copies over 14.737 s, or 23.8 and 20.7 per second |
| Messages and framed bytes | 387 in, 350 out, 114,274 bytes in and 102,537 out, or 26.3 and 23.8 messages/s and about 14.7 kB/s combined |
| Mean localhost heartbeat RTT | 0.712 ms for A across 9 samples, 0.814 ms for B across 14 samples |
| Server process samples | 19 samples, CPU 0.5% median and 4.6% peak, RSS 26.4 MiB median and peak |

[Client A screenshot](images/m26_1/client-a.png) · [Client B screenshot](images/m26_1/client-b.png) ·
[Server transcript](images/m26_1/server-transcript.txt) ·
[Launcher transcript](images/m26_1/single-player-transcript.txt) ·
[Raw measurement sample](images/m26_1/measurement.json)

The screenshots use a test-camera angle that frames both avatars and were captured in a separate native-resolution repeat of the same movement test.

Rendering was sampled over a 4.6 s movement/observation interval per window, excluding the screenshot frame. The standalone run had one window, and the network run had two competing render processes and an extra avatar per view. The comparison measures the complete development scenarios and cannot isolate transport overhead. Rates include startup and disconnect periods. Framed byte counts exclude TCP/IP overhead, and RTT includes application scheduling.

## Follow-on engineering boundary

Review protocol compatibility, authority epoch design and measured load before increasing the registry cap. Proposed next work includes a content/layout handshake, buffering and interpolation, explicit ownership/occupancy records and an atomic group authority model. Publish inventory and world actions only after defining authoritative transactions and persistence. M26.2 remains outside this checkpoint.
