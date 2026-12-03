# PTC S7.1 local security verification report

The application was tested with disposable credentials and identity stores, bounded developer runs, and ephemeral loopback listeners. The negative evidence here comes from existing defensive regression fixtures, not an automated offensive workload. Claims below distinguish unit checks, actual TLS sockets, deterministic delivery and native playback. [Acceptance summary](M26_S7_1_APPLICATION_SECURITY_ACCEPTANCE.md) · [Control traceability](PTC_SECURITY_CONTROL_TRACEABILITY.md)

## Evidence by boundary

| Boundary | Verified locally | Still open |
|---|---|---|
| Authentication and alternate entry points | Dedicated server and graphical clients negotiate mandatory mTLS; supervisor uses the same authenticated path. Existing tests exercise TLS policy, issuer/environment separation, name/purpose, binding and version mismatch. | Patched and locked production builds, target identity/key custody. |
| Authorization and accounting | Existing live fixtures verify default-deny admission, character leasing, stale/invalid grant rejection and verified lifecycle events. Trusted group transactions stage before commit. Injected mandatory accounting failure denies admission without a published session. | Future world actions and visibility policy. Production quota alerts, archival, fault latency and restore. |
| Parser and resource bounds | Defensive fixtures cover parser, ingress, pending timeout, writer reservation and drain behavior. In a real TLS read-pause test the healthy observer received all 20 movement frames while the paused observer later read all 20 in order and received a pong. | Multi-source pending saturation, total-managed/churn behavior at target caps, live slow-consumer termination and actual global outbound saturation. |
| Protocol v3 | Current schemas and dispatch were reviewed. Only authenticated, authorized directions can mutate state. Cumulative ack is origin-only. Correction proof includes current session/object/epoch and an accepted checkpoint. Ordered resume discards pre-marker poses and grants no timing credit. Current fixtures cover stale binding, replay, exhausted history, correction deadline/retry, actual TLS gate rejection and grant, credential and principal invalidation during recovery. | Extended recovery under mixed adverse load remains unqualified. |
| Collision | Tests cover missing/digest-mismatched export, spawn overlap, terrain penetration, bounded patch exit, airborne progression/timeout, thin and partition-boundary walls, gate state, dense limits and unchanged accepted state. Native-controller routes exercise the authored patch. | The boundary exit has fixture coverage. Exact continuous terrain validation remains outside this run. Moving vehicles, movable support and wider terrain remain deferred. |
| Storage quota | Disposable SQLite store hit 67,108,864 bytes and returned `SQLITE_FULL`. All 13 accepted offline events survived. A separate live mTLS fixture denied admission at quota, emitted storage failures and released the existing grant and queue resources. After releasing only synthetic padding, admission resumed and all ten pre-existing records were preserved. | Production alerts and recovery with protected archival remain open. |
| Lifecycle | Focused runs observed active expiry at 0.222 s, local principal suspension and grant revocation at 0.012 s, and signed CRL cutoff at 0.997 s using the short-interval fixture. A separate ordinary seven-controller run with a 60 s CRL refresh measured 59.92 s from atomic file availability to affected client cutoff. It accepted 8,216 updates and retained six unaffected controllers. | Production-equivalent distribution and refresh under adverse load. Local availability excludes issuance and distribution; OS and SQLite scheduling can delay polling. |

Exact swept capsule-to-box checks cover exported AABBs, including thin boxes and partition boundaries. Terrain is sampled using authored height data. Alternate path witnesses prove feasibility in the modeled geometry, without establishing the exact route taken between samples. Unmodeled surfaces, conservative proxies and terrain between probes limit coverage. The coordinator still owns elapsed movement credit and only commits accepted poses. [Headless collision](PTC_HEADLESS_COLLISION.md) · [Protocol](PTC_PROTOCOL_V3.md)

The macOS loopback inventory exposed only one configured IPv4 source. A local bind preflight succeeded on 127.0.0.1 and returned EADDRNOTAVAIL for 127.0.0.2, 127.0.0.3 and 127.0.0.4. This review did not create aliases or qualify independent-source saturation. The project also retains the dedicated private Linux approval gate for live slow consumers and managed-socket, churn and aggregate queue stress. Default reference limits are 16 pending TLS handshakes, four pending per source, 32 managed sockets, 128 frames and 1 MiB per peer, 16 MiB aggregate queue storage, and a three-second outbound drain deadline. [Resource policy](PTC_RESOURCE_LIMITS.md)

## Reproducible checks

Run from the source root using the approved local development environment. Preserve the original workspace and create an isolated copy for the full suite. Omit the unrelated untracked `AGU-243.blend` from the copy. The working-tree asset check separately reproduces its known failure.

```sh
python -m unittest discover -s tests -q
for suite in identity lifecycle mutual_tls ptc_pki resource_limits distributed_world shared_registry gameplay_authority reconciliation collision_authority; do
  python -m unittest discover -s tests -p "test_${suite}.py" -q || exit 1
done
python -m unittest discover -s tests -p test_asset_references.py -q
python -m tools.check_accounting_quota --admission
python -m tools.check_collision_acceptance --authored-controller
python -m tools.check_reconciliation
ruff check --output-format concise
```

The test-local TLS fixture provisions keys in temporary directories. For native verification use the same ephemeral local TLS setup and two independent approved character assignments. Start the graphical clients, verify routed movement and v3 recovery, then verify both disconnect cleanly. The single-player supervisor should authenticate and reap the children on SIGTERM. Use a disposable save for standalone Arrival. The verification run used the pre-existing native scratch probe with the 800 ms publication interruption. The automated `test_distributed_world` suite and deterministic tool provide the checked-in recovery reproducers.

## Ordinary sustained capacity

The capacity harness has explicit 300-second and 1,800-second durations. In sustained mode the controller follows a smooth two-meter periodic path and sleeps part of each cycle. This stays inside the authored spawn area. The probe measures real mTLS and protocol v3 traffic. The seven-session run includes an approved principal suspension. The 16-session run uses seven controllers and nine observers. The probe tracks p99 as well as p50/p95. Sampled RSS over 128 MiB aborts a sustained run.

Before starting either sustained workload, the local gates were no unexpected disconnect or physical-motion rejection, active/sleeping rate at least 17/0.8 Hz, heartbeat p99 at most 150 ms, average CPU at most 70% of a core, server RSS at most 128 MiB, zero sink losses and cleared reservations after shutdown. Principal suspension must be observed within two seconds. These bounds allow margin above the short S6.2 reference of roughly 27% CPU, 51 MiB RSS and sub-15 ms p95. Advance to 30 minutes only after the five-minute run passes. Ordinary sustained traffic provides baseline measurements and does not cover the deferred mixed adverse qualification.

```sh
python -m tools.check_network_capacity --gated-sustained
```

## Wazuh readiness

The candidate rules use schema version 1, JSON decoding and the `ptc-server` service discriminator. The checked-in fixture verifies XML, unique rule identifiers, an applicable queue-budget event and exclusion of an ordinary allowed TLS event. Source review maps TLS/leaf to 110511, world admission to 110513, frame violations to 110515, resource saturation to 110516, trust/status to 110517, lifecycle/storage to 110518, and unauthorized gameplay to 110519. Twelve static JSON/regex cases matched the expected candidate outcomes. An allowed handshake, a single collision rejection and a three-count aggregate matched only the parent rule. A 12-count aggregate matched 110521. The gameplay candidate does not explicitly cover the new collision, checkpoint or airborne reasons. Durable administrative events need a protected exporter before rules for database-only events can be qualified.

Use a disposable, version-matched manager to test the sample JSON and rule dispositions with `wazuh-logtest`. Include positive and negative cases, then run an isolated agent/collector delivery test across a complete rotation. Verify offsets, duplicate handling, gap alarms, source identity and sink drop/failure evidence. Aggregate records contain counts without per-peer attribution; summing count is required in addition to checking line frequency. Test values below and above the candidate aggregate rule threshold and ensure correlation neither double counts nor silently discards low-count aggregates. Existing frequency rules alone do not demonstrate this. Operational Wazuh remains unqualified. [Candidate rules](../examples/wazuh/ptc-rules.xml) · [Wazuh rule testing](https://documentation.wazuh.com/current/user-manual/ruleset/testing.html) · [Wazuh rotation](https://documentation.wazuh.com/current/user-manual/manager/event-logging.html)


The initial five-minute run exposed a teardown race. Process shutdown could cancel a handler already awaiting cancellation of its per-peer monitor or writer, interrupting the remainder of session cleanup. The run ended with five sessions and five transient pilot records still in memory, even though queued bytes were zero. This also interrupted the associated close accounting. The fix shields one cleanup task and waits for it before removing the handler from the tracked task set. A deterministic TLS regression initiates disconnect, waits until monitor cleanup starts, and then closes the coordinator. It verifies grant termination is recorded once and the peer, lease, task, avatar and reservations are released. [Server cleanup](../distributed/server.py) · [Regression](../tests/test_distributed_world.py)


The five-minute rerun passed the development gate after the teardown fix. The trial accepted 25,101 motion proposals, recorded zero motion corrections, and enforced the planned principal suspension in 19.08 ms while the other controllers remained active. Heartbeat p50/p95/p99 was 4.80/12.13/14.42 ms. Active and sleeping publication averaged 19.56/0.98 Hz. Server CPU averaged 15.45% of one core and peak RSS was 47.0 MiB. The sampled peak was 16 descriptors, 23 asyncio tasks, 33 queued frames and 11,355 queued bytes. The pending-handshake peak was one. The database grew 20 KiB and the sink wrote 37 lines with zero dropped or failed records. Seven session closes and seven grant ends were accounted for. Final state contained 50 authored objects, zero sessions, zero application tasks and zero queued bytes. The run used seven controllers until the scheduled suspension and six afterward.

The thirty-minute follow-on passed the ordinary development gate with seven controllers and nine observers. It accepted 154,987 motion proposals and recorded zero rejections or corrections. Heartbeat p50/p95/p99 was 4.40/18.02/24.87 ms. Active/sleeping was 19.51/0.98 Hz, average CPU 29.28% of one core, peak RSS 50.60 MiB, and the final periodic RSS sample 34.09 MiB. Sampled peaks were 25 descriptors, 50 asyncio tasks and 92 queued frames. The absolute queued-byte peak was 38,835 and the pending TLS peak was one. Accounting grew 28 KiB and the operational sink wrote 38 lines. Server counters recorded all 16 session closes and seven grant ends. Final state retained 50 authored objects and cleared all sessions, application tasks, pending handshakes, managed sockets and queued bytes.

The sink reported zero drops or failures. The rate limiter suppressed 29 operational events during the run and still held an aggregate count of seven at process exit. These deferred events are separate from sink loss and are unresolved evidence for shutdown log completeness under P13/P14. The local gate measures ordinary workload capacity; mixed adverse and production target qualification remain open. Raw local run output is in `/tmp/ptc-s71-gated-final.jsonl`.

## S7.1A telemetry follow-up

The earlier seven-occurrence shutdown backlog is preserved above as S7.1 evidence. S7.1A adds a capped aggregate pass, a bounded sink drain and occurrence-level completion/loss counters. The dedicated regressions cover terminal cleanup, idempotence, failed writes and expiry. Repeat the ordinary gates with `python -m tools.check_network_capacity --gated-sustained`. [Finalization evidence](M26_S7_1A_TELEMETRY_FINALIZATION.md)


Both S7.1A ordinary workloads passed with zero pending or lost operational occurrences. The thirty-minute rerun confirmed all 64 occurrences across 40 records and returned all application and admission reservations to baseline in 1.947 ms through the coordinator's final snapshot. This closes the local graceful-shutdown backlog finding. Production sink-loss and archive qualification remain open.
