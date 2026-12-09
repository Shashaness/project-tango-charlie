# BOB2.2 — Persona and LLM cognition

**Status** — Implemented and verified with offline fixtures. The current owner launch procedure runs from `~/Desktop/Project Tango Charlie`. [Consolidated launch commands](BOB2_3_IN_GAME_CONVERSATION.md#exact-owner-launch-commands) The implementation originated in an isolated worktree based on published building architecture commit `b4e6ea79175b381865e1f86a5707e202c287b5e8`.

Bob retains `NPC-007` and UUID `b3f88755-b0e8-40f9-83b9-f9e1708d5b1b`. The reviewed [Bob persona](../distributed/baker_bob_persona.json) contains his galley service, salvaged equipment, Bazaar bakery, wife and young daughter, and the provisional airport bakery. It specifies the owner's initial personality and marks unresolved history and family details. An authored override supplied through `--persona` must validate against the same character registry identity.

## Runtime and provider contracts

- [Cognition contracts](../distributed/cognition.py) define the sanitized observation, structured intent and provider interface. Deterministic cognition remains the default and continues the BOB2.1 workstation rounds without the OpenAI SDK or credentials.
- [OpenAI adapter](../distributed/openai_cognition.py) calls `responses.create` via the official SDK. Activity output is a strict JSON Schema object containing exactly one destination from the current reachable enum, including `wait`. Dialogue output contains exactly one bounded `reply` string. Both are validated locally after provider return. Requests set `store=False`, register no tools, and use no provider-side conversation state. [Responses API](https://developers.openai.com/api/reference/python/resources/responses/methods/create) · [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
- [Autonomous runtime](../distributed/autonomous.py) deliberates on authenticated task, scope or relevant nearby-occupant changes, with one request in flight on a separate worker. It never calls the model for every movement snapshot. It discards results with expired deadlines or obsolete world, room, epoch or actor revisions. The connection checks that binding again under its existing lock before queuing the intention. The coordinator still owns navigation, collision checks, execution, persistence, and replication. No wire schema, checkpoint schema or authority policy changed.
- The model receives approved persona fields, objectives, its own canonical indoor observation, route availability and a bounded subset of nearby positions without participant or session identifiers. It receives no global snapshot, TLS credentials, control grant, or direct simulation access. A destination represents a request to navigate. Arrival is not simulated production. The dialogue policy rejects obvious first-person claims of completed baking, dough mixing or ingredient use. This guard does not establish the truth of arbitrary model prose.
- The terminal diagnostic runs without a PTC connection or TLS configuration. It keeps at most six recent messages in memory, three exchanges, and accepts up to 1,024 UTF-8 bytes per turn. It cannot submit activity intentions or impersonate an in-game participant. Quit with `/quit` or end of input. It does not save transcripts.

## Limits and failure behavior

Defaults are six attempts per rolling minute, a 100,000-token process budget, up to 384 output tokens and a 12-second deadline. Before making a request, reserve a conservative input allowance from the serialized request plus framing and output allowances. Settle against the provider's reported total when available. Missing usage leaves the reservation charged. These are local limits per process, with no shared accounting across restarts or provider projects.

The SDK performs zero automatic retries. A world activity may be reevaluated once after a timeout, rate limit or unavailable response if its binding and event still match. Permanent credential or budget failure disables further reasoning for that runtime. A refused, malformed or stale response queues no activity. An explicit wait schedules a 15-second pause for OpenAI reasoning. The coordinator, socket and heartbeats remain independent of provider delays.

Only the OpenAI-selected process consumes `OPENAI_API_KEY`, using a supplied `--env-file` only if the variable is absent. The SDK gets the credential explicitly and connects to the fixed OpenAI API endpoint without redirect following or environment-proxy discovery. SDK tracing is suppressed, provider errors are translated to fixed diagnostics, and known credential strings are rejected in provider inputs and terminal replies. See [credential setup and permissions](BOB2_2_CREDENTIAL_MANAGEMENT.md). `store=False` is a request-level application-state setting. Review project data controls before sending real dialogue. [OpenAI data controls](https://developers.openai.com/api/docs/guides/your-data)

## Portable operator commands

Run these from the BOB2.2 checkout with the project Python environment. Use the existing [BOB2.1 server and mTLS setup](BOB2_1_HEADLESS_AUTONOMOUS_RUNTIME.md) for authenticated world operation. Substitute the actual protected TLS config path in the world commands. Start only one authenticated controller for Bob.

Deterministic world cognition:

```text
python -m distributed.autonomous --character NPC-007 --provider deterministic --port 7766 --tls-config PATH_TO_BOB_TLS_CONFIG
```

Install the optional SDK into the cognitive runtime environment:

```text
python -m pip install -r requirements-cognition.txt
```

OpenAI world cognition using the owner-managed external file:

```text
python -m distributed.autonomous --character NPC-007 --provider openai --model gpt-5.2 --env-file "~/.ptc/ptc.env" --port 7766 --tls-config PATH_TO_BOB_TLS_CONFIG --requests-per-minute 6 --token-budget 100000 --max-output-tokens 384 --inference-timeout 12
```

Keep the path quoted. Python expands the leading tilde to the runtime account’s home directory. An inherited `OPENAI_API_KEY` takes precedence. Choose a Responses model with Structured Outputs available to the project. Supply `--persona PATH_TO_PERSONA_JSON` only when reviewing an authored profile override. The model example is shown in the pinned SDK's documentation. [OpenAI SDK 2.26.0](https://pypi.org/project/openai/2.26.0/)

Terminal conversation without connecting to the coordinator:

```text
python -m distributed.autonomous --character NPC-007 --diagnostic
python -m distributed.autonomous --character NPC-007 --diagnostic --provider openai --model gpt-5.2 --env-file "~/.ptc/ptc.env" --requests-per-minute 3 --token-budget 20000
```

Verify offline:

```text
python -m unittest discover -s tests -p test_cognition_credentials.py
python -m unittest discover -s tests -p test_openai_cognition.py
python -m unittest discover -s tests -p test_autonomous_interior.py
```

The official-SDK contract test runs through an intercepting HTTP mock transport when the optional SDK is installed. No test sends a request to OpenAI.

## Engineering verification and live acceptance

On macOS, all 50 targeted tests passed across credential loading, mocked provider behavior, autonomous runtime, building transitions, identity, world checkpoint recovery and TLS lifecycle. The SDK integration used OpenAI Python 2.26.0 through the offline mock transport. No billable API calls were made. The provider, diagnostic and credential interfaces avoid platform-specific facilities. Native Windows and Linux operation were not exercised. Authenticated world operation still depends on the existing PTC TLS and launcher platform support.

After live inference is authorized, first run the OpenAI terminal command in an isolated process with a private key and a low budget. Ask Bob about his galley service, the Bazaar bakery, his family and what he has done today. Check that responses preserve his voice and canonical facts, leave unknown details open and avoid invented current work. Then stop any deterministic Bob process, start OpenAI world cognition, and observe model-selected eligible destinations while the server continues to own execution. Observe and record rejection or timeout behavior with a development fixture. These are owner-operated acceptance steps. BOB2.3 remains the milestone for an authenticated Kara–Bob conversation.
