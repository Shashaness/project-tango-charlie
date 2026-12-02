# M26.S4 — Certificate lifecycle and revocation

Engineering accepted M26.S3 for development based on the 47 passing focused tests and functional verification. M26.S4 started on `main` at `a6c82d542896c3ad4146ae45acd53790c0f044b8`, matching the local `origin/main` ref. Accepted M26.S0–S3 work was present as unstaged and untracked files. No files were staged. M26.3.1 remains suspended and public deployment remains prohibited.

## M26.S3 reconciliation

The accepted identity store resolved verified credentials independently of session, character, object and grant identity. It exercised human and AI assignments, service snapshot access and denial of service registration, and durable security accounting. The amendment's repeatable bootstrap reused UUIDs but could reapply deliberately removed character permissions. The prior store also lacked individual credential suspension, world withdrawal, local grant revocation and a dedicated security administration guide. M26.S4 adds these operations, records future withdrawals so bootstrap honors them, and documents the migration limitation for past withdrawals. See [security administration](PTC_SECURITY_ADMINISTRATION.md).

## Lifecycle design

- **Authentication.** The existing TLS chain, role and endpoint checks remain. Both peers verify direct-issuer complete CRLs before exchanging protocol v2 frames. Runtime retains a signed accepted checkpoint and rejects rollback across restarts. Issuer inventory records expiry, fresh-key renewal, approved overlap deadlines, retirement, permanent revocation, and CRL publication. Client renewal preserves the principal and requires a separate explicit credential binding.
- **Authorization.** Local credential suspension, terminal retirement, principal suspension, world withdrawal, character removal and explicit grant revocation are administrative operations. Active policy rechecks stop invalid traffic, terminate affected sessions and invalidate their grants. Character withdrawal closes the associated session and removes its transient avatar. Permanent principal and character records survive.
- **Accounting.** Administrative mutations commit with their attributed events. Runtime checkpoints record CRL acceptance, rejection and issuer selection. Sessions and grants record the enforcement reason and applicable IDs. Passwords, keys and packages stay out of records. Pre-verification TLS telemetry remains part of M26.S5.

See [revocation policy and trusted-clock handling](PTC_REVOCATION_POLICY.md), [issuer rollover and compromise recovery](PTC_ISSUER_RECOVERY.md), and [runtime configuration](PTC_RUNTIME_CREDENTIALS.md).

## Verification and measurements

All 59 focused tests passed across lifecycle, PKI, identity, TLS, networking and registry suites. Lifecycle cases cover signed and local revocation, active expiry and stale CRL cutoff, grant termination, queued update rejection, preserved identities, approval and expiry of credential overlap, restart rollback protection, malformed-update fallback, wrong issuer and signatures, and independent issuer checkpoints. Prior TLS tests cover isolated development, local and production-equivalent trust, including sibling issuer rejection. The short-interval loopback cases use a one-second CRL refresh. Native two-client graphical operation and native authenticated single-player startup and supervised shutdown also passed. The dedicated graphical test finished with zero sessions and the 50 original authored objects.

| Observation | Measured loopback delay | Development target |
|---|---:|---:|
| Local credential retirement while idle | 0.513 s | ≤ 2 s |
| Local suspension and grant withdrawal with an update queued | 0.012 s | ≤ 2 s |
| Active certificate expiry | 0.261 s | ≤ 2 s |
| Active mandatory CRL expiry with malformed replacement | 0.151 s | ≤ 2 s |
| Published revocation with one-second test refresh | 1.008 s | Test only |
| Published revocation just after a refresh at the default 60-second cadence | 60.199 s | ≤ 65 s after file availability |

Delays were observed using a monotonic stopwatch until the affected session left the peer table and the grant cleanup event was present. Expiry timing relates the signed UTC deadline to the local monotonic clock. The 60-second probe staged a signed CRL immediately after forcing a refresh on a live loopback connection, then waited for grant and session removal. The reported time excludes issuer approval, CRL generation prior to publication, and distribution outside the local filesystem. These single-host observations do not qualify the deadlines under contention, storage stalls, event-loop delays, or resource exhaustion.

Focused commands from the repository root:

```sh
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/opt/homebrew/lib/python3.14/site-packages
export PTC_PKI_PYTHON=/opt/homebrew/bin/python3.14
for suite in lifecycle ptc_pki identity mutual_tls distributed_world shared_registry; do
  .venv/bin/python -m unittest discover -s tests -p "test_${suite}.py" || exit
done
```

The native probe ran `.venv/bin/python /tmp/ptc-m26-s3-graphics.py` with new disposable lifecycle material. A separate `main.py --single-player` probe verified CRL acceptance and SIGTERM cleanup. The default-cadence probe used the active-session fixture with `refresh=60` and a 65-second deadline. An initial networking regression run exposed a fixture shutdown race with unread TLS application data. Closing the server and listener before closing the raw test clients corrected the fixture and the suite passed. Ruff and Git whitespace checks passed.

## Engineering review

The runtime supports an explicitly pinned, coordinated issuer cutover. It accepts one peer issuer per live context. Simultaneous issuer overlap requires a separate approved design. Overlapping leaves under one issuer are supported with an approved deadline and CRL publication at that deadline. Configure and monitor authenticated delivery, time synchronization, publication schedules, checkpoint backups and security event retention. The host must protect its lifecycle state against administrative rollback. Production compromise ceremonies, delivery failover, and sustained-load deadline qualification remain open. No production credentials, AWS changes or public listeners were used. M26.S5 has not started.
