# PTC character registry

The [version 1 registry](../assets/worlds/arrival/characters.json) contains seven authored definitions. Each definition has a permanent character UUID, canonical code, display name, controller type, role, responsibilities, and primary objective. Kara's authored aircraft assignment is TC167. The registry is independent of security credentials and runtime world state.

| Canonical code | Character | Initial development controller | Role and objective |
|---|---|---|---|
| CHAR-000 | Commander Kara Voss | `shawn` | Fighter pilot and expedition commander assigned TC167. Establish a foothold on Earth and determine whether humanity can return. |
| NPC-001 | Elias Mercer | `ai.elias` | Architect and civil engineer. Establish a permanent human settlement. |
| NPC-002 | Lena Sato | `ai.lena` | Mechanical and electrical engineer. Establish reliable energy and manufacturing capabilities. |
| NPC-003 | Marcus Hale | `ai.marcus` | Explorer and cartographer. Develop a reliable understanding of the surrounding world. |
| NPC-004 | Amara Chen | `ai.amara` | Environmental scientist. Determine whether Earth can sustain human civilization. |
| NPC-005 | Tomas Reyes | `ai.tomas` | Logistics and transportation specialist. Establish a sustainable supply chain. |
| NPC-006 | Nora Bennett | `ai.nora` | Agricultural and biological specialist. Grow the first sustainable human garden on Earth. |

Store changes for each environment outside the checkout in an owner-only directory. The dedicated server requires `--identity-store PATH`. The identity store environment must match its TLS configuration. Initialize and explicitly bootstrap a disposable development store:

```sh
PTC_DEV_ID="$(mktemp -d)"
.venv/bin/python -m tools.ptc_identity "$PTC_DEV_ID/identity.sqlite3" development init
.venv/bin/python -m tools.ptc_identity "$PTC_DEV_ID/identity.sqlite3" development bootstrap
```

Bootstrap returns the seven principal UUIDs. It explicitly applies the canonical mappings and grants access to `tango_charlie` by default. Repeating it on the same store reuses UUIDs, leaves principal suspension and explicit world or character withdrawals intact. It refuses a conflicting assignment. Bootstrap neither generates certificates nor binds them. Use the M26.S1 issuance utility with the returned principal UUID and the matching development trust. Then bind the resulting leaf:

```sh
.venv/bin/python -m tools.ptc_identity "$PTC_DEV_ID/identity.sqlite3" development bind \
  /private/ptc/development-trust /private/ptc/client/certificate.pem
.venv/bin/python server.py --bind 127.0.0.1 --port 7766 \
  --tls-config /private/ptc/server/tls.json --identity-store "$PTC_DEV_ID/identity.sqlite3"
```

`bind` verifies the certificate and its client branch against the selected PTC trust store. Administrative commands also include `provision ALIAS CLASS ROLE [--world WORLD]`, `assign PRINCIPAL_UUID CHARACTER_CODE`, `remove PRINCIPAL_UUID`, `suspend PRINCIPAL_UUID`, `enable PRINCIPAL_UUID`, and `events`. Removing access or replacing a controller leaves the authored character UUID and definition intact. Credential renewal uses the same principal UUID, then an explicit binding for the new certificate. Retire the prior binding after cutover and publish any permanent issuer revocation. Development bootstrap is disabled for production, and production initialization and every mutation require explicit production approval. This milestone used no production credentials.

## Runtime boundary

The protocol v2 `register` message has no character field. The server resolves the one character assigned to the authenticated principal and authorizes a generic transient demo avatar. The avatar has a separate object ID and a session-scoped authority grant. Knowing a character code, UUID or object identifier grants no control. Real character state, spawn and equipment decisions, NPC rendering, autonomous execution and distributed authority coordination remain outside this milestone.

Future persistent simulation should accept the resolved character UUID only after the controller policy check and establish authority through a separately scoped grant. Character persistence, controller handoff, and world reattachment must preserve the character UUID. See [AAA responsibilities and accounting](PTC_AAA_ARCHITECTURE.md).
