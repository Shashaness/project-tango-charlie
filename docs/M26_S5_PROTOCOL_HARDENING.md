# M26.S5 — Protocol hardening, resource limits and security telemetry

Engineering accepted M26.S4 for development, including its 59 focused tests and lifecycle measurements. M26.S5 began on `main` at `a6c82d542896c3ad4146ae45acd53790c0f044b8`, matching the local tracking ref. Prior accepted work remained present as unstaged or untracked files, with an empty index. AAA remains the architecture. The canon and protocol v2 remain unchanged.

## Implementation and audit

The supported asyncio accepted-socket interface allows PTC to bound accepted sockets before starting TLS. The coordinator caps pending TLS work, per-source pending sockets, total managed sockets and admitted sessions. It accounts for ingress before decoding and charges queued and in-flight replication bytes. The parser bounds structure and numeric work and rejects unsafe object policies. Local replica validation also compares network rows against the authored catalog.

The [resource limit and ownership table](PTC_RESOURCE_LIMITS.md) covers every processing stage, including pre-accept OS resources, TLS, principal and lifecycle lookups, snapshots, replication, accounting and teardown. The [telemetry schema](PTC_SECURITY_TELEMETRY.md) gives supported classifications, aggregation, durable-accounting behavior, and logging failure outcomes. [Wazuh examples](PTC_WAZUH_INTEGRATION.md) are candidates for an isolated integration review.

S3 identity and control tests remain part of the focused gate. S4 lifecycle state, explicit issuer pins and protected SQLite accounting remain in the normal path. The latest local tests exercise both authorized traffic and defensive boundary checks. Issuer overlap, release qualification, storage monitoring, and production delivery remain open as recorded in S4. See [AAA](PTC_AAA_ARCHITECTURE.md) and [revocation](PTC_REVOCATION_POLICY.md).

## Measured local capacity

Run `python -m tools.check_network_capacity --sessions 1 2 7 16 --seconds 12` from the repository root using the TLS dependencies. The tool is fixed to ephemeral loopback and generates disposable credentials. At 16 sessions it uses seven active controllers and nine read-only observers. Motion is active for 60% of each run, then sleeps. The harness paces new connections to honor pending-per-source policy. The first 16-session attempt with simultaneous observer setup hit that policy, and the paced rerun passed.

| Sessions | Median TLS setup / app admission, ms | Heartbeat p50 / p95, ms | Active / asleep, Hz | CPU, % of one core | Sample / peak RSS, MiB | Steady FDs / tasks | Peak queue bytes | DB growth / security output |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | 2.86 / 4.93 | 8.48 / 11.04 | 19.42 / 0.98 | 6.87 | 45.97 / 45.98 | 10 / 5 | 23,192 | 8 KiB / 5 lines |
| 2 | 1.16 / 5.26 | 8.94 / 14.59 | 19.43 / 0.98 | 11.97 | 46.22 / 46.24 | 11 / 8 | 23,826 | 12 KiB / 10 lines |
| 7 | 1.07 / 6.07 | 5.51 / 13.15 | 19.60 / 0.98 | 25.58 | 47.84 / 47.92 | 16 / 23 | 27,104 | 20 KiB / 35 lines |
| 16 | 1.05 / 5.86 | 4.06 / 16.21 | 19.61 / 0.98 | 31.78 | 51.42 / 51.61 | 25 / 50 | 33,780 | 28 KiB / 36 lines |

Setup/admission timings are controller-worker samples. Heartbeat percentiles combine controller and observer samples where available, and include loopback and scheduling. All final snapshots of server metrics showed zero pending and managed connections, zero queued bytes, and eight process descriptors. Steady queue samples were empty under this ordinary workload. The reported security output predates moving initial CRL and issuer-selection records into the dedicated sink, so those two startup records are excluded. Local principal suspension during the seven-controller run was visible to the client in **0.125 seconds** while the other controllers continued.

A 12-second local Apple M3 Pro run with peak RSS near 52 MiB and an application event loop consuming about 32% of a core supports testing the intended EC2 target. It does not predict cloud capacity. The target's sustained credits, storage latency, Wazuh overhead, simultaneous handshakes and Linux/OpenSSL behavior need separate qualification. AWS lists two vCPUs and a 20% baseline per vCPU for `t3a.medium`. [AWS burstable instance baseline](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/burstable-credits-baseline-concepts.html)

## Verification record

All 69 focused tests passed across resource limits, PKI, identity, TLS, lifecycle, networking and shared registry. The local graphical probe ran two authenticated clients with their own grants and verified motion replication. Native single-player completed supervised shutdown. Standalone sandbox and Arrival opened and rendered.

Focused commands from the repository root:

```sh
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/opt/homebrew/lib/python3.14/site-packages
export PTC_PKI_PYTHON=/opt/homebrew/bin/python3.14
for suite in resource_limits ptc_pki identity mutual_tls lifecycle distributed_world shared_registry; do
  .venv/bin/python -m unittest discover -s tests -p "test_${suite}.py" || exit
done
.venv/bin/python -m tools.check_network_capacity --sessions 1 2 7 16 --seconds 12
```

The graphical probe was `.venv/bin/python /tmp/ptc-m26-s3-graphics.py` with disposable loopback identities. A separate `main.py --single-player` probe checked native startup and bounded cleanup on SIGTERM. A scratch probe used the existing active-session test fixture and seven standard connection workers, published normal motion continuously, and staged a signed CRL just after refreshing with the 60-second default. The affected grant and session ended after **60.030 seconds**. The coordinator processed **8,223 updates**, and all six unaffected sessions remained online. This measures time from local file availability to enforcement, excluding distribution. The short lifecycle suite also observed active expiration within 0.217 seconds, idle local retirement within 0.504 seconds, and stale CRL cutoff within 0.118 seconds.

During development, using a zero TLS high-water mark prevented otherwise healthy drain completion. A high mark of one byte with a low mark of zero resolved it. The raw TLS closure fixture now waits for application cleanup rather than assuming it finishes before the client receives TLS closure. Earlier parser and accounting test fixture mistakes were corrected. Final focused tests, native checks, lint and whitespace checks passed.

## Verification limits

Defensive fixtures exercise parser rejection, a stalled handshake and a lowered per-source pending cap, token bucket limits, queue and in-flight release, simulated slow drain, bounded log aggregation, durable-accounting denial and recovery, S2 issuer-policy rejection and S4 active lifecycle enforcement. Full 16-way pending saturation from distinct sources, live slow-reader stress, and long mixed hostile workloads remain unqualified. Storage timeouts in SQLite limit lock waits but do not bound operating-system stalls. Wazuh manager and delivery were outside the local tests. Engineering review should retain these as exceptions to production acceptance.
