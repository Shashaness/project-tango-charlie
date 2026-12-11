# SPA2.1A — Conversation control restoration

## Reproduction and root cause

The client could stay in gameplay input quarantine after the coordinator had closed the conversation and released both reservations. The former [Input.poll](../engine/input.py) implementation waited for a render poll with **every** GLFW key released. A non-gameplay key remaining down, or overlapping a held key's release with a fresh movement press, prevented that neutral poll. The function returned before sampling any gameplay axes. Bob could resume while Kara produced no new intent.

The old gate produced zero W/S, Q/E and A/D values with a simulated Caps Lock key still down after Escape was released. The same input sequence now delivers each fresh axis while quarantining the keys carried over from the conversation. A separate native baseline trial reinstated only the old all-keys gate in the harness. Kara received two delayed deterministic replies, closed with Escape, and pressed a fresh W while simulated Caps Lock remained down. Bob resumed moving and Kara's pose passed the room clearance check. The coordinator reported hold released in generation 4 and applied step 0, and Kara's sampled forward axis stayed zero. This confirms the client input mechanism without establishing which physical key state occurred in the owner's session.

The screenshot text `Interaction blocked` is an admission clearance reason stored in the graphical status message. The title can continue displaying earlier status while a later session is active. The screenshot timing is unknown and provides no evidence of a retained reservation or collision obstruction after close.

## Control lifecycle

1. The composer receives Escape or the End click and sends an authenticated close request. An outstanding delayed reply can finish, but its closed session is no longer eligible to submit a turn. [Conversation panel](../engine/conversation_panel.py) · [Autonomous runtime](../distributed/autonomous.py)
2. The coordinator closes the session, drops both reservations, rotates control generations, clears queued input steps and resets applied-step acknowledgments. It publishes the closure and fresh room pose. Bob replans the interrupted task or reassesses it. These rules also apply to timeout and participant disconnect. [Conversation coordinator](../distributed/conversation.py) · [Indoor control](../distributed/interior.py)
3. Once the graphical panel observes closure, it releases composer focus. Prediction consumes the authoritative generation and restores canonical state, dropping incompatible replay history. A stale generation can never authorize movement. The next fresh input is predicted, transmitted and acknowledged under the current binding. [Prediction](../distributed/reconciliation.py)
4. Quarantine is now per key. A conversation key still down stays suppressed until that key's own release. An unrelated new key works immediately. GLFW key events allow a release and fresh press between polls to count correctly. Escape held over from the composer cannot quit the game. Camera hotkeys use the same key filter, and composer focus clears stored mouse-drag and scroll state. Other future input holds can reuse the same suppression and release mechanism. This milestone adds no new interaction modes. [Game input](../engine/input.py) · [Camera input](../engine/camera_input.py) · [Gameplay mode dispatch](../game/gameplay_modes.py)

The bounded client transition trace records composer state, input suspension, count of quarantined keys, client and coordinator generations, reservation state, applied step and outstanding prediction count. It records restoration as the focus and hold release are observed. The indoor coordinator keeps a bounded ring for reserved-input or stale-generation rejection. These traces contain no text, credentials or grants.

## Verification scope

Focused cases cover the exact quarantine regression, every movement axis, Escape and the End hit target, late reply invalidation, stale-generation rejection, input acknowledgment after closure, timeout, Bob disconnect, and ordinary exit. Native loopback tests use a deterministic provider with a simulated delayed response. Between trials a disposable scenario places the participants in a clear test approach near the table. All per-trial movement after close uses ordinary graphical input, room prediction, TLS framing and server acknowledgment.

The corrected native macOS run passed 20 of 20 cycles in a single client session. Ten closures used Escape and ten used the End-button hit target. Five closed while a delayed reply was pending, and five completed two replies before closing. Fresh W/S, Q/E and A/D all produced acknowledged translation or yaw. Bob resumed in all 20 cycles. A carried key was held while unrelated movement started, and a release/repress was also exercised without an all-keys-up poll. The client exited through the building doorway and exterior traversal remained suspended indoors. The baseline and corrected captures and trial summaries are in `/tmp/ptc-spa21a/baseline` and `/tmp/ptc-spa21a/native-final`.

All 40 focused tests passed. The complete applicable offline suite ran 749 tests across 71 modules and passed 746. The three existing owner-local fixture exceptions remain the undeclared AGU-243 export, the generated Arrival map and the hangar ceiling mesh assertion. The assets and expected fixtures were preserved. All 112 protected fingerprints matched, including the production asset tree, LFS configuration, terrain and campaign saves. Work remained unstaged on `local-work/building-arch-original`. No credential file was accessed and no billable inference ran.

## Owner acceptance

Use the primary workspace and the existing private loopback runtime. Provision a fresh runtime or first checkpoint only if needed, using the [BOB2.3 launch guide](BOB2_3_IN_GAME_CONVERSATION.md#exact-owner-launch-commands). In each terminal run:

```sh
cd "$HOME/Desktop/Project Tango Charlie"
source .venv/bin/activate
unset OPENAI_API_KEY
export PTC_RUNTIME="$HOME/.ptc/bob-development"
```

Run the coordinator, deterministic Bob and Kara in separate terminals:

```sh
python server.py --bind 127.0.0.1 --port 7766 --tls-config "$PTC_RUNTIME/server/tls.json" --identity-store "$PTC_RUNTIME/identity.sqlite3" --checkpoint-store "$PTC_RUNTIME/world.sqlite3" --location-checkpoint-seconds 5
python -m distributed.autonomous --character NPC-007 --provider deterministic --port 7766 --tls-config "$PTC_RUNTIME/client-2/tls.json"
python client.py --host 127.0.0.1 --port 7766 --tls-config "$PTC_RUNTIME/client/tls.json"
```

1. Enter Bob's Oven, approach Bob near the table, press T and exchange two turns.
2. Hold W and press Escape. Keep W held and try a fresh Q or D. The carried W should stay suppressed while the fresh key works. Release W and press it again to verify it resumes. Confirm the held Escape does not quit the client.
3. Repeat with the End button and verify fresh S, E and A. Confirm Kara can walk and turn after each closure, Bob resumes work, and the doorway allows a normal exit.
4. For owner-operated OpenAI follow-up, stop deterministic Bob and use the existing bounded owner launch command in the BOB2.3 guide. This verification used no real provider or credentials. If the symptom recurs, note whether the panel closed and which keys remained down.
