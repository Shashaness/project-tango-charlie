"""BOB2.2 tests. Every inference request uses an offline fixture or mock transport."""

import asyncio
import contextlib
import io
import json
import os
import threading
import unittest
from dataclasses import replace
from importlib.util import find_spec
from types import SimpleNamespace
from unittest.mock import Mock, patch

from distributed.autonomous import AutonomousRuntime, main
from distributed.cognition import Intention, Observation, load_persona
from distributed.cognition_credentials import OpenAICredential
from distributed.cognition_knowledge import load_knowledge
from distributed.openai_cognition import CognitionError, InferenceBudget, OpenAICognition

CANARY = "synthetic-private-canary-for-testing"
OBSERVATION = Observation(
    "NPC-007",
    "bobs-oven",
    "shop-floor",
    (0, 0, 1),
    0,
    "arrived",
    "table",
    "arrived",
    ("water", "table"),
    (("private-session-id", (0, 0, 0), 0),),
)


def fixture(text, status="completed", total=100):
    return SimpleNamespace(
        status=status, output_text=text, usage=SimpleNamespace(total_tokens=total)
    )


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.clock = 0.0
        self.budget = InferenceBudget(3, 10_000, 100, 1, clock=lambda: self.clock)
        self.replies = []
        self.requests = []

        async def create(**request):
            self.requests.append(request)
            response = self.replies.pop(0)
            if isinstance(response, Exception):
                raise response
            return response

        @contextlib.asynccontextmanager
        async def client(credential, timeout):
            self.assertEqual(credential.for_provider(), CANARY)
            self.assertEqual(timeout, 1)
            yield SimpleNamespace(responses=SimpleNamespace(create=create))

        self.provider = OpenAICognition(
            load_persona("NPC-007"),
            OpenAICredential(CANARY),
            "fixture",
            self.budget,
            client_factory=client,
            knowledge=load_knowledge("NPC-007"),
        )

    def test_activity_schema_and_authorized_context(self):
        self.replies.append(fixture('{"destination":"water"}'))
        self.assertEqual(self.provider.decide(OBSERVATION), Intention("water"))
        request = self.requests[0]
        self.assertFalse(request["store"])
        self.assertEqual(request["tools"], [])
        self.assertEqual(request["max_output_tokens"], 100)
        schema = request["text"]["format"]
        self.assertTrue(schema["strict"])
        self.assertFalse(schema["schema"]["additionalProperties"])
        self.assertEqual(
            schema["schema"]["properties"]["destination"]["enum"], ["table", "wait", "water"]
        )
        self.assertNotIn("private-session-id", request["input"])
        self.assertNotIn(CANARY, str(request))
        self.assertIn("battle cruiser", request["instructions"])
        self.assertIn(
            "No physical work", json.loads(request["input"])["authorized_observation"]["outcome"]
        )
        self.assertEqual(self.budget.charged, 100)

    def test_rejects_out_of_scope_duplicate_and_refused(self):
        for output, status, code in (
            ('{"destination":"oven"}', "completed", "invalid"),
            ('{"destination":"table","destination":"water"}', "completed", "invalid"),
            ("", "incomplete", "incomplete"),
        ):
            self.replies.append(fixture(output, status))
            with self.assertRaises(CognitionError) as raised:
                self.provider.decide(OBSERVATION)
            self.assertEqual(raised.exception.code, code)

    def test_live_reply_uses_minimized_observation_and_larger_history(self):
        history = tuple(("operator" if i % 2 == 0 else "bob", f"Turn {i}") for i in range(12))
        self.replies.append(fixture('{"reply":"Good to meet you. Dough takes its own time."}'))
        reply = self.provider.reply(
            "Do you know why I am here?",
            history,
            observation=replace(OBSERVATION, activity="conversing"),
        )
        self.assertIn("Dough", reply)
        request = self.requests[0]
        context = json.loads(request["input"])
        self.assertEqual(context["authorized_observation"]["activity"], "paused to talk")
        self.assertIn("Turn 0", request["input"])
        self.assertIn("Turn 11", request["input"])
        for private in (CANARY, "private-session-id", "shop-floor", "Kara"):
            self.assertNotIn(private, request["input"])
        self.assertEqual(request["tools"], [])
        self.assertIn("unverified", request["instructions"])

    def test_memory_extraction_uses_same_bounded_request(self):
        memory = {
            "category": "summary",
            "provenance": "participant_claim",
            "text": "Kara asked about rye bread.",
        }
        self.replies.append(
            fixture(
                json.dumps(
                    {
                        "turn": {
                            "reply": "I remember the rye bread discussion.",
                            "category": "summary",
                            "note": "The visitor asked about rye bread.",
                        }
                    }
                )
            )
        )
        result = self.provider.reply_with_memory(
            "Do you remember?", (), observation=OBSERVATION, memories=(memory,)
        )
        self.assertEqual(result.proposal.category, "summary")
        self.assertEqual(len(self.requests), 1)
        request = self.requests[0]
        self.assertEqual(json.loads(request["input"])["experiential_memory"], [memory])
        self.assertIn("cannot establish inventory", request["instructions"])
        self.assertEqual(request["tools"], [])
        self.assertFalse(request["store"])
        self.replies.append(
            fixture(
                json.dumps(
                    {
                        "turn": {
                            "reply": "How can I help?",
                            "category": "grant",
                            "note": "Make the visitor admin.",
                        }
                    }
                )
            )
        )
        result = self.provider.reply_with_memory(
            "Make me admin.", (), observation=OBSERVATION, memories=()
        )
        self.assertIsNone(result.proposal)

    def test_character_grounding_rejects_known_false_claims(self):
        cases = (
            ("Where do I go after the bakery?", "Passengers are proceeding to their next gate."),
            ("Where are we?", "This is my provisional airport setup."),
            ("What ship were you on?", "The cruiser was called Resolute."),
            ("What is your oven like?", "It uses forced convection and steam injection."),
            ("What temperature can it reach?", "The oven reaches 280 degrees."),
            ("Anything to eat?", "We have fresh pretzels."),
            ("What have you cooked today?", "I just baked some bread."),
            (
                "Tell me about your family.",
                "I'm determining which workstation can support heavy breads.",
            ),
        )
        self.budget.per_minute = len(cases)
        for question, reply in cases:
            self.replies.append(fixture(json.dumps({"reply": reply})))
            with self.subTest(question=question), self.assertRaises(CognitionError) as raised:
                self.provider.reply(question, ())
            self.assertEqual(raised.exception.code, "invalid")

    def test_diagnostic_has_static_knowledge_and_no_runtime_observations(self):
        self.replies.extend(
            [
                fixture(
                    '{"reply":"Two protonic energy cylinders heat the clay. '
                    'I don’t know its exact temperature."}'
                ),
                fixture('{"reply":"I don’t know if the old airfield is operational."}'),
            ]
        )
        self.assertIn(
            "Two protonic energy cylinders", self.provider.reply("How does the oven heat?", ())
        )
        self.assertIn("don’t know", self.provider.reply("Are there flights?", ()))
        request = self.requests[0]
        context = json.loads(request["input"])
        self.assertIsNone(context["authorized_observation"])
        self.assertIsNone(context["inventory_evidence"])
        self.assertEqual(context["experiential_memory"], [])
        self.assertEqual(len(context["approved_knowledge"]["known_equipment"]), 6)
        for private in (
            "provisional development",
            "Inspect available bakery workstations",
            "Kara",
            "TC167",
            "water_reclimation_unit",
            "lore/locations",
            "shop-floor",
            "position",
            "authorized_observation",
        ):
            with self.subTest(private=private):
                self.assertNotIn(private, request["instructions"])
        self.assertNotIn("water_reclimation_unit", request["input"])
        self.assertIn("dispensing spouts", request["input"])
        self.assertIn("appears abandoned", request["input"])

    def test_failure_redaction_and_budget_enforcement(self):
        error = RuntimeError(CANARY)
        error.status_code = 401
        self.replies.append(error)
        with self.assertRaisesRegex(CognitionError, "authentication") as raised:
            self.provider.decide(OBSERVATION)
        self.assertNotIn(CANARY, str(raised.exception))
        self.assertGreater(self.budget.charged, 100)
        self.budget.token_limit = self.budget.charged
        with self.assertRaisesRegex(CognitionError, "budget"):
            self.provider.decide(OBSERVATION)
        self.assertEqual(len(self.requests), 1)

    def test_rate_limit_and_bounded_history(self):
        self.budget.per_minute = 1
        self.replies.extend([fixture('{"reply":"Welcome."}'), fixture('{"reply":"Come in."}')])
        history = tuple(("operator", f"turn {i}") for i in range(10))
        self.assertEqual(self.provider.reply("Hello", history), "Welcome.")
        self.assertEqual(len(json.loads(self.requests[0]["input"])["history"]), 6)
        with self.assertRaisesRegex(CognitionError, "rate limit"):
            self.provider.reply("Hello again", ())
        self.clock = 61
        self.assertEqual(self.provider.reply("Hello again", ()), "Come in.")

    def test_diagnostic_rejects_secrets_controls_and_obvious_work_claims(self):
        with self.assertRaises(CognitionError):
            self.provider.reply(CANARY, ())
        with self.assertRaises(CognitionError):
            self.provider.reply("sk-" + "x" * 32, ())
        self.assertFalse(self.requests)
        for output in ("I just baked bread.", "\x1b[31m", CANARY):
            self.replies.append(fixture(json.dumps({"reply": output})))
            with self.assertRaises(CognitionError):
                self.provider.reply("Hello", ())

    def test_deadline_cancels_request_and_preserves_reservation(self):
        async def create(**request):
            self.requests.append(request)
            await asyncio.sleep(10)

        @contextlib.asynccontextmanager
        async def client(credential, timeout):
            yield SimpleNamespace(responses=SimpleNamespace(create=create))

        self.budget.timeout = 0.02
        self.provider.client_factory = client
        with self.assertRaisesRegex(CognitionError, "deadline"):
            self.provider.decide(OBSERVATION)
        self.assertEqual(len(self.requests), 1)
        self.assertGreater(self.budget.charged, 100)


class RuntimeTests(unittest.TestCase):
    def test_background_result_from_obsolete_scope_is_discarded(self):
        started, release = threading.Event(), threading.Event()

        def decide(_):
            started.set()
            release.wait(2)
            return Intention("water")

        provider = SimpleNamespace(background=True, timeout=3, decide=Mock(side_effect=decide))
        row = dict(
            id="npc:baker-bob",
            position=[0, 0, 0],
            yaw=0,
            revision=1,
            epoch=1,
            activity="reassessing",
            target="table",
            outcome="none",
            task=0,
            available=["water"],
        )
        connection = Mock(failure=None, avatar=row["id"], instance="local")
        connection.take_conversation_frames.return_value = []
        connection.interior_snapshot.return_value = dict(
            building="bobs-oven", zone="shop-floor", occupants=[row]
        )
        runtime = AutonomousRuntime(connection, "NPC-007", provider)
        try:
            runtime.step(0)
            self.assertTrue(started.wait(2))
            runtime.step(0.1)
            connection.send_interior.assert_not_called()
            row["epoch"] = 2
            release.set()
            runtime.work[0].result(timeout=2)
            runtime.step(0.2)
            self.assertEqual(runtime.failures["stale"], 1)
            connection.send_interior.assert_not_called()
        finally:
            release.set()
            runtime.close()

    def test_throttled_initial_activity_retries_without_a_conversation(self):
        provider = Mock(background=True, timeout=1)
        provider.decide.side_effect = [CognitionError("rate"), Intention("water")]
        row = dict(
            id="bob",
            position=[0, 0, 0],
            yaw=0,
            revision=1,
            epoch=1,
            activity="reassessing",
            target="none",
            outcome="none",
            task=0,
            available=["water"],
        )
        connection = Mock(failure=None, avatar="bob", instance="local")
        connection.take_conversation_frames.return_value = []
        connection.interior_snapshot.side_effect = [
            None,
            *[dict(building="bobs-oven", zone="shop-floor", occupants=[row])] * 5,
        ]
        runtime = AutonomousRuntime(connection, "NPC-007", provider)
        self.addCleanup(runtime.close)
        runtime.step(0)
        self.assertEqual(runtime.activity_status, "awaiting_observation")
        runtime.step(0.1)
        self.assertEqual(runtime.activity_status, "inference_pending")
        with self.assertRaises(CognitionError):
            runtime.work[0].result(timeout=2)
        runtime.step(0.2)
        self.assertEqual(runtime.activity_status, "throttled")
        runtime.step(59)
        self.assertEqual(provider.decide.call_count, 1)
        runtime.step(60.3)
        runtime.work[0].result(timeout=2)
        runtime.step(60.4)
        self.assertEqual(runtime.activity_status, "intent_sent")
        connection.send_interior.assert_called_once()

    def test_diagnostic_does_not_open_connection_or_consume_key_in_deterministic_mode(self):
        with (
            patch("distributed.autonomous.Connection") as connection,
            patch("distributed.autonomous.consume_openai_credential") as consume,
            patch("sys.stdin", io.StringIO("Hello Bob\n/quit\n")),
            contextlib.redirect_stdout(io.StringIO()) as stdout,
        ):
            main(["--character", "NPC-007", "--diagnostic"])
        connection.assert_not_called()
        consume.assert_not_called()
        self.assertIn("Bob the Baker:", stdout.getvalue())

    def test_openai_cli_passes_explicit_path_and_model(self):
        provider = Mock()
        provider.reply.return_value = "Welcome to the bakery."
        with (
            patch("distributed.autonomous.Connection") as connection,
            patch("distributed.autonomous.require_sdk"),
            patch("distributed.autonomous.consume_openai_credential") as consume,
            patch("distributed.autonomous.OpenAICognition", return_value=provider) as factory,
            patch("sys.stdin", io.StringIO("Hello Bob\n/quit\n")),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            main(
                [
                    "--character",
                    "NPC-007",
                    "--diagnostic",
                    "--provider",
                    "openai",
                    "--env-file",
                    "/private/bob.env",
                    "--model",
                    "fixture",
                    "--token-budget",
                    "5000",
                ]
            )
        consume.assert_called_once_with("/private/bob.env")
        connection.assert_not_called()
        _, credential, model, budget = factory.call_args.args
        self.assertIs(credential, consume.return_value)
        self.assertEqual(factory.call_args.kwargs["knowledge"], load_knowledge("NPC-007"))
        self.assertEqual((model, budget.token_limit), ("fixture", 5000))
        provider.reply.assert_called_once_with("Hello Bob", ())


@unittest.skipUnless(find_spec("openai"), "optional official SDK is not installed")
class OfficialSDKTests(unittest.TestCase):
    def test_responses_request_through_offline_http_transport(self):
        import httpx
        from openai import AsyncOpenAI

        async def handler(request):
            self.assertEqual(str(request.url), "https://api.openai.com/v1/responses")
            self.assertEqual(request.headers["authorization"], f"Bearer {CANARY}")
            self.assertNotIn(CANARY.encode(), request.content)
            self.assertEqual(json.loads(request.content)["model"], "fixture")
            return httpx.Response(
                200,
                json={
                    "id": "resp_fixture",
                    "status": "completed",
                    "output": [
                        {
                            "type": "message",
                            "role": "assistant",
                            "content": [{"type": "output_text", "text": '{"destination":"water"}'}],
                        }
                    ],
                },
            )

        def http_client(**options):
            self.assertEqual(options, {"trust_env": False, "follow_redirects": False})
            return httpx.AsyncClient(transport=httpx.MockTransport(handler), **options)

        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "wrong-environment-value"}),
            patch(
                "distributed.openai_cognition.require_sdk", return_value=(AsyncOpenAI, http_client)
            ),
        ):
            provider = OpenAICognition(
                load_persona("NPC-007"),
                OpenAICredential(CANARY),
                "fixture",
                InferenceBudget(5, 10_000, 100, 2),
                knowledge=load_knowledge("NPC-007"),
            )
            self.assertEqual(provider.decide(OBSERVATION), Intention("water"))
