# PTC resource limits

The dedicated server accepts an optional `--limits-config PATH` pointing to a small JSON object. Keys use the names below. Values are positive integers and may lower the defaults after relationship checks. The TLS configuration, identity store and protocol version remain independently configured.

| Key | Default | Boundary |
|---|---:|---|
| `sessions`, `pending`, `connections` | 16 / 16 / 32 | Admitted application sessions, pending TLS handshakes, and all application-managed sockets through teardown. |
| `source_pending`, `backlog`, `accepts_per_second` | 4 / 32 / 64 | Pending handshakes per source address, requested kernel accept backlog, and global TLS admission churn with a burst equal to the rate. |
| `handshake_seconds`, `shutdown_seconds`, `drain_seconds` | 5 / 1 / 3 | TLS handshake cutoff, TLS close deadline, and outbound drain deadline. |
| `messages_per_second`, `message_burst` | 40 / 80 | All post-hello frames per session, charged when their headers arrive. |
| `bytes_per_second`, `byte_burst` | 131,072 / 262,144 | All post-hello framed bytes, including the four-byte header. |
| `queue_frames`, `queue_bytes`, `global_queue_bytes` | 128 / 1,048,576 / 16,777,216 | Per-peer count and bytes, and aggregate bytes including the current in-flight frame per peer. |

Protocol v2 retains a 65,536-byte payload maximum. The initial client hello has a 2,048-byte cap. The current framed hello measured 468 bytes and the original authored-world snapshot about 22 KiB. The parser admits up to 16 structural levels, 32,768 matched structural tokens and 32 characters per numeric token. Snapshot and change lists and the client live replica remain capped at 128 records. If authored growth or richer replication cannot fit, a future approved protocol extension is needed. The server currently rejects an oversized encoded snapshot as a connection error.

### Allocation and failure boundaries

| Stage | Owner and bound |
|---|---|
| Before accept | OS owns TCP establishment, listen backlog and system socket tables. PTC requests a bounded backlog. Kernel drops, SYN exhaustion, and network path saturation require host or infrastructure controls. |
| TCP accept and TLS | The public asyncio accepted-socket interface means PTC applies caps before attaching OpenSSL. Rejected sockets close directly. A short-lived source record exists only during pending handshakes. TLS record, certificate and crypto buffers remain owned by OpenSSL and the transport within the connection and deadline caps. The accept loop yields after each accepted or rejected socket. |
| Post-TLS, principal lookup and hello | One coordinator task per managed socket, protected local SQLite reads, a single small hello and a 12-second read deadline. A connection that declines to finish application admission still occupies a total managed slot. |
| Session and parsing | Tokens are charged before reading the frame body. Depth and structural work are bounded before JSON decode. Strict UTF-8, exact fields, bounded metadata, numeric conversions, world validation and replica catalog checks precede mutations. Each session has one reader, one replication writer and one idle lifecycle watcher. |
| Replication and backpressure | Frame reservations remain until drain finishes or the writer cancels. Frames are shared in memory across recipients and charged to each recipient for budgeting. TLS transport write high/low marks of one and zero bytes force drain to wait for TLS user-space writes. Kernel send and receive buffers and TLS record overhead are separate. |
| Accounting and logging | Security events representing durable state changes commit in SQLite. The server's identity-accounting write path caps the database at 64 MiB. Short-lived journal overhead and checkpoint or PKI inventory growth require filesystem sizing. Operational event rates, aggregate cardinality and sink backlog are bounded. See [telemetry](PTC_SECURITY_TELEMETRY.md). |
| Lifecycle and teardown | CRL reads are capped at 4 MiB. Signed acceptance and local policy checks remain in force. Sessions are flushed or closed within the transport deadline, and reservations are released after cancellation. A final protocol error, when possible, is sent directly and is separately bounded by the small error schema and one attempted terminal dispatch per connection. |

A message or byte violation disconnects the session, with an error if it can be sent. Queue saturation and drain timeout close the affected peer rather than silently omit consequential messages. Other peers retain their FIFO ordering and independent writers. There is no automatic IP ban. Global churn limiting can still affect unrelated new connections when saturated, and per-source pending limits apply jointly to users behind one NAT. The application does not control upstream network bandwidth, kernel or OpenSSL internals. An OS or storage stall can delay synchronous DB checks and asyncio timers, so deadline qualification must include that failure mode.
