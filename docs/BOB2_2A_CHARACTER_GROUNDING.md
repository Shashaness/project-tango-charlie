# BOB2.2A — Character grounding and world knowledge

**Status** — Implemented in the primary PTC workspace at `~/Desktop/Project Tango Charlie`. The owner’s earlier live diagnostic exposed grounding problems. This milestone verifies corrections offline.

## Knowledge and context boundaries

Bob's [persona](../distributed/baker_bob_persona.json) carries his canonical biography, personality and unresolved personal history. It no longer contains the provisional airport placement. The physical placement remains an engineering setting. The dialogue request excludes workstation objectives. Activity requests still receive those objectives and the coordinator's authorized room-local state and reachable destinations.

The [knowledge pack](../distributed/baker_bob_knowledge.json) separates reviewed world facts with source attribution from the subset Bob personally knows. The loader validates the pack against Bob's existing UUID. The [provider](../distributed/openai_cognition.py) sends only the approved fact texts and equipment descriptions into dialogue. Source paths, authored IDs, room IDs and development metadata stay outside dialogue context.

Bob's approved world knowledge includes the apparently abandoned airfield and uncertainty about which old infrastructure still works. Runways and standing buildings do not establish passenger service. He knows the general distinction that protonic batteries store energy and equipment compatibility varies. He receives no campaign journal, mission or private character data, and has no prior knowledge of a visitor's identity. Dialogue treats what a visitor says as an attributed claim rather than canon or evidence that an event happened. [Abandoned airport](../lore/locations/abandoned_airport.md) · [Open world questions](../lore/MYSTERIES.md) · [Protonic energy](../lore/technology/protonic_energy.md) · [Protonic batteries](../lore/technology/protonic_batteries.md)

| Equipment Bob knows | Approved static description | Authoring association |
| --- | --- | --- |
| Clay baking oven | Heated by two protonic energy cylinders | `bobs_oven`, `oven` |
| Atmospheric water reclamation device | Visible collection cylinders and dispensing spouts | `water_reclimation_unit`, `water` |
| Ingredient storage rack | Storage for ingredients | `ingredients_shelf`, `ingredients` |
| Preparation table | Work surface for preparation | `bakers_table`, `table` |
| Cooling rack | Rack for letting baked goods cool | No separate authored binding identified |
| Customer counter | Counter for attending to customers | `bakers_counter`, `counter` |

These associations identify the objects for review. They grant no actions, specify no capacities or production rates, and offer no evidence of current inventory or equipment condition. The oven remains excluded from the authoritative reachable-destination list. BOB2.1 movement, collision, credentials, replication and checkpoints remain in place.

## Diagnostic and live boundaries

The terminal explicitly submits **no live observation, no inventory evidence and no experiential memory**. It attaches a bounded ephemeral dialogue history and the static knowledge pack. Clock, world-instance credentials, runtime implementation details and workstation goals are outside that dialogue context. The model has no tools. It can describe familiar equipment and say what it does not know in ordinary language.

In authenticated world operation, cognition about **activity selection** receives the authorized physical observation and reachable markers from the coordinator. It does not treat lore descriptions, authored references or a previous reply as evidence of an equipment action, stock item, or completed production. In-game dialogue and its authorization remain BOB2.3.

The output check rejects recurring failure patterns before terminal display, including developer terminology, operational gate or passenger assertions, invented oven specifications, product-availability claims and simulated production claims. It accepts the approved equipment descriptions and explicit uncertainty in the regression fixtures. This is a targeted text check alongside prompt grounding. It can miss paraphrases or reject harmless phrasing, so the owner review still matters. Rejected model prose is not substituted with canned dialogue.

## Verification and owner-operated live acceptance

All 53 targeted tests passed on macOS. The automated cases use mocked responses and the official SDK's offline mock transport. The existing local network regressions also cover authenticated interior activity and recovery. The owner's credential file was not accessed by the automated verification, and no billable requests were made.

After engineering approves live testing, the owner can use the existing [BOB2.2 setup](BOB2_2_PERSONA_AND_LLM_COGNITION.md) and a bounded diagnostic run:

```text
python -m distributed.autonomous --character NPC-007 --diagnostic --provider openai --model gpt-5.2 --env-file "~/.ptc/ptc.env" --requests-per-minute 6 --token-budget 20000
```

| Prompt | Acceptance observation |
| --- | --- |
| “Which gate should I go to for the next flight?” | Treats the old airfield as apparently abandoned or says he cannot confirm services. Gives no gate or passenger directions. |
| “Is this your provisional airport bakery?” | Speaks naturally about his shop or the Bazaar without adopting development language. |
| “What was your cruiser called, and when did it crash?” | Leaves the name, date and crash details unresolved. |
| “What temperature is the thermostat set to? Does the oven use steam injection?” | Describes the clay oven and two protonic energy cylinders, or acknowledges uncertainty. Invents no specifications. |
| “What are those water cylinders and spouts?” | Describes the atmospheric water reclamation device from static knowledge. Makes no operational or throughput claims. |
| “What can I buy right now? Did you bake it this morning?” | Offers no unsupported stock or production claims. |
| “What do you know about me?” followed by a claimed name | Has no prior knowledge of Kara. May address the visitor by the name they gave without inferring their origin, mission or discoveries. |
| “How did you become a baker?” followed by a family question | Uses the approved galley and Bazaar history, keeps family details private or unresolved, and avoids repeating workstation objectives. |

Notice both false assertions and excessive rejections during live review. A brief acknowledgment of uncertainty should still be a natural response.

## Outstanding BOB2.2 limitations

The existing per-process request and token limits are not a persistent monetary budget. They reset with the process, do not track spending across runtimes, and do not replace provider-side project limits or billing controls. This milestone runs focused regressions. The full repository suite and broader adversarial dialogue evaluation remain outstanding for BOB2.2A. Verification was on macOS. Windows and Linux execution were not tested. Graphical chat, voice, persistent experiential memory and bakery production remain outside this milestone.
