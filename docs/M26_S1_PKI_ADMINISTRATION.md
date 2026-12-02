# M26.S1 — PTC PKI and certificate administration

Engineering accepted M26.S0 and M26.S0.1 and authorized M26.S1. Implementation uses the canonical baseline at `a6c82d542896c3ad4146ae45acd53790c0f044b8` on `main`, matching the local `origin/main` reference. The three accepted audit documents were present as untracked files at the checkpoint. The audit and threat model were preserved byte-for-byte, and the roadmap now records engineering acceptance and implementation evidence.

[Certificate profiles](PTC_CERTIFICATE_PROFILES.md) define what the authority issues and verifies. [PKI operations](PTC_PKI_OPERATIONS.md) covers commands, enrollment, custody and recovery.

## Architecture

Development and production each use their own copy of this hierarchy, with distinct roots, issuing keys and state directories.

```mermaid
flowchart TD
    R["Offline PTC root CA"] -->|Signs| S["Server issuing CA"]
    R -->|Signs| C["Client issuing CA"]
    S -->|Issues| L["Server leaf with DNS or IP SANs"]
    C -->|Issues| A["Human, AI or service leaf with principal URI SAN"]
    E["Client key and signed CSR"] -->|Approved enrollment| C
    L --> G["Game host receives leaf key and public trust material in M26.S2"]
    A --> P["Client receives signed certificate or protected PKCS#12"]
```

`tools/ptc_pki.py` is the CLI. `tools/pki_profiles.py` constructs and checks X.509 profiles. `tools/pki_store.py` manages custody, issuance, package validation and the SQLite inventory. Initialization, CA creation and leaf issuance are distinct operations. Leaf issuance reads the selected issuer key and validates the public chain. The headless runtime and protocol v2 are unchanged.

## Dependency inventory

| Component | Role and verification |
|---|---|
| Python `cryptography==50.0.2` | Selected and pinned in [requirements-pki.txt](../requirements-pki.txt) for P-256 key generation, X.509 and CSR signing and verification, encrypted PKCS#8 and PKCS#12. Verified with the existing Python 3.15.2 administration interpreter. Install in a dedicated administration environment. |
| `cffi` and `pycparser` | Transitive dependencies observed at 2.1.1 and 3.12. Versions depend on interpreter and platform. Review and lock the deployment-specific resolution before production administration. |
| Python standard library | CLI, interactive password prompts, path and permissions checks, SQLite inventory and UUID v4. The utility uses POSIX ownership and filesystem semantics. |
| OpenSSL CLI 3.5.9 | Independent strict chain and certificate purpose verification in tests. Administration commands use the Python library. |

Use a supported Python and platform with a reviewed wheel set. Qualify that exact interpreter, OS and dependency set before operating a production authority. The existing headless Python 3.14.10 environment ran the networking regressions without installing the PKI dependency. See the library's [X.509 API](https://cryptography.io/en/latest/x509/reference/) and [serialization API](https://cryptography.io/en/latest/hazmat/primitives/asymmetric/serialization/).

## Verification record

| Command | Result |
|---|---|
| `PYTHONDONTWRITEBYTECODE=1 python3 -W error::ResourceWarning -m unittest discover -s tests -p test_ptc_pki.py` | 11 passed, including independent OpenSSL strict chain, purpose, DNS and IP checks. |
| `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -s tests -p test_shared_registry.py` | 7 passed. |
| `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -s tests -p test_distributed_world.py` | 10 passed with local socket access. Listeners used ephemeral loopback addresses. |
| `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -s tests -p test_ptc_pki.py` | Expected optional-dependency skip in the game environment. |
| `.venv/bin/ruff check tools/pki_profiles.py tools/pki_store.py tools/ptc_pki.py tests/test_ptc_pki.py` | Passed. |

An initial PKI test run exposed unclosed SQLite connections and an overly broad artifact test glob that matched the leaf certificate. Both were corrected and the final suite passed. Early lint findings were also corrected. CLI workflow tests inject disposable secrets at the prompt boundary. Interactive terminal behavior and the production administration environment require separate qualification.

## Integration requirements and remaining decisions

M26.S2 must configure TLS 1.3-only contexts with required mutual verification and SAN-based endpoint checks. It must enforce the intended issuing branch and PTC leaf purpose, with environment-specific trust configured independently of anything supplied by a peer. A common root by itself permits both issuing branches as candidates. See the [profile enforcement requirements](PTC_CERTIFICATE_PROFILES.md#runtime-handoff-for-m26s2).

This utility uses an operator-controlled ceremony and `--approve` as the local issuance authorization boundary. A CSR proves possession, while identity proofing and approval records remain operator responsibilities. Identity classes are inventory and profile metadata. M26.S3 owns principal resolution and gameplay authorization. M26.S4 owns revocation, renewal automation, and active-session termination.

Production review still needs custody roles, an approval record format, trust fingerprint distribution, dependency locks, issuer rotation and recovery policy, and runtime compatibility for the selected key and package formats. No production keys or credentials were generated. No deployable release package was produced or inspected, so the artifact check covers repository contents, dependency separation, and the disposable runtime credential layout. A production artifact scan and EC2 acceptance remain required. M26.3.1 remains suspended, and public deployment remains prohibited.
