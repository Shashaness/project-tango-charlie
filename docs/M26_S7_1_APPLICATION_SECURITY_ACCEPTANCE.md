# M26.S7.1 application security acceptance

M26.S6.2 is accepted for development in the supported networked pedestrian patch. S6-01 and the supported slice of S6-02 are closed for that scope. The accepted S6.2 evidence was 643 isolated regression tests, 91 focused tests, 280 of 280 authored-controller samples, protocol v3 recovery, native replication, authenticated single-player, sandbox and Arrival. Dynamic support, moving vehicles, broader coverage and production collision qualification remain open.

S7.1 is a **local review with production blockers**. The disposition below separates the reviewed protocol v3 source candidate from a production release artifact. M26.3.1 remains suspended and public deployment remains prohibited. Stop for engineering review before M26.S7.2. [Traceability](PTC_SECURITY_CONTROL_TRACEABILITY.md) · [Verification](PTC_ADVERSARIAL_TEST_REPORT.md) · [Private infrastructure plan](PTC_PRIVATE_EC2_QUALIFICATION_PLAN.md)

## Repository checkpoint and proposed contents

The branch is `main` at `04ad38792cda3f42e3a81106bd3a001a0844068c`. It is the commit referenced by the published annotated tag `m26.s5-security-foundation`. The index was empty. No changes were committed, tagged or pushed in this review. The existing working tree contained the accepted S6, S6.1 and S6.2 deltas. The unrelated untracked `assets/blender/environment/AGU-243.blend` was preserved and excluded from the isolated verification copy.

| Inventory group | Proposed contents relative to the published checkpoint |
|---|---|
| Modified protocol and authority source | `distributed/arrival_view.py`, `catalog.py`, `connection.py`, `graphical.py`, `protocol.py`, `server.py`, `world.py`; `engine/renderer.py`; `game/player_control.py`. |
| Added source | `distributed/collision.py`, `reconciliation.py`, `validation.py`; `game/contact_queries.py`, `pilot_limits.py`. |
| Authored data | Modified `distributed/arrival_projection.json` and added `distributed/arrival_collision.json`. The latter is 27,903 bytes with SHA-256 `980708fe62c2ce1e13cae34842882a23f2280c03cfa278cc3f230f42225b1ef8`. Motion protocol v3 and the layout digest bind the current authored data, spawn locations and collision contract. |
| Tests | Modified `tests/test_distributed_world.py`, `test_resource_limits.py`; added `test_collision_authority.py`, `test_gameplay_authority.py`, `test_reconciliation.py`. |
| Verification tooling | Modified `tools/check_network_capacity.py` and `export_network_catalog.py`. Added `check_accounting_quota.py`, `check_collision_acceptance.py`, `check_movement_acceptance.py`, `check_reconciliation.py`. |
| Milestone and architecture docs | Existing roadmap, AAA and acceptance registry updates. Added the S6, S6.1, S6.2 and S7.1 reports and their protocol, simulation, world validation, headless collision, spatial, traceability, adversarial and private EC2 companion documents. |
| Exclusions | Unrelated Blender authoring, local credentials and stores, CA signing material, save data, temporary logs, test output, virtual environments and generated caches. Final platform artifact attestation remains P15. |

No dependency manifest changed relative to the checkpoint. The seven permanent character UUIDs remain represented by the unchanged canonical file with SHA-256 `2b545541bb989fd5e0d9566d1688ab593e6c93b4e137d9664050a86a8c5546d7`. The proposed checkpoint is a development review inventory. Reproduce it from the tagged baseline and the selected working-tree paths, with a sorted manifest of included paths and hashes before any later signing. [Character registry](../assets/worlds/arrival/characters.json) · [Collision projection](../distributed/arrival_collision.json) · [Protocol v3](PTC_PROTOCOL_V3.md)

## Dependency and release review

The local headless environment reported CPython 3.14.10, interpreter OpenSSL 4.1.0, and `cryptography==50.0.2` with a separate bundled OpenSSL 4.0.3. The headless dependency set included CFFI and pycparser. `pip check` passed and the runtime started with no NumPy, GLFW or OpenGL installed. The native verification checked that the headless process did not import PKI administration modules. A clean temporary runtime installed offline from the checkpoint wheelhouse, passed dependency checks and loaded 50 authored objects. The cached macOS cryptography wheel matched its published PyPI SHA-256. The checkpoint wheelhouse supplies known versions for local reconstruction. Its contents do not attest a Linux release. [Published CPython build](https://www.python.org/downloads/release/python-31410/) · [PyPI version provenance](https://pypi.org/project/cryptography/50.0.2/)

The December OpenSSL advisory lists affected ranges that include both observed builds. The issues have specific feature and input preconditions. PTC applicability was not established by this review. Resolve the interpreter and wheel-linked OpenSSL independently before the production artifact gate, with a patched distribution build or documented vendor backports. Upstream lists 4.1.1 and 4.0.4 fixes, and PyCA documents OpenSSL 4.1.1 in the 51.0.0 wheels. Treat those as qualification candidates and rerun TLS, certificate policy, PKI and lifecycle tests against the selected locks. The current manifests remain unchanged. [OpenSSL advisories](https://openssl-library.org/news/vulnerabilities/) · [PyCA changelog](https://cryptography.io/en/latest/changelog/#v51-0-0)

The sensitive-artifact pass inspected source-like files in the proposed working tree and matching text changes reachable through local refs. It checked private-key delimiters and recognizable cloud and GitHub access-token formats, and scanned source candidate paths for key, bundle and database extensions. The one matching source path and one history commit came from a PKI unit test checking PEM headers. The pass emitted counts and source categories only. No candidate sensitive file extensions or access-token patterns matched. This bounded scan does not provide entropy, binary metadata, remote history or comprehensive secret assurance. Run a full approved dependency and artifact scanner in private Linux qualification. [Checkpoint scan evidence](M26_S5_1_SECURITY_CHECKPOINT.md)

To reproduce the clean macOS headless install from the approved cached wheels:

```sh
python3.14 -m venv "$TEMP_RUNTIME"
"$TEMP_RUNTIME/bin/python" -m pip install --no-index --find-links "$PTC_WHEELHOUSE" -r requirements-tls.txt
"$TEMP_RUNTIME/bin/python" -m pip check
"$TEMP_RUNTIME/bin/python" -c 'from distributed.world import Registry; print(len(Registry().objects))'
```

## Review blockers

Open evidence includes distributed-source admission and live slow-reader stress, sustained mixed adverse workload, production-equivalent revocation and storage failure, tested protected archival, Wazuh manager/collector and log-loss validation, patched locked Linux dependencies, exact release artifact inspection and independently approved private host qualification. Local loopback measures do not establish EC2 capacity or deployment authorization. [Exception register](PTC_SECURITY_ACCEPTANCE_EXCEPTIONS.md)

## Local verification

The final isolated suite passed all 645 tests with zero failures, errors or skips, against the 643-test baseline. The focused suites passed 93 tests against the 91-test baseline. The two new tests cover cancellation-safe shutdown and ordered delivery after a real authenticated observer pauses reading. Additional assertions exercise principal invalidation while correction is outstanding and patch-boundary rejection. The native two-client probe produced two successful recoveries following one 800 ms publication hold per client, with a maximum coordinator recovery time of 55.69 ms. Native single-player reaped both children, sandbox and Arrival rendered, and the headless import contract passed. The workspace asset-inventory probe reproduced the AGU exception independently. Repository-wide Ruff retained the 39 baseline diagnostics. [Operational evidence](PTC_ADVERSARIAL_TEST_REPORT.md)


Both ordinary sustained gates passed. The 30-minute, sixteen-session run accepted 154,987 motion updates with zero rejections, and shutdown released all live sessions and reservations. Seven operational events remained in the aggregation backlog at shutdown even though the sink reported zero drops. Downstream event completeness, mixed adverse load and target qualification remain open.
