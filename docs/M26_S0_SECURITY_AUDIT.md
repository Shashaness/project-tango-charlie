# M26.S0 — Networking security audit

M26.S0.1 records the accepted M26.S0 findings for engineering review. M26.3.1 Networked Jeep Operation remains suspended. Public deployment requires completed application security and infrastructure acceptance and explicit approval.

See the [STRIDE threat model](M26_S0_THREAT_MODEL.md) and [approved milestone sequence](M26_SECURITY_ROADMAP.md).

## Repository baseline

The audited checkout was `main` at `a6c82d542896c3ad4146ae45acd53790c0f044b8`, matching the local `origin/main` tracking ref. The working tree was clean, with zero staged, unstaged, and non-ignored untracked files, including networking changes. The baseline was rechecked before creating the M26.S0.1 documents. Ignored local state includes caches, the virtual environment, source assets, terrain data, and saves. Remote state was outside the check.

| Local tag | Target commit |
|---|---|
| `milestone-20.4` | `d6ed898` |
| `milestone-21.1` | `e6b53d1` |
| `m21.5-authoring` | `36cbf16` |
| `m25.1.1-vehicle-sdk` | `0841438` |
| `m25.1.4-item-containment` | `e6afdb4` |
| `m25.1.5.1-magnetic-towing` | `d7576d6` |
| `m25.1.6.1-embedded-authoring` | `c5fe2b3` |
| `m26.1-client-server-foundation` | `cba12a2` |
| `m26.2-shared-world-registry` | `64adc97` |
| `m26.2.1-canonical-distributed-world` | `a6c82d5` |

The completed networking milestones are [M26.1 Client/server foundation](M26_1_CLIENT_SERVER_FOUNDATION.md), [M26.2 Shared world registry and replication contracts](M26_2_SHARED_WORLD_REGISTRY.md), and [M26.2.1 Canonical distributed world and pilot integration](M26_2_1_REPOSITORY_CONSOLIDATION.md). The wire protocol is version **2** and the runtime asset contract is **1**.

M26.3.1 has no implementation in the audited checkout or matching milestone commit in the inspected local refs. The catalog and collision projection include authored Jeep data. The network client publishes pilot motion, and the protocol has no Jeep entry, exit, occupancy, or driving commands. [Protocol schemas](../distributed/protocol.py#L124) · [Pilot adapter](../distributed/graphical.py#L57) · [Collision fingerprint](../distributed/arrival_view.py#L56)

## Architecture and source inventory

| Area | Observed behavior and sources |
|---|---|
| Entry points and bind | The server opens one plaintext asyncio TCP listener, defaulting to `127.0.0.1:7766`. The bind guard maps `localhost` to IPv4 loopback, accepts loopback or qualifying specific private or link-local addresses, and rejects wildcard and disallowed addresses. Server ports are configurable from 0 through 65535, with 0 selecting an ephemeral port. The world argument labels the fixed Arrival catalog. [Server CLI](../server.py#L11) · [Listener](../distributed/server.py#L240) |
| Client establishment | The client defaults to `127.0.0.1:7766`, accepts a host and port 1 through 65535, and defaults to an eight-second timeout. Its TCP connection carries no TLS. Single-player supervises the same server and client over an ephemeral loopback port reported on stdout. [Client CLI](../client.py#L11) · [Connection](../distributed/connection.py#L189) · [Main](../main.py#L120) · [Launcher](../distributed/launcher.py#L48) |
| Protocol and framing | A four-byte unsigned big-endian length precedes 1–65,536 bytes of UTF-8 JSON. The codec checks exact message fields, version, duplicate keys, numeric bounds and motion shape. Snapshot and change batches allow 128 unique object IDs. Version 2 and exact catalog compatibility are required, with no version negotiation. [Codec](../distributed/protocol.py#L124) · [Frame reader](../distributed/protocol.py#L193) · [Catalog](../distributed/catalog.py#L207) |
| Admission and dispatch | A compatible `hello` allocates one of 16 slots and a UUID session. The server queues `welcome` and a snapshot before subscribing the peer to updates in the same event-loop turn. `register` creates one approved pilot per session. Other client actions are `update`, `ping`, and `disconnect`. Registry updates check session authority, replication policy, epoch, sequence, tick and motion shape. Group mutation and fixture updates are internal. [Server](../distributed/server.py#L103) · [Registry](../distributed/world.py#L91) |
| Execution and teardown | One server loop runs handlers and per-peer writers. The server uses 12-second frame read and three-second write drain limits. An outbound queue holds up to 128 frames per admitted peer. Disconnect, EOF, timeout or shutdown triggers cleanup, including removal of the transient avatar and rollback of group grants. The client uses an asyncio worker thread, a locked latest-state handoff, a nominal 20 Hz transmit loop and roughly one-second pings. Reconnect allocates fresh session and avatar identifiers. [Peer queue](../distributed/server.py#L21) · [Teardown](../distributed/server.py#L178) · [Client worker](../distributed/connection.py#L15) |
| Catalog, replica and presentation | The package includes `__init__.py`, the [catalog](../distributed/catalog.py), [Arrival view](../distributed/arrival_view.py) and [projection](../distributed/arrival_projection.json), [replica](../distributed/replica.py), [interpolation](../distributed/interpolation.py) and [graphical adapter](../distributed/graphical.py). Supporting paths include the [projection exporter](../tools/export_network_catalog.py), [impairment check](../tools/check_network_impairment.py), [network regression suite](../tests/test_distributed_world.py) and [registry regression suite](../tests/test_shared_registry.py). |

## Security control matrix

Severity describes the gap if carried into a reachable production service. A partial control has a verified baseline behavior and a remaining gap. Planned controls belong to the roadmap.

| ID | Control | Status and source | Severity | Impact | Remediation |
|---|---|---|---|---|---|
| C01 | Network exposure | Partial. [Specific-address bind guard](../distributed/server.py#L240) | High | Reachability depends on routing, forwarding and host controls. An admitted peer receives world data. | Keep development private and verify EC2 network isolation in S7. |
| C02 | Transport confidentiality and integrity | Absent. [TCP listener](../distributed/server.py#L257) · [TCP client](../distributed/connection.py#L189) | Critical | On-path observation, alteration or endpoint impersonation can compromise game state and metadata. | Require TLS 1.3 mTLS before application traffic in S2. |
| C03 | PKI and peer verification | Absent. [Client handshake](../distributed/connection.py#L131) · [Server handshake](../distributed/server.py#L147) | Critical | Compatibility grants access without proof of server or client identity. | Establish private PKI and certificate profiles in S1. Validate chains, endpoint name and peer purpose in S2. |
| C04 | Principal identity and admission | Absent. [Peer identity](../distributed/server.py#L21) · [Snapshot allocation](../distributed/server.py#L160) | High | Temporary session IDs provide no durable attribution. A compatible peer can read the snapshot before avatar registration. | Map verified credentials to durable principals and enforce authorization before dispatch and snapshot access in S3. |
| C05 | Certificate lifecycle | Absent. [Admission and teardown](../distributed/server.py#L147) | High | Administrators lack a credential lifecycle and a way to cut off active access tied to compromised credentials. | Enforce expiry, renewal, revocation and active-session termination in S4. |
| C06 | Frame and schema validation | Partial. [Validation](../distributed/protocol.py#L89) · [Decoder](../distributed/protocol.py#L193) · [Fixture consumption](../distributed/graphical.py#L114) | Medium | Loosely typed metadata and fixture state can pass checks that presentation assumes were enforced. A single snapshot must fit both size limits. | Tighten semantic validation, normalize parse errors and verify bounds in S5. |
| C07 | Resource controls | Partial. [Peer queue](../distributed/server.py#L21) · [Read/write deadlines](../distributed/server.py#L67) · [Admitted slots](../distributed/server.py#L152) | High | Pre-admission concurrency and inbound rates lack application caps. Parsing and broadcasts share the loop with healthy peers. | Bound handshakes, inbound rates, queue bytes and application work in S5. Verify under load in S7. |
| C08 | Object ownership and stale updates | Partial. [Registry checks](../distributed/world.py#L126) · [Group rollback](../distributed/world.py#L218) | High | Session-level ownership and epoch checks protect current objects. Future actions require principal policy and server-owned transitions. | Add principal authorization in S3 and transaction validation in S6. |
| C09 | Gameplay authority | Partial. [Motion update](../distributed/world.py#L145) · [Local simulation](../distributed/graphical.py#L57) | High | The owning client can report physically implausible motion. Future vehicle actions would require authoritative occupancy and movement rules. | Enforce gameplay constraints server-side in S6. Keep M26.3.1 suspended. |
| C10 | Security audit trail and restart recovery | Partial. [Counters and logging](../distributed/server.py#L38) · [In-memory registry](../distributed/world.py#L65) | Medium | Events lack durable principal attribution. Restart creates a new world instance and resets the in-memory registry. | Add attributed security events in S3, lifecycle recovery in S4, and operational evidence in S7. |

## Verification scope

M26.S0 passed seven registry and presentation tests and ten networking tests. The networking suite passed after rerunning with ephemeral loopback socket access, which the initial sandbox denied. The evidence covers the development baseline, including framing, compatibility rejection, ownership and epoch checks, reconnect, group rollback and launcher lifecycle. No AWS environment or external listener was tested.
