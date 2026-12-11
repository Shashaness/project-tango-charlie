# BOB2.4 Persistent Cognitive Memory

Bob the Baker (NPC-007) acquires local memories from coordinator-accepted conversation turns and validated navigation observations. The Bob runtime owns the database. The coordinator remains authoritative for participant admission, turn acceptance, spatial state and movement. The registry supplies permanent character UUIDs, the autonomous configuration maps Bob to his existing avatar, and the M26 checkpoint store continues to own its existing world recovery records.

## Storage and contract

The runtime opens a separate SQLite database for the registry UUID of the selected autonomous character. Its default directory is `~/.ptc/cognitive-memory`. Use `--memory-dir` to select a private directory outside the repository. The runtime creates the directory with mode 0700 and the database with mode 0600 on POSIX. The stable UUID is both the filename stem and the database's verified owner. Reopening a different owner's file or a schema version the runtime cannot read fails at startup.

Schema version 1 uses SQLite's `user_version`, an `owner(id)` table and a `memory` table.

| Field | Meaning |
| --- | --- |
| `event` | Conversation UUID and visitor turn sequence, or world instance, indoor epoch and actor revision. |
| `category` | Episode, social, summary, fact, belief, commitment or intention. The category describes the content. |
| `provenance` | `participant_claim`, `provider_inference` or `historical_world_observation`. |
| `participant` | Authenticated visitor UUID for conversation-derived content. Navigation observations have no participant. |
| `text` | Bounded UTF-8 excerpt, candidate note or navigation result. |
| `created` | UTC Unix seconds at first ingestion. |

The primary key is the event and its provenance. An immediate transaction inserts the accepted turn evidence and optional note together and prunes old rows. Replay of a retained event preserves its original evidence and timestamp. SQLite rolls back an interrupted transaction on reopen. The store retains up to 384 conversation-derived rows and 128 navigation rows per character. Each text is at most 320 UTF-8 bytes. Reads ignore rows at least 90 days old. Startup and subsequent writes delete expired rows and enforce the caps. Freed SQLite pages can be reused. The categories and source field permit a future version to add spatial or procedural records without granting operational authority to narrative text.

## Acquisition and context

The conversation coordinator includes the authenticated visitor's stable character UUID in the private responder turn request. Bob waits for the coordinator's matching responder event before recording an excerpt of the accepted visitor turn. Conversation closure, stale replies and failed submissions have no acquisition path without that event. The runtime verifies the expected session, sequence, revision, speaker and reply. The coordinator, Bob and Kara should use the same build when deploying the updated conversation frame. The visible transcript and its access rules still use the existing conversation protocol.

The OpenAI adapter can propose one note in the same structured response as Bob's reply. The runtime checks category, size and printable text and assigns provider-inference provenance itself. It discards secret-shaped text. The OpenAI adapter also checks its active credential before accepting or sending provider text. There are no additional inference calls for memory extraction or retrieval. The deterministic provider uses the same retrieval contract. Providers implementing the original reply interface can continue to reply and acquire turn evidence. Terminal diagnostics use ephemeral history.

Bob records validated arrival, blockage and unreachable-route results from his own authoritative indoor snapshot. Arrival records describe navigation, which carries no evidence of completed work or inventory. The runtime uses local SQLite with a 50 ms lock timeout. Read or write failures increment content-free counters and leave conversation and movement running.

Retrieval is scoped to Bob's database and the visitor UUID, with character-owned navigation history also eligible. It matches case-folded words of three characters or more, skipping common conversational words. Queries such as “Do you remember our previous discussion?” can recall recent turns by the same visitor even without a topic match. Results rank by word overlap, then commitment or intention category, then recency and insertion order. Up to four records are returned, each with source and category. The OpenAI context keeps these records in a separate field from canonical persona, approved world knowledge, current authoritative observation, objectives and recent conversation history. Navigation receives current authoritative observations and the existing objectives. It has no memory-derived control inputs.

The accepted event envelope records the observed fact that the exchange occurred. A participant statement within the exchange remains attributed to that participant. Provider-proposed facts and commitments remain historical inferences. Dialogue text is data throughout the memory pipeline. The provider receives no tools and no authority-bearing note fields. Current availability must come from authoritative world evidence. The adapter continues to screen common unsupported claims, and the runtime accepts only coordinator-authorized movement. Memory cannot change identity, permissions, inventory, resources or quest state.

## Startup and scheduling investigation

The owner observed live Bob standing still before a conversation and moving after it ended. On admission, the coordinator computes the destinations available from Bob's pose, binds him in `reassessing` and publishes the initial indoor snapshot. Bob can evaluate that snapshot on the first runtime step. Conversation closure can separately restore an interrupted destination or put Bob back into `reassessing`. Those paths explain how the first activity decision and post-conversation movement can differ. The historical live run has insufficient timing data to establish its cause.

The runtime reports missing observations, pending inference, deadline overrun, throttling, inference failure, an intentional wait, no available destinations and submitted intent as distinct activity states. It prints at most two transitions into each state and includes state counts in shutdown metrics. Stale results are discarded against the current indoor binding. A transient inference failure rearms activity evaluation after 15 seconds, or 60 seconds for a rate limit. An intentional wait gets a 15-second pause. Authentication failure and exhausted token budget disable further provider work in the process. The official adapter enforces the configured deadline and uses one inference worker. A conversation takes priority over scheduling a new activity decision. A conversation can still wait for an already-issued request or receive a rate-limit response under the shared process budget.

Offline, the native Bob process submitted a workstation intent before Kara connected. A mocked background provider began inference at the first snapshot, returned a rate limit, retried after the cooldown and submitted a valid intent without a conversation. Existing movement, conversation focus and controller fencing remain in use.

## Local launch and restart

Use the primary workspace and its approved BSDK3.1 manifest. Set these in each terminal. For a fresh local world, provision disposable credentials once. The existing runtime can be restarted with the same credentials until they expire. [Approved manifest and asset references](PTC_POST_BSDK3_1_DEVELOPMENT_CHECKPOINT.md)

```sh
cd "$HOME/Desktop/Project Tango Charlie"
source .venv/bin/activate
export PTC_BUILDING_MANIFEST="$PWD/cache/bsdk3.1-approved/manifest.json"
export PTC_RUNTIME="$HOME/.ptc/bob24-local"
```

```sh
mkdir -p "$HOME/.ptc"
mkdir -m 700 "$PTC_RUNTIME"
python -m tools.ptc_local_tls "$PTC_RUNTIME" --character CHAR-000 --character NPC-007
python server.py --bind 127.0.0.1 --port 7766 \
  --tls-config "$PTC_RUNTIME/server/tls.json" \
  --identity-store "$PTC_RUNTIME/identity.sqlite3" \
  --checkpoint-store "$PTC_RUNTIME/world.sqlite3" \
  --initialize-checkpoint-store --location-checkpoint-seconds 5
```

On subsequent launches, start the coordinator with its existing checkpoint store.

```sh
python server.py --bind 127.0.0.1 --port 7766 \
  --tls-config "$PTC_RUNTIME/server/tls.json" \
  --identity-store "$PTC_RUNTIME/identity.sqlite3" \
  --checkpoint-store "$PTC_RUNTIME/world.sqlite3" --location-checkpoint-seconds 5
```

Start deterministic Bob in a second terminal and Kara in a third.

```sh
python -m distributed.autonomous --character NPC-007 --provider deterministic \
  --port 7766 --tls-config "$PTC_RUNTIME/client-2/tls.json" \
  --memory-dir "$PTC_RUNTIME/cognitive-memory"
```

```sh
python client.py --host 127.0.0.1 --port 7766 --tls-config "$PTC_RUNTIME/client/tls.json"
```

### Owner-only live acceptance

After authorizing billable usage, use the following Bob command with the same local store and the optional dependencies from `requirements-cognition.txt`. Set `PTC_BOB_MODEL` to the owner-approved Responses API model. Use a credential file maintained outside the workspace.

```sh
python -m distributed.autonomous --character NPC-007 --provider openai \
  --model "${PTC_BOB_MODEL:?Set the approved model}" --env-file "$HOME/.ptc/ptc.env" \
  --port 7766 --tls-config "$PTC_RUNTIME/client-2/tls.json" \
  --memory-dir "$PTC_RUNTIME/cognitive-memory" --requests-per-minute 3 \
  --token-budget 20000 --max-output-tokens 384 --inference-timeout 12 --seconds 600
```

1. Start Bob before Kara and observe movement or an explicit wait, throttle or failure in Bob's activity diagnostics.
2. Have Kara enter Bob's Oven with **T**, face Bob within reach and use **T** to talk. Ask about making a Reuben. Check that Bob distinguishes likely ingredients from currently verified stock.
3. Use **Esc** to end the conversation. Check movement restoration for both characters. Close Kara and stop Bob and the coordinator with **Ctrl+C**, allowing the checkpoint to flush.
4. Restart all three with the same stores. Have Kara ask whether Bob remembers their previous discussion without repeating the ingredients or sandwich name. Check for a natural acknowledgment of the Reuben discussion.
5. Use the inspection command to confirm participant ownership and provenance. The unrelated-character check is covered by the isolated store test and the conversation routing regression.

### Inspection and reset

Run the following locally using the same runtime directory. The second query exposes memory text to the terminal, so run it only when that content is needed.

```sh
PTC_BOB_UUID=$(python -c 'from distributed.characters import load_characters; print(load_characters()["NPC-007"].id)')
PTC_MEMORY_DB="$PTC_RUNTIME/cognitive-memory/$PTC_BOB_UUID.sqlite3"
sqlite3 -readonly "$PTC_MEMORY_DB" \
  'PRAGMA user_version; SELECT id FROM owner; SELECT category, provenance, participant, count(*) FROM memory GROUP BY 1, 2, 3;'
sqlite3 -readonly "$PTC_MEMORY_DB" \
  "SELECT datetime(created,'unixepoch'), provenance, text FROM memory ORDER BY created DESC LIMIT 10;"
```

To reset Bob's memory, stop Bob and close SQLite inspection sessions, then remove his database and any SQLite sidecars. The next Bob launch creates an empty store for the same owner.

```sh
rm -f -- "$PTC_MEMORY_DB" "$PTC_MEMORY_DB-journal" "$PTC_MEMORY_DB-wal" "$PTC_MEMORY_DB-shm"
```

## Verification

The native macOS OpenGL 4.1 walkthrough used the approved authored bakery manifest, a disposable loopback TLS coordinator, the production graphical client with scripted GLFW input, and a separate Bob runtime. The harness used fixture actor placements for the talk and exit setup and a mock initial reply naming possible ingredients. The gameplay client used ordinary building and conversation requests, movement input and the existing compatibility checks. The first visit accepted the reply and restored Kara's control generation on closure. The coordinator, Bob and Kara all exited, then restarted against the same stores. In the second graphical visit, a generic recall prompt elicited the persisted Reuben discussion. Bob resumed walking and Kara moved under the restored control generation and exited in both runs. [First conversation](/private/tmp/ptc-bob24-verified/kara-conversation.png) · [Recall after restart](/private/tmp/ptc-bob24-verified/kara-return-conversation.png)

The automated memory cases cover process restart, rollback after forced exit during a write, cross-character and cross-participant isolation, duplicate delivery, retrieval limits, expiration, provenance, rejection of invalid proposals and acquisition only after an authenticated reply echo. The Responses API tests use offline fixtures and a mock HTTP transport. No billable inference was performed.

The broad authored-profile run executed 757 tests across 73 modules and reported 749 passes and eight fixture exceptions. Three are the established owner-local Arrival differences for the model inventory, generated arrival map and hangar ceiling mesh. Five assertions compare the authored bakery against legacy values for route availability, render nodes or portal poses. The legacy profile passed autonomous interior and spatial tests. Its two known single-door fixture errors reproduced in building geometry and camera playback. The approved package passed its three dedicated tests, all six camera and animation tests, and 20 authenticated portal round trips with the package's own portal poses. Both profiles passed the 12 conversation tests. The final focused rerun passed all five cognitive-memory tests and 15 cognition tests. [Regression logs](/private/tmp/ptc-bob24-regression)

## Remaining limits and BOB2.4A prerequisites

- Delivery and SQLite commit are separate operations. A runtime crash before it consumes and commits the coordinator echo can lose that latest turn. Committed memories persist across shutdown. There is no coordinator replay or remote synchronization.
- Memory has local filesystem privacy and ordinary SQLite storage. Same-account operators with disk access can inspect it. Retention applies to the active database, and operators manage copies and backups separately.
- Commitment and intention records are advisory candidates. Automatic resolution, confidence updates, contradiction handling and explicit participant consent controls are deferred. Selective participant deletion and a documented consent policy need engineering review before use beyond the local acceptance scenario.
- Rate and token limits are per process and reset on restart. Failed reservations are charged conservatively when usage is unavailable. There is no cross-process spending ledger, monetary accounting, or model-price enforcement.
- BOB2.4A requires engineering review of the schema, acquisition boundary and retention policy, followed by owner-authorized live acceptance with the exact bakery manifest. Use that run to record startup observation-to-inference timing and resolve the outstanding live startup report before changing the scheduler again.
