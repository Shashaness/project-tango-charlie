"""Authenticated headless runtime for configured autonomous characters."""

import argparse
import json
import math
import sqlite3
import sys
import time
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor

from .cognition import (
    MAX_HISTORY,
    MAX_TURN_BYTES,
    load_persona,
)
from .cognition import (
    Intention as Intention,
)
from .cognition import (
    Observation as Observation,
)
from .cognition import (
    WorkstationRounds as WorkstationRounds,
)
from .cognition_credentials import consume_openai_credential
from .cognition_knowledge import load_knowledge
from .cognitive_memory import CharacterMemory, CognitiveReply
from .connection import Connection
from .interior import load_configuration
from .openai_cognition import CognitionError, InferenceBudget, OpenAICognition, require_sdk
from .protocol import CONVERSATION_TEXT_BYTES
from .tls import RuntimeTLS


class AutonomousRuntime:
    def __init__(self, connection, character, provider, *, pause=1.0, memory=None):
        self.connection = connection
        self.character = character
        self.provider = provider
        self.pause = pause
        if memory is not None and memory.character != character:
            raise ValueError("Cognitive memory belongs to a different character")
        self.memory = memory
        self.awaiting_acceptance = None
        self.observed = None
        self.activity_states = Counter()
        self.activity_status = None
        self.next_decision = 0.0
        self.pending_after = None
        self.decisions = 0
        self.arrivals = 0
        self.last_arrival = None
        self.worker = (
            ThreadPoolExecutor(max_workers=1) if getattr(provider, "background", False) else None
        )
        self.work = None
        self.last_event = None
        self.failures = Counter()
        self.provider_disabled = False
        self.turn = self.turn_work = None
        self.conversation = None

    def close(self):
        if self.worker is not None:
            self.worker.shutdown(cancel_futures=True)

    def activity_status_changed(self, status):
        if status == self.activity_status:
            return
        self.activity_status = status
        self.activity_states[status] += 1
        if self.activity_states[status] <= 2:
            print(f"Activity {status}", flush=True)

    def submit(self, intention, observation, binding, now):
        target = intention.target if isinstance(intention, Intention) else None
        if target == "wait" or target in observation.destinations:
            if self.connection.send_interior("interior_intent", expected=binding, target=target):
                self.pending_after = binding[-1]
                self.decisions += 1
                self.activity_status_changed(
                    "no_available_destinations"
                    if target == "wait" and not observation.destinations
                    else "intentional_wait"
                    if target == "wait"
                    else "intent_sent"
                )
                if target == "wait":
                    self.next_decision = now + 15
            else:
                self.activity_status_changed("intent_binding_changed")
                self.last_event = None
        else:
            self.failures["invalid"] += 1
            self.activity_status_changed("inference_invalid")
            self.last_event = None
            self.next_decision = now + 15

    def finish_decision(self, binding, now):
        future, observation, expected, deadline = self.work
        if not future.done():
            return
        self.work = None
        try:
            intention = future.result()
        except CognitionError as error:
            self.failures[error.code] += 1
            if error.code in {"authentication", "budget"}:
                self.provider_disabled = True
            else:
                self.last_event = None
                self.next_decision = now + (60 if error.code == "rate" else 15)
            self.activity_status_changed(
                "throttled" if error.code == "rate" else f"inference_{error.code}"
            )
        except Exception:
            self.failures["unavailable"] += 1
            self.activity_status_changed("inference_failure")
            self.last_event = None
            self.next_decision = now + 15
        else:
            if now <= deadline and binding == expected:
                self.submit(intention, observation, binding, now)
            else:
                reason = "expired" if now > deadline else "stale"
                self.failures[reason] += 1
                self.activity_status_changed(f"inference_{reason}")
                self.last_event = None
                if reason == "expired":
                    self.next_decision = now + 15

    def receive_conversation(self):
        for value in self.connection.take_conversation_frames():
            if value["type"] == "conversation_state":
                self.conversation = value
                if value["status"] != "thinking":
                    self.turn = None
                    self.awaiting_acceptance = None
            elif value["type"] == "conversation_event" and self.awaiting_acceptance:
                turn, reply, proposal = self.awaiting_acceptance
                if (
                    value["conversation"] == turn["conversation"]
                    and value["sequence"] == turn["sequence"] + 1
                    and value["revision"] == turn["revision"] + 1
                    and value["speaker"] == self.connection.avatar
                    and value["text"] == reply
                ):
                    self.awaiting_acceptance = None
                    try:
                        self.memory.completed_turn(
                            turn["conversation"],
                            turn["sequence"],
                            turn["participant"],
                            turn["history"][-1]["text"],
                            proposal,
                        )
                    except sqlite3.Error:
                        self.failures["memory_write"] += 1
            elif value["type"] == "conversation_turn_request":
                self.turn = value

    def dialogue(self, observation, epoch):
        if self.turn_work is not None:
            future, turn = self.turn_work
            if not future.done():
                return
            self.turn_work = None
            try:
                text = future.result()
            except CognitionError as error:
                self.failures[error.code] += 1
                if error.code in {"authentication", "budget"}:
                    self.provider_disabled = True
                text = ""
            except Exception:
                text = ""
            self.finish_turn(turn, text)
        if self.turn is None or self.work is not None or self.turn_work is not None:
            return
        turn, self.turn = self.turn, None
        if (
            self.conversation is None
            or self.conversation["status"] != "thinking"
            or turn["epoch"] != epoch
            or any(turn[key] != self.conversation[key] for key in ("conversation", "revision"))
        ):
            return
        history = tuple(
            ("operator" if item["role"] == "visitor" else "bob", item["text"])
            for item in turn["history"]
        )
        memories = ()
        recall = getattr(self.provider, "reply_with_memory", None)
        if self.memory is not None and recall is not None and not self.provider_disabled:
            try:
                memories = self.memory.retrieve(turn["participant"], history[-1][1])
            except sqlite3.Error:
                self.failures["memory_read"] += 1
        reply = self.provider.reply
        options = {"observation": observation}
        if self.memory is not None and recall is not None:
            reply = recall
            options["memories"] = memories
        if self.worker is not None:
            if self.provider_disabled:
                self.finish_turn(turn, "")
            else:
                self.turn_work = (
                    self.worker.submit(reply, history[-1][1], history[:-1], **options),
                    turn,
                )
        else:
            self.finish_turn(turn, reply(history[-1][1], history[:-1], **options))

    def finish_turn(self, turn, text):
        proposal = None
        if isinstance(text, CognitiveReply):
            proposal, text = text.proposal, text.text
        text = " ".join(text.split()) if isinstance(text, str) else ""
        if not text.isprintable() or len(text.encode("utf-8")) > CONVERSATION_TEXT_BYTES:
            text = ""
        sent = self.connection.send_conversation(
            "conversation_turn_submit",
            conversation=turn["conversation"],
            revision=turn["revision"],
            sequence=turn["sequence"],
            code="accepted" if text else "provider_unavailable",
            text=text,
        )
        if sent and text and self.memory is not None:
            self.awaiting_acceptance = turn, text, proposal

    def step(self, now):
        self.receive_conversation()
        if self.connection.failure is not None:
            raise ConnectionError(self.connection.failure)
        frame = self.connection.interior_snapshot()
        if frame is None:
            self.activity_status_changed("awaiting_observation")
            return
        own = next(row for row in frame["occupants"] if row["id"] == self.connection.avatar)
        if own["activity"] == "arrived" and own["task"] != self.last_arrival:
            self.last_arrival = own["task"]
            self.arrivals += 1
            self.next_decision = max(self.next_decision, now + self.pause)
        binding = (
            self.connection.instance,
            frame["building"],
            frame["zone"],
            own["epoch"],
            own["revision"],
        )
        if self.work is not None:
            if not self.work[0].done() and now > self.work[3]:
                self.activity_status_changed("inference_deadline_pending")
            self.finish_decision(binding, now)
            if self.work is not None:
                return
        observation = Observation(
            self.character,
            frame["building"],
            frame["zone"],
            tuple(own["position"]),
            own["yaw"],
            own["activity"],
            own["target"],
            own["outcome"],
            tuple(own["available"]),
            tuple(
                (row["id"], tuple(row["position"]), row["yaw"])
                for row in frame["occupants"]
                if row["id"] != own["id"] and math.dist(own["position"], row["position"]) <= 4
            ),
        )
        if self.memory is not None and binding != self.observed:
            self.observed = binding
            if own["activity"] in {"arrived", "failed"}:
                try:
                    self.memory.observe(binding[0], binding[3], binding[4], observation)
                except sqlite3.Error:
                    self.failures["memory_write"] += 1
        if self.turn is not None or self.turn_work is not None or own["activity"] == "conversing":
            self.dialogue(observation, own["epoch"])
            return
        if (
            self.provider_disabled
            or now < self.next_decision
            or own["activity"] in {"planning", "moving", "stopped"}
            or (self.pending_after is not None and own["revision"] <= self.pending_after)
        ):
            return
        self.next_decision = now + self.pause
        if self.worker is None:
            self.submit(self.provider.decide(observation), observation, binding, now)
        else:
            event = (
                *binding[:-1],
                own["revision"],
                own["task"],
                own["activity"],
                own["outcome"],
                observation.destinations,
                tuple(occupant[0] for occupant in observation.nearby[:4]),
            )
            if event == self.last_event:
                return
            self.last_event = event
            self.activity_status_changed("inference_pending")
            deadline = now + self.provider.timeout
            self.work = (
                self.worker.submit(self.provider.decide, observation),
                observation,
                binding,
                deadline,
            )


def run_diagnostic(provider, name, source=None):
    source = sys.stdin if source is None else source
    history = deque(maxlen=MAX_HISTORY)
    print("Operator diagnostic. Type /quit to exit.", flush=True)
    while True:
        line = source.readline(MAX_TURN_BYTES + 2)
        if not line or line.strip() == "/quit":
            return
        if len(line.rstrip("\r\n").encode("utf-8", errors="replace")) > MAX_TURN_BYTES:
            while line and not line.endswith("\n"):
                line = source.readline(MAX_TURN_BYTES + 2)
            print("Input exceeds the diagnostic limit.", file=sys.stderr, flush=True)
            continue
        text = line.strip()
        if not text:
            continue
        try:
            reply = provider.reply(text, tuple(history))
        except CognitionError as error:
            print(str(error), file=sys.stderr, flush=True)
            if error.code in {"authentication", "budget"}:
                return
            continue
        print(f"{name}: {reply}", flush=True)
        history.extend((("operator", text), ("bob", reply)))


def peak_rss():
    if sys.platform == "win32":
        return None
    import resource

    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--character", required=True)
    parser.add_argument("--tls-config")
    parser.add_argument(
        "--memory-dir",
        default="~/.ptc/cognitive-memory",
        help="Private external directory for character-owned SQLite memory",
    )
    parser.add_argument("--provider", choices=("deterministic", "openai"), default="deterministic")
    parser.add_argument("--model")
    parser.add_argument("--persona", help="Optional path to an authored persona")
    parser.add_argument("--env-file", help="Explicit external OpenAI environment file")
    parser.add_argument(
        "--diagnostic", action="store_true", help="Local terminal conversation only"
    )
    parser.add_argument("--requests-per-minute", type=int, default=6)
    parser.add_argument("--token-budget", type=int, default=100_000)
    parser.add_argument("--max-output-tokens", type=int, default=384)
    parser.add_argument("--inference-timeout", type=float, default=12)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=7766)
    parser.add_argument("--timeout", type=float, default=8)
    parser.add_argument("--seconds", type=float, help="Bound the run for development verification")
    args = parser.parse_args(argv)
    _, profiles = load_configuration()
    config = profiles.get(args.character)
    if (
        config is None
        or not 1 <= args.port <= 65535
        or not math.isfinite(args.timeout)
        or args.timeout <= 0
        or (args.seconds is not None and (not math.isfinite(args.seconds) or args.seconds <= 0))
    ):
        parser.error("Expected an approved autonomous character, port and positive timeout")
    if args.diagnostic == bool(args.tls_config):
        parser.error(
            "Specify --tls-config for world operation or --diagnostic for a local terminal."
        )
    if args.provider == "deterministic" and (args.env_file is not None or args.model is not None):
        parser.error("--env-file and --model require --provider openai.")
    if args.provider == "openai" and (
        not args.model
        or not args.model.isascii()
        or not args.model.isprintable()
        or len(args.model) > 100
        or not 1 <= args.requests_per_minute <= 60
        or not 1 <= args.token_budget <= 10_000_000
        or not 16 <= args.max_output_tokens <= 2048
        or not 0 < args.inference_timeout <= 60
    ):
        parser.error("Specify an OpenAI model and valid inference limits.")

    connection = None
    runtime = None
    memory = None
    start, cpu_start = time.monotonic(), time.process_time()
    try:
        provider = WorkstationRounds()
        if args.provider == "openai":
            persona = load_persona(args.character, args.persona)
            budget = InferenceBudget(
                args.requests_per_minute,
                args.token_budget,
                args.max_output_tokens,
                args.inference_timeout,
            )
            credential = consume_openai_credential(args.env_file)
            require_sdk()
            provider = OpenAICognition(
                persona, credential, args.model, budget, knowledge=load_knowledge(args.character)
            )
        elif args.persona is not None or args.diagnostic:
            persona = load_persona(args.character, args.persona)
        if args.diagnostic:
            run_diagnostic(provider, persona.name)
            return
        memory = CharacterMemory(args.character, args.memory_dir)
        tls = RuntimeTLS.load(args.tls_config, server=False)
        connection = Connection(args.host, args.port, args.timeout, tls=tls, asset=config["asset"])
        connection.open()
        runtime = AutonomousRuntime(connection, args.character, provider, memory=memory)
        print(f"READY {args.character} {connection.avatar}", flush=True)
        while args.seconds is None or time.monotonic() - start < args.seconds:
            runtime.step(time.monotonic())
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    except (OSError, RuntimeError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f"Autonomous runtime failed: {error}\n")
    finally:
        if connection is not None:
            connection.close()
        if runtime is not None:
            runtime.receive_conversation()
            runtime.close()
        if memory is not None:
            memory.close()
        if runtime is not None:
            print(
                "Autonomous metrics "
                + json.dumps(
                    connection.stats()
                    | {
                        "decisions": runtime.decisions,
                        "arrivals": runtime.arrivals,
                        "cpu_seconds": time.process_time() - cpu_start,
                        "peak_rss_native_units": peak_rss(),
                        "cognition_failures": dict(runtime.failures),
                        "activity_states": dict(runtime.activity_states),
                    }
                ),
                flush=True,
            )


if __name__ == "__main__":
    main()
