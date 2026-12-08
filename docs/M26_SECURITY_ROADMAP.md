# M26 security roadmap

This document preserves the approved milestone order. The acceptance criteria and PKI design below are proposed for engineering review. M26.3.1A through M26.3.1D are complete and accepted for isolated development. The production deferrals are tracked in the [Engineering TODO backlog](PTC_ENGINEERING_TODO.md). Engineering accepted M26.S0 and M26.S0.1, accepted M26.S1 for development, and authorized M26.S2. Engineering accepted M26.S2 and its verification evidence for development, subject to M26.S2.1 runtime certificate policy enforcement. The M26.S3 engineering amendment adopts AAA and adds the initial character registry. Engineering accepted M26.S3 for development based on 47 focused tests and functional verification and authorized M26.S4.

Baseline evidence is in the [security audit](M26_S0_SECURITY_AUDIT.md) and [STRIDE threat model](M26_S0_THREAT_MODEL.md).

## Approved milestones and proposed acceptance criteria

| Milestone | Deliverable | Measurable acceptance criteria |
|---|---|---|
| M26.S0 — Networking security audit and threat model | Baseline, control matrix, STRIDE assessment and roadmap. | Record the branch, SHA, working-tree state, tags, protocol, networking sources, lifecycle and Jeep status. Map each control gap to source evidence and remediation. Cover all six STRIDE categories and record residual risk per threat. Confirm documentation-only changes and record engineering review. |
| M26.S1 — PTC PKI and certificate administration utility | Design and implement offline root and separate server and client issuance with an administration utility. | In isolated test trust infrastructure, verify both issuer paths and certificate purposes using independent X.509 validation. Verify client-generated CSR issuance, reject unauthorized or invalid requests without issuing a certificate, and demonstrate protected optional PKCS#12 export and import. Show that development and production trust differ and that release and game-host inventories contain zero CA signing keys. |
| M26.S2 — TLS 1.3 mutual authentication | Use Python standard SSL facilities for both runtime peers. | Complete a TLS 1.3 mTLS connection and the existing compatibility handshake. Verify rejection of plaintext, older TLS, absent or untrusted client certificates, wrong peer purpose, and wrong server name. Each rejected connection must receive zero application snapshots and allocate zero PTC sessions. Exercise the secured local launcher under the same trust requirements. |
| M26.S3 — Persistent principal identity and authorization | Map credentials to permanent UUID principals and authorize world visibility and actions by identity class. | Verify approved and denied operations for human, AI and service identities against a reviewed permission matrix. Verify that unknown or disabled principals receive zero snapshots or grants. Confirm that the same UUID survives reconnect, restart and credential rotation while session and world object IDs retain independent lifecycles. Correlate admitted and denied actions to security records without exposing secrets. |
| M26.S4 — Certificate expiration, renewal, and revocation | Enforce lifecycle policy for both peer types and terminate affected active sessions. | Reject expired and revoked certificates on new connections. Verify renewal into the same principal and terminate revoked active sessions and their world grants within an approved, measured time bound. Test restart, stale or unavailable status, and issuer replacement against documented failure policy and recovery objectives. |
| M26.S5 — Protocol hardening and resource limits | Enforce bounded parsing, semantically valid message handling, and resource budgets. | Test valid frames at supported size and record limits and reject malformed or out-of-policy frames with zero registry mutation. Measure concurrent handshakes, inbound rate, queued bytes, CPU, memory and healthy-peer latency under the approved workload. Demonstrate enforcement of each configured budget and return to the baseline resource envelope after the load ends. |
| M26.S6 — Server-side gameplay authority validation | Make the server enforce gameplay invariants and grant transitions. | Verify that approved actions succeed and out-of-policy actions cause zero shared state mutations. Exercise stale grants, concurrent transitions, disconnect and revocation. Verify that invalid motion is rejected and that server-authorized transitions apply atomically. Use vehicle occupancy and transfer requirements as design inputs while M26.3.1 remains suspended. |
| M26.S7 — Adversarial testing and security acceptance | Collect reviewable application and infrastructure evidence on the intended deployment target. | Trace every audit control and STRIDE threat to verification or an explicitly accepted residual risk. Verify private reachability, authorized management, separation of trust, logging, lifecycle recovery, and approved S5 load thresholds on the target environment. Obtain recorded application security and infrastructure sign-off plus explicit authorization before public deployment. |

## Proposed PTC PKI design

| Area | Proposal for engineering review |
|---|---|
| Hierarchy | Offline PTC Root CA. Separate server and client issuing authorities. CA signing keys must never reside on the game server. |
| Certificates | X.509 v3 using ECDSA P-256 and SHA-256. Use established cryptographic implementations and explicit certificate profiles for each issuer and leaf purpose. |
| Transport | TLS 1.3 with mandatory mutual authentication and server endpoint name validation. Use Python standard SSL facilities for runtime networking. The secured implementation requires authenticated transport on every game network path. |
| Provisioning | VPN-style client provisioning. Support client-generated private keys and CSR enrollment. Optionally support centrally generated client profiles with secure distribution using password-protected PKCS#12 credential packages. |
| Identity | Permanent UUID principal identifiers. Maintain separate certificate, principal, session, and world object identities. Server, human player, AI agent, and service identities have independent roles and lifecycle records. |
| Lifecycle | Require certificate revocation and active-session termination. Permit credential rotation without changing the principal UUID. |
| Environments and tooling | Maintain separate development and production trust infrastructures. Evaluate the Python `cryptography` library for PKI administration in M26.S1. |

### Proposed certificate validity

| Certificate | Proposed validity |
|---|---|
| Root CA | 20 years |
| Server and client issuing CAs | 5 years each |
| Server certificate | 90 days |
| Client certificate | 1 year |

All validity periods remain subject to engineering approval.

## Intended deployment and approval gate

The target is a headless PTC server on an AWS EC2 `t3a.medium` instance. Engineering acceptance requires evidence for the private network path, ingress and management policy, least-privilege host operation, runtime key custody, security logging, recovery and operating capacity. Public deployment remains prohibited until application security and infrastructure acceptance are complete and explicit approval is recorded.

## Open engineering decisions

- Agree on issuer and leaf profiles, certificate subject and SAN conventions, key usages and extended key usages, trust bundle distribution, and CA custody and recovery responsibilities.
- Approve enrollment proof and authorization, the optional central profile distribution process, password delivery, administrative privileges, and the PKI administration dependency.
- Decide how credentials map to permanent principals, how identity classes and roles are stored, and which principals can access worlds, snapshots and gameplay operations.
- Approve validity periods, renewal windows, revocation representation and refresh, active-session termination deadline, and behavior when lifecycle data is stale or unavailable.
- Set the private EC2 connectivity and management design, logging retention, recovery objectives, and numeric budgets for rate, concurrency, queue bytes, CPU, memory and healthy-peer latency.
- Define authoritative gameplay invariants and identify sign-off owners for application security, infrastructure and residual risk.

## M26.S1 implementation evidence

Implemented the isolated [PKI administration utility](M26_S1_PKI_ADMINISTRATION.md), [certificate profiles](PTC_CERTIFICATE_PROFILES.md), and [operator procedures](PTC_PKI_OPERATIONS.md). Disposable tests exercised distinct trust domains, offline root custody during leaf issuance, both enrollment workflows, purpose and chain checks, protected package handling, and exclusive filesystem writes. Final focused verification passed 11 PKI tests, including OpenSSL strict verification, seven registry tests, and ten networking tests. The headless server dependency list and protocol v2 remain unchanged.

Review exceptions are production artifact scanning and qualification of the production administration environment, which require the approved packaging and deployment context. No production credentials were generated. See the [verification record and remaining decisions](M26_S1_PKI_ADMINISTRATION.md#verification-record).

## M26.S2 implementation evidence

Implemented mandatory TLS 1.3 mutual authentication for the dedicated server, graphical client and single-player launcher. The supported runtime uses standard Python SSL and issuer-specific trust. Disposable loopback tests verified same-root issuer separation, cross-environment rejection, zero application admission for rejected peers, and protocol v2 operation. See the [TLS verification and performance report](M26_S2_MUTUAL_TLS.md) and [runtime credential contract](PTC_RUNTIME_CREDENTIALS.md).

M26.S1 production PKI custody, dependency qualification, issuer recovery and release artifact inspection remain open. M26.S2 evidence is local development evidence. Public deployment requires application and infrastructure acceptance, and M26.3.1 remains suspended.

## M26.S2.1 runtime certificate policy

Both peers independently inspect the verified leaf before exchanging PTC frames. The runtime requires role-specific EKU, end-entity Basic Constraints and digital-signature-only Key Usage in addition to the existing issuer and SAN checks. See the [certificate policy report](M26_S2_1_CERTIFICATE_POLICY.md) and [installation and credential contract](PTC_RUNTIME_CREDENTIALS.md).

## Mandatory M26.S5 handshake telemetry

M26.S5 must evaluate failed handshake counters, authentication failure categories, handshake timeout metrics, pre-admission connection limits, aggregated abuse detection, rate-limited security logging, and compatibility with external monitoring including Wazuh. Record implementation decisions and evidence for each before M26.S5 acceptance. Attribute a connection to a principal only after successful peer and principal-identity verification.

## M26.S3 AAA and character identity

PTC formally organizes security around authentication, authorization and accounting for people, AI agents, services, simulation nodes and administrators. The [AAA architecture](PTC_AAA_ARCHITECTURE.md) maps the approved milestones to the three responsibilities. The [character registry](PTC_CHARACTER_REGISTRY.md) defines the seven canonical characters, deployment and administration commands, and the boundary to future persistent simulation.

M26.S3 adds an environment-scoped SQLite identity store, explicit certificate bindings and world grants, controller assignments, and structured accounting. The architecture keeps principal, credential, session, character, object, world instance and authority grant identities distinct. The wire protocol remains version 2. M26.3.1 remains suspended, and public deployment remains prohibited.

M26.S3 verification passed 47 focused tests and native two-client and single-player smoke probes. The tests verified repeatable development bootstrap, durable distinct identities, default-deny admission and character access, and attributable assignment and grant events. See the [commands, results and limits](PTC_AAA_ARCHITECTURE.md#m26s3-verification). Engineering accepted these results for development.

## M26.S4 lifecycle enforcement

The runtime now enforces direct-issuer signed CRLs, expiration, local suspension and grant withdrawals on both entry and active sessions. Permanent character and principal identities survive rotation and teardown. See the [M26.S4 implementation and measurements](M26_S4_CERTIFICATE_LIFECYCLE.md), [revocation policy](PTC_REVOCATION_POLICY.md), and [issuer recovery](PTC_ISSUER_RECOVERY.md). Public deployment remains prohibited, M26.3.1 remains suspended, and Engineering accepted the M26.S4 development evidence and authorized M26.S5.

M26.S4 local verification passed 59 focused tests, native graphical and single-player probes, and a default-cadence revocation probe. Production deadline qualification remains scheduled for M26.S5 and M26.S7.

## M26.S5 protocol and telemetry

M26.S5 implements bounded pre-handshake admission, ingress and queue defenses, protocol v2 parser validation, and structured operational telemetry with isolated Wazuh candidates. See [verification and capacity evidence](M26_S5_PROTOCOL_HARDENING.md), [resource policy](PTC_RESOURCE_LIMITS.md), and [Wazuh integration candidate](PTC_WAZUH_INTEGRATION.md). M26.S6 is authorized for implementation. M26.3.1 remains suspended and public deployment remains prohibited.

Engineering accepted M26.S5 for development based on 69 focused tests, four capacity scenarios, and the native graphical and single-player checks. A seven-controller concurrent CRL run invalidated the target grant in 60.030 seconds and preserved six healthy sessions. Multi-source saturation and sustained mixed adverse workloads remain production acceptance exceptions, as do target-host qualification and live Wazuh evaluation.

## M26.S5.1 repository checkpoint

The [checkpoint report](M26_S5_1_SECURITY_CHECKPOINT.md) records the exact proposed contents, architectural and canon reconciliation, credential scan, clean runtime installation, regression verification and proposed Git operations. The [production acceptance exception registry](PTC_SECURITY_ACCEPTANCE_EXCEPTIONS.md) retains the unresolved requirements and their closure evidence. Engineering subsequently accepted publication of M26.S5.1 and authorized M26.S6.

The clean macOS export passed all **621 full-suite tests** and all **69 independent focused tests**, with native two-client and single-player, sandbox and Arrival verification. The local candidate and reachable-history scan identified no sensitive findings under its documented checks. The published baseline is `04ad38792cda3f42e3a81106bd3a001a0844068c` on `main`, referenced by annotated tag `m26.s5-security-foundation`. Production acceptance exceptions remain open.

## M26.S6 gameplay authority

The [M26.S6 report](M26_S6_GAMEPLAY_AUTHORITY.md) records the pilot acceptance boundary, atomic group staging, bounded rejection accounting and verification. Engineering accepted M26.S6 for development with S6-01 local reconciliation and S6-02 authoritative collision and terrain validation outstanding. Engineering review is required before M26.S7 begins or M26.3.1 resumes.


## M26.S6.1 authoritative client reconciliation

Engineering authorized protocol v3 for S6-01. The [reconciliation report](M26_S6_1_CLIENT_RECONCILIATION.md) records implementation and verification. S6-02 remains open. Engineering review is required before M26.S6.2 or M26.S7.

## M26.S6.2 authoritative terrain and collision

Engineering accepted M26.S6.1 and closed S6-01 for the verified pilot scope. M26.S6.2 was authorized for S6-02. The [collision authority report](M26_S6_2_COLLISION_AUTHORITY.md) records the supported authored Arrival patch, reconciliation and lifecycle evidence, and remaining scope. Engineering review precedes M26.S7. M26.3.1 remains suspended and public deployment remains prohibited.

## M26.S7.1 local application security acceptance

Engineering accepted S6.2 for development and closed S6-02 for the verified networked pedestrian patch. Wider terrain, moving geometry and dynamic support remain open. S7.1 produced a local protocol v3 application review, a candidate source inventory and a private Linux qualification plan. Production dependencies and infrastructure remain gated. Stop for engineering review before S7.2. M26.3.1 remains suspended and public deployment remains prohibited. [Acceptance review](M26_S7_1_APPLICATION_SECURITY_ACCEPTANCE.md) · [Production exceptions](PTC_SECURITY_ACCEPTANCE_EXCEPTIONS.md)

## M26.S7.1A telemetry and protocol v3 source checkpoint

Engineering accepted S7.1 for local development. S7.1A adds bounded final operational delivery accounting after mandatory teardown and prepares the exact protocol v3 source overlay. The proposed annotated tag is `m26.s7.1-protocol-v3-candidate`, a development candidate. Production dependencies and operating infrastructure remain gated. Stop for engineering review before S7.2. [Telemetry finalization](M26_S7_1A_TELEMETRY_FINALIZATION.md) · [Source checkpoint](M26_S7_1A_SECURITY_CHECKPOINT.md)

### M26.3.1A Generalized world objects and simulation authority (complete)

The owner authorized isolated gameplay work from the accepted runtime persistence checkpoint. Mandatory AAA and the existing pedestrian validation remain in force. M26.S7.2C.1F, M26.S7.2C.2, M26.S7.3 and M26.S7.4 remain open as deferred production gates. Public deployment remains prohibited. [Architecture and object audit](M26_3_1A_WORLD_OBJECT_AND_SIMULATION_AUTHORITY_ARCHITECTURE.md) · [Engineering TODO](PTC_ENGINEERING_TODO.md)

### M26.3.1B Functional stations, occupancy and simulation authority (complete)

Protocol v4 adds atomic entry, exit and cleanup for the stationary Arrival Jeep driver station with character lease checks, scoped authority, durable accounting, and replica convergence. Engineering accepted B for development after the owner completed the combined B/C graphical walkthrough. The deferred production gates stay in the Engineering TODO. [Station implementation and acceptance](M26_3_1B_FUNCTIONAL_STATIONS_AND_SIMULATION_AUTHORITY.md)

### M26.3.1C Networked Jeep operation (complete)

Protocol v4 adds typed Jeep movement under the occupied driver grant, atomic chassis and avatar replication, dynamic parked station transitions, and moving-vehicle quarantine. The owner passed all 12 combined B/C graphical acceptance criteria. Engineering accepted C for development and authorized D. [Implementation and walkthrough](M26_3_1C_NETWORKED_JEEP_OPERATION.md)

### M26.3.1D Parked world object persistence (complete)

The existing L1 recovery store now supports the independently parked Arrival Jeep alongside grounded-pilot recovery. Focused verification covers an abrupt coordinator crash while driving, migration, stale and invalid records, and re-entry after restart. The owner passed all 10 restart criteria, bringing combined B/C and D graphical acceptance to 22 of 22. M26.3.2 awaits separate authorization. [Parked object recovery](M26_3_1D_PARKED_WORLD_OBJECT_PERSISTENCE.md)
