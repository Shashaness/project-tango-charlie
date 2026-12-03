# PTC security telemetry

Use `server.py --security-log PATH` to write one operational JSON event per line to an owner-only file in an owner-only directory. Without this option the server emits operational JSON to stderr alongside its process diagnostics. The rotating file keeps the active 8 MiB log and three backups. Restrict access to the directory, and use an approved export path for any consumer that should not have access to server credentials. A bounded asynchronous sink holds up to 256 pending records and records drops or write failures in server metrics. Durable administrative accounting remains SQLite-backed independently of the operational sink.

## Schema version 1

| Fields | Meaning |
|---|---|
| `schema_version`, `timestamp`, `service`, `environment` | Schema, UTC event time, service label and trust environment. |
| `aaa`, `event`, `reason`, `severity`, `outcome` | AAA category, stable event family and reason, severity and outcome. |
| `source`, `credential`, `issuer`, `principal`, `session`, `character`, `world`, `world_instance`, `grant`, `object` | Context present only when available. An observed transport source is not a user identity. Pre-verification events have no verified credential or principal. Unrecognized principals are not attributed. Applicable context can be null or omitted. |
| `count`, `aggregated` | Number of represented occurrences and whether the record aggregates multiple events. Aggregates omit connection-specific identity to avoid false attribution. |

The event families cover TCP acceptance and all limit rejections, TLS success, timeout, reliably recognized certificate failures, post-handshake leaf policy and lifecycle checks, access denial, invalid application frames, message and byte limits, queue limits and slow consumers, session and grant outcomes, and storage failures. OpenSSL evidence can distinguish verification failure and certain missing-certificate errors. Generic handshake failures stay generic. Signed CRL accept/reject and issuer selection use the same operational schema and are also durable in the checkpoint.

The standard server event budget is eight operational records per second with a burst of 16. Excess events aggregate by fixed event family, reason and outcome. The periodic metrics report tracks total occurrences, suppressed record count, pending aggregates, and operational sink loss. Aggregates count occurrences, which is distinct from the number of output lines. Durable sampled runtime denials share a global allowance of four per second with a burst of eight. Required administrative changes, admitted sessions and applicable grant lifecycle records remain mandatory and are not sampled.

On an unavailable or full mandatory accounting store, the coordinator denies unrecorded admission and stops the affected operation or session. Teardown still removes in-memory grants and releases queue reservations. A failed write may leave a missing durable outcome. The coordinator emits a storage failure event when the operational sink is available. Production operation must supervise and retain audit archives, protect journals and checkpoints, watch capacity and drop counters, and page on loss of mandatory accounting. SQLite persistence and log rotation do not provide remote tamper evidence. See the [Wazuh candidate configuration](PTC_WAZUH_INTEGRATION.md).

## Graceful finalization

After listener, session, grant and admission teardown, the coordinator makes one final pass over pending aggregate keys. It attempts at most 64 summaries and explicitly counts excess occurrences as abandoned. This single pass leaves the normal token bucket and periodic flush policy unchanged. The sink has a 0.5-second final drain budget. Final metrics are collected after the drain and reported at INFO during healthy shutdown. A deadline classifies queued or in-flight records without a confirmed completion as abandoned. Failure metrics use a best-effort nonblocking stdout diagnostic when the operational destination is impaired.

| Metric family | Meaning |
|---|---|
| `generated_occurrences` | Coordinator emissions when generated, before the normal limiter. |
| `individual_occurrences` and `aggregated_occurrences` | Events represented by individual and summary records submitted to logging. These count occurrences even if the sink later fails. |
| `aggregate_pending` and `aggregate_abandoned` | Occurrences awaiting a summary or explicitly left unrepresented. |
| `sink_submitted`, `sink_written`, `sink_failed`, `sink_dropped`, `sink_abandoned`, `sink_pending` | Sink record counts. Pending includes in-flight writes. The corresponding fields ending in `_occurrences` count the events represented by those records. |
| `sink_lifecycle_occurrences` | Lifecycle records submitted directly, outside the coordinator's limiter and generated counter. |
| `sink_drain_seconds`, `sink_deadline_expired`, `shutdown_seconds` | Observed worker wait, deadline indicator and total graceful teardown through final metrics. |

Coordinator conservation is generated = individual + aggregated + aggregate pending + aggregate abandoned. Sink conservation is submitted = written + failed + dropped + abandoned + pending. In the CLI's single-sink configuration, sink submitted occurrences equal coordinator individual plus aggregate submissions plus direct lifecycle occurrences. `suppressed` is a historical count of normal limiter suppression and can overlap successfully written summaries.

Written means the local destination handler completed its write and stream flush. It does not attest filesystem sync, independent log export or downstream analysis. Forced exit, storage and process I/O stalls, or a lost diagnostic channel can reduce available evidence. SQLite durability and operational monitoring remain separate. [S7.1A report](M26_S7_1A_TELEMETRY_FINALIZATION.md)
