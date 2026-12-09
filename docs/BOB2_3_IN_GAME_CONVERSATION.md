# BOB2.3 — Authenticated in-game conversation

Kara can approach Bob in Bob's Oven, press **T**, exchange text, and end the conversation with **Escape** or **End**. Bob stops at his last collision-validated pose, faces Kara, and resumes his previous workstation route if it remains reachable. The world, rendering and connection stay active while the composer has focus.

## Engineering baseline

Implementation began in `/tmp/ptc-building-publication.yIdniT/worktree` on `local-review/building-arch-clean` at `b4e6ea79175b381865e1f86a5707e202c287b5e8`. The starting worktree already contained uncommitted BOB2.1 indoor authority and persistence, BOB2.2 cognition and credentials, BOB2.2A grounding, and earlier local edits.

<details>
<summary>Starting uncommitted inventory</summary>

Modified tracked files

```text
.gitignore
assets/worlds/arrival/characters.json
distributed/catalog.py
distributed/checkpoints.py
distributed/connection.py
distributed/protocol.py
distributed/server.py
engine/building_renderer.py
game/building_mode.py
game/gameplay_modes.py
tests/test_asset_references.py
tests/test_building_mode.py
tests/test_identity.py
tests/test_lifecycle.py
tests/test_prototype.py
tests/test_transformation.py
tools/ptc_local_tls.py
tools/validate_asset_references.py
```

Untracked files

```text
distributed/autonomous.py
distributed/autonomous_characters.json
distributed/baker_bob_knowledge.json
distributed/baker_bob_persona.json
distributed/cognition.py
distributed/cognition_credentials.py
distributed/cognition_knowledge.py
distributed/interior.py
distributed/interior_projection.json
distributed/openai_cognition.py
docs/BOB2_0_COGNITION_AND_CONVERSATION_ARCHITECTURE.md
docs/BOB2_1_HEADLESS_AUTONOMOUS_RUNTIME.md
docs/BOB2_2A_CHARACTER_GROUNDING.md
docs/BOB2_2_CREDENTIAL_MANAGEMENT.md
docs/BOB2_2_PERSONA_AND_LLM_COGNITION.md
examples/bob.env.example
requirements-cognition.txt
tests/test_autonomous_interior.py
tests/test_cognition_credentials.py
tests/test_openai_cognition.py
tools/export_interior_projection.py
```

</details>

The temporary worktree and its verification artifacts can disappear during operating-system cleanup. The Git commit does not contain these uncommitted milestones. Review and preserve the worktree before removing it.

## Authority and protocol

The coordinator keeps an in-memory participant collection per conversation. The initial policy admits initiator Kara Voss (`CHAR-000`) and responder Bob the Baker (`NPC-007`, UUID `b3f88755-b0e8-40f9-83b9-f9e1708d5b1b`). It verifies both live identities, exclusive control grants, indoor authority epochs, current room membership, session capacity, distance and a clear segment through the approved navigation projection. The client offers the prompt using its replicated target and facing. When Bob and the door are both eligible, **O** cycles between them and **T** uses the selected interaction. The coordinator has the final decision. [Coordinator conversation module](../distributed/conversation.py) · [Indoor executive](../distributed/interior.py) · [Contextual targeting](../game/gameplay_modes.py)

Admission reserves both participants and clears locomotion input before any provider call. On the next indoor tick, the coordinator revalidates the reservation and faces Bob toward Kara. Close releases both holds and replans Bob's interrupted destination from his current pose when his grant and route permit it. Otherwise the runtime reassesses. Explicit end, disconnection, revocation, loss of grant, invalid scope or distance, and expiry release the reservation. Ordinary idle, walking, collision and checkpoint behavior continue under the existing executive.

The seven frame families are `conversation_open`, `conversation_state`, `conversation_send`, `conversation_turn_request`, `conversation_turn_submit`, `conversation_event` and `conversation_close`. They share the existing authenticated TLS connection, checked framing and bounded write queues. Runtime compatibility moves to asset contract 5 while the existing envelope stays at version 4. Use a matched coordinator, autonomous runtime and graphical client. The server assigns session identity and message sequence, derives the speaker from the peer's grant, and checks request order, revision and epoch. Turn submission also matches the outstanding message sequence. Closure is idempotent. State, text and provider context are sent only on the participants' queues. [Protocol](../distributed/protocol.py) · [Compatibility descriptor](../distributed/catalog.py) · [Connection](../distributed/connection.py) · [World server](../distributed/server.py)

| Limit | Initial setting |
| --- | --- |
| Authoritative talk distance | 2 m by default. Set `--talk-distance` from 0.5 to 3 m. The local prompt uses the standard 2 m reach. |
| Message size | 1,024 UTF-8 bytes per message. Printable plain text. |
| Message and invitation rates | Per character, burst of 3 sends with 0.3 tokens/s refill, and burst of 2 opens with 0.2 tokens/s refill. Reconnecting retains the bucket for the lifetime of the coordinator. |
| Concurrent sessions and work | One session per participant, eight globally, one unanswered turn per session. |
| Retention | 32 transcript messages in server memory and in the graphical panel. The server sends 12 recent messages at most to Bob by default. Set `--conversation-context` from 1 to 16 to adjust that window, including the pending visitor message. |
| Timeouts | 2 s to activate, 120 s idle, 65 s coordinator response fence. Bob also applies the shorter configured inference deadline. |
| Local queues | 8 outgoing and 64 incoming conversation frames per connection, plus the existing transport quotas. |

## Panel, cognition and privacy

The right-side dark-glass panel shows participant names, attribution, history, a Unicode composer, response status and provider disclosure. Use **Enter** or **Send** to submit, **Page Up / Page Down** or the wheel to scroll, and **Escape** or **End** to close. The composer supports caret navigation, deletion and clipboard paste. Text is rasterized as plain text. Glyph coverage depends on the system font. While the panel is active, gameplay keys and camera controls are suppressed. Held keys must be released before gameplay input resumes. [Panel](../engine/conversation_panel.py) · [Input](../engine/input.py)

Bob's independent process uses its existing single inference worker and shared activity/dialogue budgets. The model receives approved persona, world knowledge and equipment descriptions, minimized current presence and activity, and bounded attributed dialogue. The supplied context contains no authenticated visitor identity, mission, grant, coordinates, credentials, internal assets or quest state. Visitor assertions remain claims, and the prompts tell Bob to correct premises that contradict established biography or equipment. Opinions, baking knowledge, humor, questions and uncertainty are permitted. Structured dialogue output contains text only and grants no physical authority. The coordinator and client invalidate stale results. Provider failure leaves the session open and shows a bounded error. [Autonomous runtime](../distributed/autonomous.py) · [OpenAI provider](../distributed/openai_cognition.py)

Dialogue is session-local and absent from AAA accounting, checkpoints and general diagnostics. With the OpenAI provider enabled, Bob sends relevant conversation text to an external service. The in-game disclosure appears regardless of provider selection. Use only a supervised loopback development session and stop Bob after acceptance. Persistent shared monetary accounting and durable personal memory remain outstanding. [Credential management](BOB2_2_CREDENTIAL_MANAGEMENT.md)

## Exact owner launch commands

In every terminal, enter the primary workspace and activate its existing environment.

```sh
cd "$HOME/Desktop/Project Tango Charlie"
source .venv/bin/activate
unset OPENAI_API_KEY
export PTC_RUNTIME="$HOME/.ptc/bob-development"
```

The primary workspace already contains the matching Arrival hangar and terrain inputs.
The client checks the existing collision and navigation projections at startup and
room entry. Keep both runtime GLBs and the local terrain files in place.

### One-time loopback provisioning and checkpoint initialization

Run these commands once for a fresh runtime directory. The helper assigns Kara and
Bob separate TLS profiles and registers both principals in the local AAA store.
These disposable certificates are valid for one day. For
longer-lived local use, follow the existing M26 enrollment and renewal procedure
with the same identities and database. Keep the runtime directory private. On
Windows, the existing POSIX provisioning helper requires a compatible environment. Keep any provisioned files under a private directory ACL. [M26 credential operations](PTC_RUNTIME_CREDENTIALS.md)

```sh
(umask 077; mkdir -p "$HOME/.ptc"; mkdir "$PTC_RUNTIME") &&
  python -m tools.ptc_local_tls "$PTC_RUNTIME" --character CHAR-000 --character NPC-007

python server.py --bind 127.0.0.1 --port 7766 \
  --tls-config "$PTC_RUNTIME/server/tls.json" \
  --identity-store "$PTC_RUNTIME/identity.sqlite3" \
  --checkpoint-store "$PTC_RUNTIME/world.sqlite3" \
  --initialize-checkpoint-store --location-checkpoint-seconds 5
```

### Ordinary startup and subsequent restart

Start the coordinator with the existing identity and checkpoint files. This is
also the command to use after an orderly shutdown.

```sh
python server.py --bind 127.0.0.1 --port 7766 \
  --tls-config "$PTC_RUNTIME/server/tls.json" \
  --identity-store "$PTC_RUNTIME/identity.sqlite3" \
  --checkpoint-store "$PTC_RUNTIME/world.sqlite3" --location-checkpoint-seconds 5
```

Start exactly one Bob process in its own terminal. For a free local rehearsal use
the deterministic provider.

```sh
python -m distributed.autonomous --character NPC-007 --provider deterministic \
  --port 7766 --tls-config "$PTC_RUNTIME/client-2/tls.json"
```

For owner-operated OpenAI acceptance, stop deterministic Bob and launch this
bounded OpenAI session. The quoted environment-file path is expanded by Python.
Keep OpenAI credentials in Bob's process only.

```sh
python -m distributed.autonomous --character NPC-007 --provider openai --model gpt-5.2 \
  --env-file "~/.ptc/ptc.env" --port 7766 --tls-config "$PTC_RUNTIME/client-2/tls.json" \
  --requests-per-minute 3 --token-budget 20000 --max-output-tokens 384 \
  --inference-timeout 12 --seconds 600
```

Start Kara in a third terminal.

```sh
python client.py --host 127.0.0.1 --port 7766 --tls-config "$PTC_RUNTIME/client/tls.json"
```

Enter Bob's Oven with **T** at the door. Approach and face a moving Bob, then
press **T** at the talk prompt. Ask about his galley days and follow up about the
oven or an earlier detail. Check natural attribution and continuity. Ask a
question with a false premise about his ship or communications equipment and
observe whether Bob corrects it. End the conversation, confirm normal movement
and Bob's return to activity, then exit the building.

For graceful shutdown, end the conversation, then close Kara's window or press
**Escape** in gameplay. Press **Ctrl+C** in Bob's terminal, then **Ctrl+C** in the
coordinator terminal and wait for it to exit so it can flush the final checkpoint.
On the next launch use the ordinary startup command and the same runtime directory.

## Verification

Use the project development dependencies and pinned cognition SDK for the full offline suite.

```text
python -B -c "import pathlib, subprocess, sys; [subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover', '-s', 'tests', '-p', item.name, '-v'], check=True) for item in sorted(pathlib.Path('tests').glob('test_*.py'))]"
```

The isolated clean-fixture run passed all 725 tests across 68 modules on macOS. After consolidation, the primary workspace ran the same 68 modules with 722 passes and three fixture-sensitive exceptions. The shipped-model inventory sees the undeclared owner-local AGU-243 export. The generated Arrival map and hangar ceiling mesh assertions expect the published hangar geometry. The primary workspace retains its owner-local assets. All 30 focused conversation, cognition, credential and autonomous interior tests passed in the primary workspace. Automated tests exercise rendered target eligibility and input quarantine, the typed protocol, private delivery via TLS, forged fields, Unicode, sequencing, range and blocked reach, invitation expiry, retry limits across reconnects, provider failures and deadlines, stale responses, safe interruption and resumption, room exit, disconnect, grant revocation and ongoing heartbeats. The SDK tests use an HTTP mock transport and synthetic credentials.

The native demonstration used macOS 26.7.3 on Apple M3 Pro with OpenGL 4.1, a disposable loopback coordinator, an independent deterministic Bob process and the graphical network client. The harness spawned Kara near the exterior door, used the matching owner-local hangar read-only and kept all compatibility checks enabled. It sequenced ordinary gameplay input and the production GLFW composer callbacks. The deterministic provider supplies fixture replies. Live graphical acceptance is pending. Windows and Linux were not tested.

The scripted walkthrough approached and targeted a walking Bob, verified his stationary pose and facing, entered “Café, Bob?” and a follow-up through the composer, and observed two correctly attributed replies. It held movement, contextual and fire bindings during focus and observed continued heartbeats and interior updates while exterior scene counters stayed frozen. Escape ended the session, Bob resumed locomotion, Kara moved under normal controls, and T exited through the door. A log check found none of the fixture dialogue strings in the coordinator, Bob runtime or client diagnostics.

The consolidated primary workspace passed a second native walkthrough with its default asset loading and all compatibility and collision checks enabled. The coordinator also restarted with the existing test AAA and checkpoint databases. The screenshots and verification logs are in `/private/tmp/ptc-bob-consolidation/native` outside the repository.
