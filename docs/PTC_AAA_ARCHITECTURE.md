# PTC AAA architecture

Project Tango Charlie adopts authentication, authorization, and accounting as its security architecture for human players, AI agents, services, simulation nodes, and administrators.

| Responsibility | M26.S3 boundary |
|---|---|
| Authentication | TLS 1.3 mutual authentication establishes key possession and verifies the leaf profile, intended issuer and trust environment. The certificate's principal URI, leaf fingerprint, and issuer fingerprint must match an explicit binding in the environment's identity store. |
| Authorization | An enabled principal needs an eligible role and an explicit world grant before the server reads the PTC hello or prepares a snapshot. A pilot registration needs an explicit character controller assignment. Control of the transient pilot also requires the existing session, object, epoch and sequence checks. |
| Accounting | Persist structured events for administrative changes, access outcomes, session closure, and transient authority grants. The protected identity database owns the event sequence. Runtime events are also emitted as JSON through the server logger. |

## Identity domains

| Identifier | Owner and lifetime |
|---|---|
| Principal UUID | Security administration. Persists across credentials, connections and coordinator restarts. |
| Certificate credential | Issuing authority. A leaf fingerprint and the exact issuer fingerprint identify a binding to the certified principal. Renewal can bind a different leaf to the same principal. |
| Network session UUID | Server. Created for an admitted connection and discarded on disconnect. |
| Character UUID | Authored character registry. Persists across controllers, credentials, sessions and restarts. |
| World object ID | World definition or runtime registry. The network pilot object is transient and is removed on disconnect. |
| World instance UUID | Server. Identifies one running instance of the named world and changes on restart. |
| Simulation authority grant | Server. A transient grant has its own identifier and is scoped to the session, character assignment, demo object and authority epoch. Its accounting record persists after it ends. |

The canonical character code and principal alias are administrative lookup values. Neither confers access. The server uses the UUID verified in the certificate, the stored credential binding and the explicitly configured permissions. Local single-player provisions a separate temporary identity database and trust environment. The launcher removes both at shutdown.

## Role policy

| Class and role | World snapshot and ping | Character control and demo registration |
|---|---|---|
| Human `player` | Explicit world grant required | Explicit human character assignment required |
| AI `ai_actor` | Explicit world grant required | Explicit AI character assignment required |
| Service `observer` | Explicit world grant required | Denied |
| Service `service`, simulation `simulation_node`, human `administrator` | Denied on the game wire | Denied on the game wire |

Services and simulation nodes follow the same credential and principal model. This milestone defines no elevated operations for them. Administrators use the local administration command under a trusted OS account with ownership of a private database directory. CLI events record the acting OS UID and the affected principal UUID. The CLI does not authenticate a network administrator or make an administrator role a gameplay permission.

The server rechecks access when it admits peers and before dispatch and queued delivery. Revoking a controller assignment makes subsequent character authorization fail. Grants are exclusive in a running world coordinator and released at session teardown. M26.S4 rechecks credential validity, CRLs, local status, and grants during active sessions. Approved overlapping bindings stay usable only while the certificates and local permissions remain current. Distributed grant coordination and persistent character state remain future work. See [security administration](PTC_SECURITY_ADMINISTRATION.md).

## Accounting event definitions

Each JSON record has a UTC timestamp, environment, outcome, reason code and relevant principal UUID, character UUID, certificate fingerprint, session UUID, actor, world, world instance, grant, object and epoch. Fields without a safe applicable value are null. TLS failures before verified identity never enter accounting as an attributed principal.

| Event | Meaning |
|---|---|
| `principal_provisioned`, `principal_status_changed`, `credential_bound`, `credential_status_changed` | An administrator created a principal, changed its enabled state, approved a certificate binding, or changed a credential’s local status. |
| `world_access_assigned`, `world_access_removed`, `world_access`, `session_closed` | Explicit world grant or withdrawal, admission or denial, and session teardown. |
| `character_control_assigned`, `character_control_removed` | A persistent controller mapping changed. Neither event creates a simulation grant. |
| `character_access` | A transient pilot registration authorized by the mapping, or a denied character check such as missing assignment, wrong target, or a conflicting active lease. |
| `simulation_grant_created`, `simulation_grant_withdrawn`, `simulation_grant_ended`, `simulation_update` | Transient pilot grant lifecycle and rejected registry update attempts. Accepted per-frame motion is not written to durable accounting. |

The issuer inventory accounts for issuance, renewal, retirement, revocation and CRL generation. Runtime checkpoints account for CRL acceptance and rejection, pinned issuer selection and client-side lifecycle rejection.

Administrative policy changes and their events commit in the same SQLite transaction. Runtime events describe an in-memory world. The database is host-local and does not provide tamper resistance against its owner, centralized retention, or multi-host consistency. Pre-application handshake telemetry and resource controls remain mandatory M26.S5 work.

## Milestone mapping

| Milestone | AAA responsibility |
|---|---|
| M26.S0 and M26.S0.1 | Audit authentication, authorization and accounting controls and threats. |
| M26.S1 | Establish authentication trust and approved issuance. |
| M26.S2 and M26.S2.1 | Verify runtime authentication and leaf certificate purpose before application traffic. |
| M26.S3 | Resolve authenticated principals, enforce authorization and persist attributed accounting. |
| M26.S4 | Enforce credential lifecycle, invalidate access and account for lifecycle changes. |
| M26.S5 | Harden pre-admission and message handling and implement security telemetry across AAA. |
| M26.S6 | Validate gameplay authorization and simulation grant transitions server-side. |
| M26.S7 | Verify AAA and its operational evidence against the acceptance gate. |

## M26.S3 verification

The engineering checkpoint was `main` at `a6c82d542896c3ad4146ae45acd53790c0f044b8`, matching the local tracking ref. The accepted security work was present as unstaged and untracked files. No files were staged and no commit or push was made.

| Focused suite | Passed |
|---|---:|
| Identity and character registry | 4 |
| TLS and principal admission | 14 |
| Networking and process lifecycle | 11 |
| Shared registry | 7 |
| PKI administration | 11 |

The test commands were run from the repository root using the existing Python 3.14.10 runtime and ephemeral loopback listeners where applicable.

```sh
export PYTHONDONTWRITEBYTECODE=1 PTC_PKI_PYTHON=/opt/homebrew/bin/python3.14
export PYTHONPATH=/opt/homebrew/lib/python3.14/site-packages
for suite in identity mutual_tls distributed_world shared_registry ptc_pki; do
  .venv/bin/python -m unittest discover -s tests -p "test_${suite}.py" || exit
done
```

The tests cover all canonical assignments, repeated bootstrap, approved development certificate binding, identity reopen and rotation, suspend and removal, and attributed accounting. They include successful TLS peers denied admission for unknown, unbound or suspended principals and an observer that receives a snapshot but cannot register. An attempt to take a second active grant for the same character leaves the world snapshot unchanged. Existing networking tests still reject updates to another session's object.

The native scratch probe `.venv/bin/python /tmp/ptc-m26-s3-graphics.py` ran two graphical clients with different principal and character assignments. Both received 109 replicated motion updates and the coordinator finished with zero sessions and 50 authored objects. Standalone sandbox and Arrival rendered successfully. A separate `main.py --single-player` probe verified native startup and supervised SIGTERM shutdown. These checks used disposable loopback trust and establish local behavior. Performance under load, coordinated grants across world instances, centralized accounting, production custody, and deployment approval remain open.

M26.S5 implements pre-admission telemetry and host-local operational log budgets. See [security telemetry](PTC_SECURITY_TELEMETRY.md). Centralized collection and long-term retention remain deployment decisions.

## M26.S6 gameplay acceptance

Authentication and authorization gate proposal submission. The coordinator checks live credential and grant status, character lease, object authority and epoch before applying gameplay policy. It commits accepted state before replication. Bounded rejection accounting preserves verified principal, credential, session, character, world instance and grant context when applicable. Persistent invalid motion can end the transient grant and session. Accepted movement does not generate per-proposal durable records. [Simulation authority](PTC_SIMULATION_AUTHORITY.md) · [World-state validation](PTC_WORLD_STATE_VALIDATION.md)


Protocol v3 binds motion responses and the resume marker to world instance, session, object and epoch. The server maps the binding to the live transient grant and rechecks credentials, assignment and grant status during recovery. The correction fence leaves accepted state and movement credit intact. Bounded accounting covers correction outcomes and termination reasons. [Protocol v3](PTC_PROTOCOL_V3.md) · [Recovery policy](M26_S6_1_CLIENT_RECONCILIATION.md)

M26.S6.2 places geometric acceptance after live credential, world, character, object and grant checks, and before pose commitment or replication. Collision denials use the existing attributed, bounded accounting path. An expired airborne publication or persistent collision violations can end the transient grant. [Collision authority](M26_S6_2_COLLISION_AUTHORITY.md)

## M26.S7.1 traceability

Local protocol v3 evidence covers mandatory mTLS, explicit world and character grants, and server-owned pose acceptance across dedicated, graphical and single-player entry points. Identity and event attribution are resolved before admission. Mandatory accounting failure is fail-closed, with a disposable 64 MiB quota exercise, live mTLS admission denial and audited recovery. Production retention, mixed demand, downstream correlation and patched runtime qualification remain open. [Original control traceability](PTC_SECURITY_CONTROL_TRACEABILITY.md) · [Local verification report](PTC_ADVERSARIAL_TEST_REPORT.md)
