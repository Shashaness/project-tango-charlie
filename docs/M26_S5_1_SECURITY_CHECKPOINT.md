# M26.S5.1 — Security repository checkpoint

Engineering accepted M26.S5 for development based on 69 focused tests and the reported native, lifecycle and resource measurements. This checkpoint contains accepted M26.S0–S5 work and the checkpoint documentation and artifact exclusions. AAA remains the architecture. M26.S6 is paused for checkpoint review, M26.3.1 remains suspended, and public deployment remains prohibited.

## Repository inventory

| Check | Observation |
|---|---|
| Branch and baseline | `main` at `a6c82d542896c3ad4146ae45acd53790c0f044b8`. |
| Upstream | Local `refs/remotes/origin/main` points to the same SHA. No remote fetch was performed. |
| Initial index | Zero staged files. |
| Initial working tree | 11 tracked modifications and 43 untracked proposed additions. The checkpoint adds two reports and extends the existing `.gitignore` and roadmap changes. |
| Ignored local content | Virtual environment, bytecode and lint caches, macOS metadata, original authoring source assets, local terrain and campaign saves. The ignored inventory contained 8,474 paths at the initial scan, mostly environment and terrain files. |
| Milestone tags | `milestone-20.4`, `milestone-21.1`, `m21.5-authoring`, `m25.1.1-vehicle-sdk`, `m25.1.4-item-containment`, `m25.1.5.1-magnetic-towing`, `m25.1.6.1-embedded-authoring`, `m26.1-client-server-foundation`, `m26.2-shared-world-registry`, `m26.2.1-canonical-distributed-world`. |

The exact proposal is listed below. The scoped changes add a versioned authored character registry, runtime identity and TLS/lifecycle policies, transport admission, parser and replication bounds, security telemetry, local administration and capacity tools, tests, documentation and inactive Wazuh examples. The dependencies now include `requirements-tls.txt` with `cryptography==50.0.2`, referenced by both the graphical and PKI requirements. The headless install uses the TLS manifest alone. The existing development manifest includes the graphical manifest and pins Ruff. No binary game assets are added.

## Credential and artifact audit

Read-only local scanning inspected the 54 initial candidate paths, rechecked all 56 final proposed paths, and examined all 844 named blobs reachable from the locally available refs. The historical pass scanned 826 blobs up to 4 MiB for private-key bodies, high-confidence cloud and access tokens, common password assignments and SQLite headers. A streaming pass checked the 18 larger Blender and GLB blobs for raw key, token and SQLite markers. History path checks also looked for common private-key, PKCS#12, credential store and runtime database names. No sensitive findings were identified. Local reflogs added no reachable objects to the scan scope, and a high-confidence commit-message marker check was clear. Content matches were classified by path and finding type, with no matched values printed. The generated certificate keys and package passwords in tests are disposable runtime values, and private-key header assertions are test assertions. No operational or production credential material belongs in the inclusion list.

The checkpoint extends Git exclusions to database files and sidecars, signed revocation artifacts, typical runtime TLS and password filenames, AWS configuration directories, and security log files and rotations. Known campaign saves and terrain data remain ignored. Operational identity, PKI, log and credential directories are kept outside the checkout. Filename rules supplement that custody policy, since arbitrary custom filenames cannot be reliably excluded. The scan does not establish absence of obfuscated secrets or credentials stored on unseen remote refs.

## Architecture and canon

The proposal preserves TLS 1.3 mutual authentication and pinned, independent development, production and local trust. The offline roots and distinct issuing authorities remain administrative resources. Verified runtime leaf policy is followed by explicit credential binding, persistent principal lookup, default-deny world and character authorization, and durable accounting. Signed revocation and local policy invalidation apply to active sessions and simulation grants. Admission, parser, queue and operational logging limits remain active. The wire version is **2**. Accepted client types, message field schemas and the frame payload ceiling match the baseline.

The seven authored character UUIDs were checked without modifying the registry. The initial assignments remain development bootstrap operations and do not activate production identities.

| Code | Character | Permanent UUID | Development assignment |
|---|---|---|---|
| CHAR-000 | Commander Kara Voss | `cc3edb73-0da9-464f-9c29-12ed1530cf75` | `shawn` |
| NPC-001 | Elias Mercer | `d2d5e86c-316f-4f0b-b83f-4a1405685811` | `ai.elias` |
| NPC-002 | Lena Sato | `59b7085f-3d68-49c2-9055-553d0a809350` | `ai.lena` |
| NPC-003 | Marcus Hale | `5e84e85c-89fc-4815-bee1-4e88a0599c24` | `ai.marcus` |
| NPC-004 | Amara Chen | `3c72506b-a473-4483-948f-ced3ce765452` | `ai.amara` |
| NPC-005 | Tomas Reyes | `81b750ab-25ff-4d48-8992-f5df7f196c0d` | `ai.tomas` |
| NPC-006 | Nora Bennett | `1e879286-879a-4665-8335-e1ca862cca66` | `ai.nora` |

The SHA-256 of `assets/worlds/arrival/characters.json` is `2b545541bb989fd5e0d9566d1688ab593e6c93b4e137d9664050a86a8c5546d7`. Character records remain independent of principal and credential state, transient pilot objects, sessions and world state.

## Verification environment

A temporary tree was built from `git archive a6c82d5` with the proposed changed and new files overlaid. Separate graphics/test and headless virtual environments were installed from the documented manifests against a temporary wheelhouse, with no inherited `PYTHONPATH` or system site packages. PyPI supplied the pinned cryptography wheel, and the remaining wheels were available from local caches. Both runtime environments passed `pip check`. A separate admin environment installed `requirements-pki.txt`, passed `pip check` and ran both administration CLI help commands. No package installs changed the canonical checkout.

The host was macOS arm64 with Python 3.14.10 and Python SSL OpenSSL 4.1.0. The headless environment resolved `cryptography 50.0.2`, `cffi 2.1.1` and `pycparser 3.12`. The test environment also resolved `glfw 2.10.2`, `numpy 2.5.3`, `Pillow 13.0.0`, `PyOpenGL 3.1.10`, `PyOpenGL-accelerate 3.1.10`, `tifffile 2026.9.20` and `ruff 0.17.0`. Both used pip 26.2.2. The supported network floor remains Python 3.13+ with TLS 1.3 and the verified-chain API on a compatible POSIX runtime. This is macOS verification. Python 3.13, Linux and EC2 were not qualified here. The wheelhouse and the observed versions are checkpoint evidence rather than a production dependency lock.

## Functional and regression evidence

The isolated export discovered 621 tests with zero discovery errors. The complete suite passed **621 of 621** in **320.199 seconds**, with zero failures, errors, skips or expected failures. The accepted M26.2.1 release recorded 569 of 569 in 313.246 seconds. The checkpoint has 52 more discovered tests. These timings are useful as a test execution record, and were not measured under a controlled performance comparison. [Accepted baseline](M26_2_1_REPOSITORY_CONSOLIDATION.md) The separate focused run passed all 69 security and networking tests. It exercised zero unauthorized application admission, plaintext rejection, identity and character authorization, lifecycle enforcement, and connection and grant cleanup. The recorded short-interval lifecycle probe enforced active expiry in 0.367 seconds and published revocation in 0.993 seconds. The accepted S5 60-second concurrent probe remains the longer cadence evidence.

Two independent OpenGL clients used temporary credentials and explicit separate assignments against the headless-only server. The two clients received 110 and 109 replicated motion updates, respectively. The headless process verified that graphics packages were absent and that it never imported PTC PKI administration modules. After the clients exited, the coordinator held zero sessions, zero queued bytes and the 50 authored world objects. Native authenticated single-player started and reaped both child processes on SIGTERM. Separate sandbox and Arrival probes rendered, using disposable save state for Arrival. The export contained the authored catalog, the seven-character registry and no CA signing keys.

Ruff passed on every proposed Python file. Full-tree Ruff reported 39 diagnostics, exactly matching the path, code, position and message of all 39 baseline diagnostics. The checkpoint leaves them in place. Python syntax parsing passed for 214 files, and Git whitespace and the proposed list checks passed.

The focused and full commands ran in the export from the fresh development environment, with `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` unset, and `PTC_PKI_PYTHON` set to an isolated Python that included the documented PKI dependencies.

```sh
python -m pip install --no-index --find-links "$PTC_WHEELHOUSE" -r requirements-dev.txt
python -m pip check
python -m unittest discover -s tests -v
for suite in resource_limits ptc_pki identity mutual_tls lifecycle distributed_world shared_registry; do
  python -m unittest discover -s tests -p "test_${suite}.py" || exit
done
```

The headless environment used the same install command with `requirements-tls.txt`. The native scratch probe verified a live dedicated server through that environment, then ran graphical clients and standalone modes through the development environment. The single-player probe launched `python main.py --single-player` and verified a clean supervised exit. Socket tests used ephemeral loopback listeners, and no public listener or production credential was used.

## Proposed Git checkpoint

Proposed message is `M26.S5.1: Establish AAA security foundation and hardened network transport`.

Proposed annotated tag is `m26.s5-security-foundation`. It was absent from the local refs.

After explicit engineering authorization, verify the reviewed tree and stage only the paths in the inventory below. Publication requires its own authorization.

```sh
git status --short --branch
git rev-parse HEAD
PTC_STAGE_LIST="$(mktemp)"
awk '/^[AM] [^ ]+  / { print $2 }' docs/M26_S5_1_SECURITY_CHECKPOINT.md > "$PTC_STAGE_LIST"
git add --pathspec-from-file="$PTC_STAGE_LIST"
git diff --cached --check
git diff --cached --name-status
git commit -m "M26.S5.1: Establish AAA security foundation and hardened network transport"
git tag -a m26.s5-security-foundation -m "M26.S5 development security foundation"
# After explicit publication authorization
git push --atomic origin main refs/tags/m26.s5-security-foundation
```

No staging, commit, tag or push has been performed. Outstanding production requirements and closure evidence are in the [acceptance exception registry](PTC_SECURITY_ACCEPTANCE_EXCEPTIONS.md).

## Exact proposed inclusion list

The list has 56 paths. The first column is the proposed Git status, with A for a new path and M for a modification. The final column classifies the path. The path-list SHA-256 is `7856f82a02df927e62476a772577dce655c6f77285850fd2584d03daa744be44`.

```text
M .gitignore  artifact exclusions
M README.md  repository documentation
A assets/worlds/arrival/characters.json  authored canonical data
M client.py  game networking runtime
A distributed/access.py  game networking runtime
A distributed/admission.py  game networking runtime
A distributed/characters.py  game networking runtime
M distributed/connection.py  game networking runtime
M distributed/launcher.py  game networking runtime
A distributed/limits.py  game networking runtime
M distributed/protocol.py  game networking runtime
M distributed/replica.py  game networking runtime
A distributed/revocation.py  game networking runtime
M distributed/server.py  game networking runtime
A distributed/telemetry.py  game networking runtime
A distributed/tls.py  game networking runtime
A docs/M26_S0_SECURITY_AUDIT.md  security or operational documentation
A docs/M26_S0_THREAT_MODEL.md  security or operational documentation
A docs/M26_S1_PKI_ADMINISTRATION.md  security or operational documentation
A docs/M26_S2_1_CERTIFICATE_POLICY.md  security or operational documentation
A docs/M26_S2_MUTUAL_TLS.md  security or operational documentation
A docs/M26_S4_CERTIFICATE_LIFECYCLE.md  security or operational documentation
A docs/M26_S5_1_SECURITY_CHECKPOINT.md  security or operational documentation
A docs/M26_S5_PROTOCOL_HARDENING.md  security or operational documentation
A docs/M26_SECURITY_ROADMAP.md  security or operational documentation
A docs/PTC_AAA_ARCHITECTURE.md  security or operational documentation
A docs/PTC_CERTIFICATE_PROFILES.md  security or operational documentation
A docs/PTC_CHARACTER_REGISTRY.md  security or operational documentation
A docs/PTC_ISSUER_RECOVERY.md  security or operational documentation
A docs/PTC_PKI_OPERATIONS.md  security or operational documentation
A docs/PTC_RESOURCE_LIMITS.md  security or operational documentation
A docs/PTC_REVOCATION_POLICY.md  security or operational documentation
A docs/PTC_RUNTIME_CREDENTIALS.md  security or operational documentation
A docs/PTC_SECURITY_ACCEPTANCE_EXCEPTIONS.md  security or operational documentation
A docs/PTC_SECURITY_ADMINISTRATION.md  security or operational documentation
A docs/PTC_SECURITY_TELEMETRY.md  security or operational documentation
A docs/PTC_WAZUH_INTEGRATION.md  security or operational documentation
A examples/wazuh/ptc-localfile.xml  inactive monitoring example
A examples/wazuh/ptc-rules.xml  inactive monitoring example
A requirements-pki.txt  dependency manifest
A requirements-tls.txt  dependency manifest
M requirements.txt  dependency manifest
M server.py  game networking runtime
M tests/test_distributed_world.py  regression verification
A tests/test_identity.py  regression verification
A tests/test_lifecycle.py  regression verification
A tests/test_mutual_tls.py  regression verification
A tests/test_ptc_pki.py  regression verification
A tests/test_resource_limits.py  regression verification
A tools/check_network_capacity.py  administration, local provisioning or capacity tooling
A tools/pki_lifecycle.py  administration, local provisioning or capacity tooling
A tools/pki_profiles.py  administration, local provisioning or capacity tooling
A tools/pki_store.py  administration, local provisioning or capacity tooling
A tools/ptc_identity.py  administration, local provisioning or capacity tooling
A tools/ptc_local_tls.py  administration, local provisioning or capacity tooling
A tools/ptc_pki.py  administration, local provisioning or capacity tooling
```
