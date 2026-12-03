# M26.S7.1A protocol v3 security source checkpoint

Engineering accepted M26.S7.1 for local development. This proposed checkpoint includes the accepted S6 through S7.1 changes and S7.1A telemetry finalization. Production acceptance remains blocked. M26.3.1 remains suspended and public deployment remains prohibited. Stop for engineering review before S7.2. [Telemetry finalization](M26_S7_1A_TELEMETRY_FINALIZATION.md) · [Exception register](PTC_SECURITY_ACCEPTANCE_EXCEPTIONS.md)

## Baseline and inventory

The working branch is `main`. HEAD and the published annotated `m26.s5-security-foundation` tag both resolve to `04ad38792cda3f42e3a81106bd3a001a0844068c`. The index was empty. The [sorted SHA-256 inclusion inventory](M26_S7_1A_SOURCE_INVENTORY.sha256) defines the exact modified and new file overlay onto that commit. `git ls-tree` of that commit defines the remaining inherited files and modes. The companion [inventory digest](M26_S7_1A_SOURCE_INVENTORY_DIGEST.sha256) hashes the inventory bytes. These two approval artifacts are outside the staging overlay to avoid self-reference.

The overlay includes the modified and new protocol v3, movement authority, correction, collision, telemetry, tests, verification tools, and documentation paths. Current dependency manifests are inherited without modification. The staged inventory is empty. The overlay lists 20 modified and 27 new candidate files, all unstaged or untracked. The separately excluded authoring work consists of the modified `assets/blender/environment/hangar.blend` and `assets/models/environment/hangar.glb`, and the untracked `AGU-243.blend`, `hanger_white.blend`, `repair_station_white.blend`, `repair_station_white_long.blend` and `AGU-243.glb` in their existing asset directories. All remain in the original workspace. The isolated verification copy uses baseline versions of the two tracked hangar assets and omits the unrelated untracked assets. The overlay excludes private keys, credential packages, runtime databases, signing inventories, CRL checkpoints, operational logs, campaign saves, virtual environments and temporary verification artifacts. The reconstructed candidate passed 651 tests with the separate elevation inputs.

The unchanged canonical character file SHA-256 is `2b545541bb989fd5e0d9566d1688ab593e6c93b4e137d9664050a86a8c5546d7`, preserving the seven permanent character UUIDs. Arrival collision export SHA-256 is `980708fe62c2ce1e13cae34842882a23f2280c03cfa278cc3f230f42225b1ef8`. Arrival layout projection SHA-256 is `e38d6f490056b26722ff65b9e3eaa7f5b2924d41764912f3a6397b4763bfd847`. The coordinator loads the bound collision data through the existing layout compatibility contract.



## Reconstruct and verify

Create the source tree by exporting the baseline and copying only verified overlay files into it. The git index and the working tree are independent of this operation.

```sh
set -eu
checkpoint_root=$(mktemp -d)
inventory=docs/M26_S7_1A_SOURCE_INVENTORY.sha256
shasum -a 256 -c "$inventory"
git archive --format=tar 04ad38792cda3f42e3a81106bd3a001a0844068c > "$checkpoint_root/baseline.tar"
tar -xf "$checkpoint_root/baseline.tar" -C "$checkpoint_root"
rm "$checkpoint_root/baseline.tar"
while IFS= read -r line; do
  candidate_file=${line#*  }
  mkdir -p "$checkpoint_root/$(dirname "$candidate_file")"
  cp -p "$candidate_file" "$checkpoint_root/$candidate_file"
done < "$inventory"
```

The headless registry loaded all 50 authored objects from the exact export without an `hgt/` directory. The native authored-controller verifier rejected the layout without the separately supplied elevation data. With the original local tiles supplied it can reproduce the graphical projection. These ignored inputs remain outside the Git overlay. Qualification of any graphical package must account for their provenance, distribution rights and exact compatibility. The ordinary headless capacity runs exercise the committed collision projection without opening those tiles.

The graphical verification used these separate elevation inputs:

```text
5da4bd6a922f3d25a382fcbdd9fff4b685edf50d088bc767ab1d5decbcf08781  hgt/n33_w110_1arc_v3.tif
b03cbc78118eefe96a2ee3a34075e4b63efb79a1fd41a1d17ea7bca330c2612c  hgt/n33_w111_1arc_v3.tif
8512464b1d68604a08f4be2a773531906de7d0a9cd00319f209d14e0eba5cea3  hgt/n33_w112_1arc_v3.tif
4510f229011d759ab039a1ee39fe1fbc3fe2cac721d08f91a1fad402be2a6984  hgt/n34_w110_1arc_v3.tif
705119751006c04b7ac19d8faa297cc3695841e0e85e0d418e2fd50a53d36208  hgt/n34_w111_1arc_v3.tif
6df7447f2c12e0085dd4ce1954a3105d8539016e3528e4ff51bc021b43a2cccf  hgt/n34_w112_1arc_v3.tif
c0c075b36c940237bd8fe201dee6abb38a25a1c718b142a60ccf1e856e47e5ef  hgt/n35_w110_1arc_v3.tif
718a0d1ec44071078d9804aa77ec8c914f3ea503d9d024174078676036c2a071  hgt/n35_w111_1arc_v3.tif
a4351cefb03d76cdfcba88365cfefc17a8522bbd11d927976928c23178868640  hgt/n35_w112_1arc_v3.tif
```

## Sensitive-artifact scan

The exact candidate is the immutable baseline plus the hashed overlay. The local scan examined 395 source-like text files among its 509 paths and searched text changes reachable through local Git refs. It checked PEM private-key delimiters, recognizable cloud and GitHub token shapes, and key, bundle or SQLite filenames. One PEM-marker match in both candidate and history was a test assertion in `tests/test_ptc_pki.py`. There were zero cloud or GitHub token matches and zero matching key, bundle or database filenames. This was a bounded pattern scan covering the locally available history. It did not scan binary asset metadata, entropy, remote-only history or release artifacts.

## Dependencies and production gate

| Component | Observed in the macOS headless verification runtime |
|---|---|
| CPython | 3.14.10 |
| Interpreter SSL | OpenSSL 4.1.0 |
| cryptography | 50.0.2 |
| cryptography backend | Bundled OpenSSL 4.0.3 |
| Transitive Python runtime | CFFI 2.1.1 and pycparser 3.12 |
| SQLite | 3.54.1 |

The unchanged manifests are `requirements-tls.txt`, `requirements-pki.txt`, `requirements.txt` and `requirements-dev.txt`. The runtime package continues to pin cryptography 50.0.2. The interpreter and the wheel bundle must be qualified independently. [S7.1 dependency and provenance review](M26_S7_1_APPLICATION_SECURITY_ACCEPTANCE.md)

| Upstream advisory | Affected branches relevant to the local review | Feature scope and candidate fixes |
|---|---|---|
| CVE-2026-120665 | 4.1.0–before 4.1.1 and 4.0.0–before 4.0.4 | ECH-enabled client name verification. No application ECH configuration was found in the PTC runtime review. Fixes in 4.1.1 and 4.0.4. |
| CVE-2026-123780 | Same 4.1 and 4.0 ranges | TLS/DTLS server transcript buffering. An absent ECH configuration alone does not rule out exposure. Confirm the exact selected runtime and patch status. Fixes in 4.1.1 and 4.0.4. |
| CVE-2026-120667 | Same 4.1 and 4.0 ranges | Oversized DER re-encoding. The advisory identifies input-size preconditions, and PTC has bounded CRL input. Fixes in 4.1.1 and 4.0.4. |
| CVE-2026-120666 | Same 4.1 and 4.0 ranges, 3.5.0–before 3.5.10, and 3.0.0–before 3.0.24 | AES-SIV use with a particular input order. PTC's runtime source does not call this mode directly. Fixed versions begin at the upper endpoints listed. |
| CVE-2026-121482 | Same 4.1 and 4.0 ranges and 3.5.0–before 3.5.10 | CRL distribution point evaluation. PTC uses locally staged signed CRLs. The upstream CMS path was outside this review. Fixes in 4.1.1, 4.0.4 and 3.5.10. |

This is an upstream version and source review. Production applicability and the selected binary build remain unqualified. Candidate Linux selections are an advisory-cleared distribution CPython 3.14 using patched OpenSSL 3.5.10 or later, OpenSSL 4.1.1 or later, or documented vendor backports for the approved branch. PyCA 51.0.0 wheels are a candidate because the vendor reports they bundle OpenSSL 4.1.1. Resolve CFFI and other transitive requirements, provenance and current advisories on the selected platform before locking. Complete SBOM, hash locking, patched binary inspection and full qualification in S7.2. [OpenSSL advisories](https://openssl-library.org/news/vulnerabilities/) · [PyCA changelog](https://cryptography.io/en/latest/changelog/#v51-0-0) · [Linux Python options](https://docs.aws.amazon.com/linux/al2023/ug/python.html)

## Proposed Git operations after engineering approval

Start at the repository root, on the verified baseline with an empty index. The allowlist feeds staging exclusively. Review the staged result before committing. Use the approved remote and branch and publish branch and annotated tag atomically. These commands are a proposal.

```sh
set -eu
baseline=04ad38792cda3f42e3a81106bd3a001a0844068c
inventory=docs/M26_S7_1A_SOURCE_INVENTORY.sha256
digest=docs/M26_S7_1A_SOURCE_INVENTORY_DIGEST.sha256
tag=m26.s7.1-protocol-v3-candidate
test "$(git branch --show-current)" = main
test "$(git rev-parse HEAD)" = "$baseline"
git diff --cached --quiet
shasum -a 256 -c "$digest"
shasum -a 256 -c "$inventory"
while IFS= read -r line; do
  git add -- "${line#*  }"
done < "$inventory"
expected=$(mktemp)
actual=$(mktemp)
cut -c 67- "$inventory" | LC_ALL=C sort > "$expected"
git diff --cached --name-only | LC_ALL=C sort > "$actual"
diff -u "$expected" "$actual"
rm -f "$expected" "$actual"
git diff --cached --check
while IFS= read -r line; do
  file=${line#*  }
  verified=$(git show ":$file" | shasum -a 256)
  test "${verified%% *}" = "${line%% *}"
done < "$inventory"
git diff --cached --stat
```

After reviewing the staged state and obtaining explicit Git approval:

```sh
git commit -m 'M26.S7.1A: Establish protocol v3 gameplay authority and local security acceptance'
git tag -a m26.s7.1-protocol-v3-candidate -m 'Protocol v3 development source candidate. Production qualification remains open.'
git push --atomic origin HEAD:refs/heads/main refs/tags/m26.s7.1-protocol-v3-candidate
```

## Private qualification handoff

A disposable Linux runtime can qualify package locks, both OpenSSL builds, headless startup and local defensive fixtures before the existing EC2 instance is considered. Minimum owner-approved read-only discovery includes workload and owner inventory, OS and runtime versions, instance credit mode and baseline utilization, network and management reachability, security-group dependencies, trust material and CRL custody, storage and backups, log collection and rollback ownership. A separate change approval must cover any later interface, firewall, instance profile, service, storage or monitoring modifications. Stage isolated 1-, 2-, 7- and 16-session ordinary capacity, then separately reviewed private target qualification. Set failure thresholds before tests, preserve colocated services, and prove recovery with reviewed backups and CRL high-water marks. [Existing private EC2 plan](PTC_PRIVATE_EC2_QUALIFICATION_PLAN.md)
