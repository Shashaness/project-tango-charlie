# PTC certificate profiles

PTC issues X.509 v3 certificates with independent ECDSA P-256 keys and SHA-256 signatures. The authority reserves a cryptographically random serial against the issuer certificate fingerprint in its SQLite inventory before signing. It also rejects reuse of a public key in the same store. Reserve and issue through one authoritative inventory per trust environment. Development and production use independent trust anchors.

| Profile | Basic Constraints | Key Usage | Extended Key Usage | Subject Alternative Name | Default maximum |
|---|---|---|---|---|---|
| Root | CA, path length 1 | Certificate signing, CRL signing | Absent | Absent | 7,300 days (20 × 365) |
| Server issuing CA | CA, path length 0 | Certificate signing, CRL signing | TLS server authentication only | Absent | 1,825 days (5 × 365) |
| Client issuing CA | CA, path length 0 | Certificate signing, CRL signing | TLS client authentication only | Absent | 1,825 days (5 × 365) |
| TLS server | End entity | Digital signature | TLS server authentication only | One or more canonical ASCII DNS names or IPv4/IPv6 addresses | 90 days |
| TLS client | End entity | Digital signature | TLS client authentication only | Exactly one `urn:ptc:principal:<canonical-uuid-v4>` URI | 365 days |

Basic Constraints and Key Usage are critical. Subject Key Identifier and Authority Key Identifier are present and checked on every certificate. The self-signed root's authority identifier refers to its own key. EKU and SAN are noncritical. Issued certificate validity is bounded by the issuer's expiration. `--days` can shorten the default validity. Durations are fixed elapsed UTC days.

The CA sets the subject Common Name to `PTC <environment> <role>` for profile identification. A client principal comes from the CA-controlled URI SAN. A server endpoint comes from SAN DNS or IP entries. DNS names are normalized to lowercase and wildcards and scoped IPv6 addresses are rejected. The verifier enforces exact extension sets and checks parent signatures and profile constraints for the fixed-length chain.

A PTC enrollment CSR uses P-256 and an ECDSA SHA-256 signature and requests zero extensions. The utility validates proof of possession and binds CLI approval to the inspected DER CSR SHA-256 fingerprint. It constructs the subject and SAN from authorized issuance inputs without copying requested fields. Client identity class is retained separately in the administration inventory. A connection profile is provisioning metadata and conveys no runtime authorization.

## Runtime handoff for M26.S2

- Give the client the verified environment trust material needed for server authentication and give the server the verified material needed for client authentication. Configure the root or selected issuer anchor through a separately authenticated distribution channel.
- Use standard Python SSL facilities, require TLS 1.3 and peer certificates, and enable server hostname or IP SAN verification with Common Name fallback disabled. Configure issuer-purpose checks explicitly. Review issuer anchoring or verified chain restrictions against the selected Python/OpenSSL versions because normal trust under the same root can include both issuing branches.
- Verify that the peer chains to the exact intended issuing authority, has the intended EKU, and belongs to the selected environment before processing PTC frames. Require a conforming principal URI from clients, and pass only the verified credential identity to the M26.S3 boundary.
- Exercise missing, untrusted, wrong-purpose, wrong-environment and endpoint-mismatched certificates on the actual M26.S2 runtime. Keep game servers free of CA signing keys.
