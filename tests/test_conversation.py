"""Authenticated conversation lifecycle, protocol bounds and gameplay input."""

import asyncio
import math
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import glfw
import numpy as np
import test_autonomous_interior as fixtures

from distributed.autonomous import AutonomousRuntime, WorkstationRounds
from distributed.protocol import ProtocolError, encode, message
from engine.conversation_panel import ConversationPanel
from engine.input import Input
from game.building_definitions import BOBS_OVEN
from game.gameplay_modes import GameplayModes


class ConversationNetworkTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.AutonomousNetworkTests.asyncSetUp
    wait_for = fixtures.AutonomousNetworkTests.wait_for
    client = fixtures.AutonomousNetworkTests.client
    enter = fixtures.AutonomousNetworkTests.enter

    async def participants(self, *, enter=True):
        self.kara = self.client(self.fixture.first)
        self.bob = self.client(self.creds, "baker_bob")
        self.other = self.client(self.fixture.second)
        self.world = self.fixture.server
        for client in (self.kara, self.bob, self.other):
            await asyncio.to_thread(client.open)
        await self.wait_for(self.bob.interior_snapshot)
        if enter:
            await self.enter(self.kara)
            await self.enter(self.other)
        self.baker = self.world.interior.actors[self.bob.avatar]

    async def event(self, client, kind, **expected):
        def received():
            return next(
                (
                    frame
                    for frame in client.take_conversation_frames()
                    if frame["type"] == kind
                    and all(frame[key] == val for key, val in expected.items())
                ),
                None,
            )

        return await self.wait_for(received)

    def place(self, actor, point):
        actor.point = point
        self.world.interior.touch(actor)
        self.world.publish_interior()

    def invite(self, client=None):
        client = client or self.kara
        self.assertTrue(
            client.send_conversation(
                "conversation_open", target=self.bob.avatar, target_epoch=self.baker.epoch
            )
        )

    async def activate(self, *, moving=False):
        kara = self.world.interior.sessions[self.kara.session]
        self.place(kara, (0.75, -0.67))
        self.place(self.baker, (-0.028, -0.67))
        if moving:
            self.world.interior.intent(self.baker, "water")
            await self.wait_for(lambda: self.baker.moving)
        self.invite()
        active = await self.event(self.kara, "conversation_state", status="active")
        session = self.world.conversations.sessions[active["conversation"]]
        self.assertTrue(self.baker.conversation_hold)
        self.assertFalse(self.baker.moving)
        expected = math.atan2(
            kara.point[0] - self.baker.point[0], kara.point[1] - self.baker.point[1]
        )
        self.assertAlmostEqual(self.baker.yaw, expected)
        return session

    def send(self, session, text="Café — ¿qué tal?"):
        self.assertTrue(
            self.kara.send_conversation(
                "conversation_send",
                conversation=session.identity,
                revision=session.revision,
                text=text,
            )
        )

    async def test_private_unicode_runtime_reply_and_resume(self):
        await self.participants()
        session = await self.activate(moving=True)
        paused = self.baker.point
        self.assertEqual(session.interrupted_target, "water")
        self.assertTrue(
            self.kara.send_interior(
                "interior_input", control_generation=0, first_step=1, inputs=[[1, 1, 0]] * 6
            )
        )
        old = self.world.interior.sessions[self.kara.session].point
        self.send(session)
        sent = await self.event(self.kara, "conversation_event", sequence=1)
        self.assertEqual((sent["speaker"], sent["text"]), (self.kara.avatar, "Café — ¿qué tal?"))
        await self.wait_for(lambda: session.status == "thinking")
        self.send(session, "Do not allow a second turn")
        await self.event(self.kara, "conversation_state", code="turn_pending")
        runtime = AutonomousRuntime(self.bob, "NPC-007", WorkstationRounds())
        ping = self.kara.stats()["ping_samples"]
        await self.wait_for(lambda: self.kara.stats()["ping_samples"] > ping)
        self.assertEqual(self.baker.point, paused)
        self.assertEqual(self.world.interior.sessions[self.kara.session].point, old)
        self.assertEqual(self.other.take_conversation_frames(), ())
        runtime.step(time.monotonic())
        reply = await self.event(self.kara, "conversation_event", sequence=2)
        self.assertEqual(reply["speaker"], self.bob.avatar)
        for _ in range(2):
            self.kara.send_conversation(
                "conversation_close", conversation=session.identity, revision=session.revision
            )
        await self.event(self.kara, "conversation_state", status="closed", code="ended")
        await self.wait_for(lambda: self.baker.moving)
        self.assertEqual(self.baker.target, "water")
        self.assertFalse(self.baker.conversation_hold)
        self.assertEqual(self.other.take_conversation_frames(), ())

    async def test_denied_range_room_identity_and_epoch(self):
        await self.participants(enter=False)
        self.assertFalse(
            self.kara.send_conversation(
                "conversation_open", target=self.bob.avatar, target_epoch=self.baker.epoch
            )
        )
        await self.enter(self.kara)
        await self.enter(self.other)
        self.invite(self.other)
        await self.event(self.other, "conversation_state", code="participant_denied")
        self.place(self.baker, (-0.028, -0.67))
        self.invite()
        await self.event(self.kara, "conversation_state", code="out_of_reach")
        self.kara.send_conversation(
            "conversation_open", target=self.bob.avatar, target_epoch=self.baker.epoch + 1
        )
        await self.event(self.kara, "conversation_state", code="obsolete_epoch")
        self.assertEqual(self.world.conversations.sessions, {})

    async def test_interaction_clearance_and_invitation_expiration(self):
        await self.participants()
        kara = self.world.interior.sessions[self.kara.session]
        self.place(kara, (0.75, -0.67))
        self.place(self.baker, (-0.028, -0.67))
        conversations = self.world.conversations
        with patch.object(self.world.interior.navigation, "clear", return_value=False):
            self.invite()
            await self.event(self.kara, "conversation_state", code="interaction_blocked")
        peer = self.world.peers[self.kara.session]
        self.assertIsNone(
            conversations.open(
                peer,
                {"target": self.bob.avatar, "target_epoch": self.baker.epoch, "request": 2},
                time.monotonic(),
            )
        )
        session = next(iter(conversations.sessions.values()))
        self.assertEqual(session.status, "pending")
        conversations.tick(session.deadline)
        await self.event(self.kara, "conversation_state", status="closed", code="expired")
        self.assertFalse(kara.conversation_hold or self.baker.conversation_hold)
        self.assertEqual(conversations.by_peer, {})

    async def test_failure_timeout_rate_and_duplicate_rejection(self):
        await self.participants()
        session = await self.activate()
        self.send(session)
        turn = await self.event(self.bob, "conversation_turn_request")
        self.assertEqual(turn["history"][-1]["role"], "visitor")
        self.assertTrue(
            self.bob.send_conversation(
                "conversation_turn_submit",
                conversation=session.identity,
                revision=turn["revision"],
                sequence=turn["sequence"],
                code="provider_unavailable",
                text="",
            )
        )
        await self.event(self.kara, "conversation_state", code="provider_unavailable")
        self.assertFalse(
            self.bob.send_conversation(
                "conversation_turn_submit",
                conversation=session.identity,
                revision=turn["revision"],
                sequence=turn["sequence"],
                code="accepted",
                text="Late reply",
            )
        )
        self.send(session)
        await self.event(self.bob, "conversation_turn_request")
        session.turn_deadline = time.monotonic() - 1
        await self.event(self.kara, "conversation_state", code="provider_unavailable")
        peer = self.world.peers[self.kara.session]
        request = peer.conversation_request
        actor = self.world.interior.sessions[self.kara.session]
        self.world.conversations.handle(
            peer,
            {
                "type": "conversation_send",
                "request": request,
                "conversation": session.identity,
                "world_instance": self.world.instance,
                "building": self.world.interior.building,
                "zone": self.world.interior.zone,
                "grant": actor.grant,
                "epoch": actor.epoch,
                "revision": session.revision,
                "text": "Duplicate",
            },
        )
        self.assertEqual(session.sequence, 2)
        with patch.object(
            self.world.conversations.message_rates[peer.character], "take", return_value=False
        ):
            self.send(session)
            await self.event(self.kara, "conversation_state", code="rate_limit")
        self.assertEqual(session.sequence, 2)

    async def test_delayed_reply_close_then_apply_new_generation(self):
        await self.participants()
        session = await self.activate(moving=True)
        kara = self.world.interior.sessions[self.kara.session]
        held = kara.control_generation
        provider_gate = threading.Event()

        class Delayed(WorkstationRounds):
            background = True
            timeout = 2

            def reply(self, *args, **kwargs):
                provider_gate.wait(2)
                return super().reply(*args, **kwargs)

        runtime = AutonomousRuntime(self.bob, "NPC-007", Delayed())
        self.addCleanup(runtime.close)
        self.addCleanup(provider_gate.set)
        self.send(session)

        def start_reply():
            runtime.step(time.monotonic())
            return runtime.turn_work

        future, _ = await self.wait_for(start_reply)
        panel = ConversationPanel(self.kara)
        await self.wait_for(lambda: (panel.update(), panel.focused)[1])
        self.assertEqual(panel.state["status"], "thinking")
        panel.on_key(None, glfw.KEY_ESCAPE, 0, glfw.PRESS, 0)
        await self.wait_for(lambda: (panel.update(), not panel.focused)[1])
        provider_gate.set()
        await self.wait_for(future.done)
        runtime.step(time.monotonic())
        self.assertFalse(kara.conversation_hold or self.baker.conversation_hold)
        self.assertEqual(kara.control_generation, held + 1)
        self.assertEqual(kara.applied_step, 0)
        self.assertTrue(
            self.kara.send_interior(
                "interior_input", first_step=1, inputs=[[1, 0, 0]], control_generation=held
            )
        )
        await self.wait_for(lambda: self.world.interior.control_rejections)
        self.assertEqual(self.world.interior.control_rejections[-1]["reason"], "stale_generation")
        self.assertEqual(kara.applied_step, 0)
        self.assertTrue(
            self.kara.send_interior(
                "interior_input",
                first_step=1,
                inputs=[[0, 0, 1]] * 6,
                control_generation=kara.control_generation,
            )
        )
        await self.wait_for(lambda: kara.applied_step == 6)
        self.assertEqual(session.sequence, 1)

    async def test_timeout_and_bob_disconnect_restore_kara(self):
        await self.participants()
        session = await self.activate()
        actor = self.world.interior.sessions[self.kara.session]
        for reason in ("expired", "participant_unavailable"):
            generation = actor.control_generation
            if reason == "expired":
                self.world.conversations.tick(session.deadline)
            else:
                await asyncio.to_thread(self.bob.close)
            await self.event(self.kara, "conversation_state", status="closed", code=reason)
            self.assertFalse(actor.conversation_hold)
            self.assertEqual(actor.control_generation, generation + 1)
            self.assertTrue(
                self.kara.send_interior(
                    "interior_input",
                    control_generation=actor.control_generation,
                    first_step=1,
                    inputs=[[0, 1, 0]] * 6,
                )
            )
            await self.wait_for(lambda: actor.applied_step == 6)
            if reason == "expired":
                session = await self.activate()

    async def test_room_exit_disconnect_and_revocation(self):
        await self.participants()
        session = await self.activate()
        self.send(session)
        turn = await self.event(self.bob, "conversation_turn_request")
        self.place(self.world.interior.sessions[self.kara.session], (1.5, -0.67))
        self.assertTrue(self.kara.request_building(BOBS_OVEN.identity, False))
        await self.event(self.bob, "conversation_state", status="closed")
        result = await self.wait_for(self.kara.take_building_outcome)
        self.assertTrue(result["accepted"])
        self.assertFalse(
            self.bob.send_conversation(
                "conversation_turn_submit",
                conversation=session.identity,
                revision=turn["revision"],
                sequence=turn["sequence"],
                code="accepted",
                text="Late reply",
            )
        )
        await self.enter(self.kara)
        await self.activate()
        await asyncio.to_thread(self.kara.close)
        await self.event(self.bob, "conversation_state", status="closed")
        self.assertFalse(self.baker.conversation_hold)
        self.kara = self.client(self.fixture.first)
        await asyncio.to_thread(self.kara.open)
        await self.enter(self.kara)
        self.invite()
        await self.event(self.kara, "conversation_state", code="rate_limit")
        # Advance the simulated bucket clock past its opening cooldown.
        principal = self.world.peers[self.kara.session].character
        self.world.conversations.open_rates[principal].updated -= 10
        await self.activate()
        self.fixture.revoke(self.creds[1], "client")
        await self.event(self.kara, "conversation_state", status="closed")
        self.assertFalse(self.baker.conversation_hold)


class ConversationInterfaceTests(unittest.TestCase):
    def test_protocol_rejects_spoofed_speaker_control_text_and_oversize(self):
        fields = dict(
            world_instance="world",
            building="bobs-oven",
            zone="shop-floor",
            epoch=1,
            grant="grant",
            request=1,
            conversation="dialogue",
            revision=2,
        )
        self.assertTrue(encode(message("conversation_send", text="Crème brûlée", **fields)))
        for extra in ({"text": "hello", "speaker": "fake"}, {"text": "a\nb"}, {"text": "é" * 513}):
            with self.subTest(extra=extra), self.assertRaises(ProtocolError):
                encode(message("conversation_send", **fields, **extra))

    def test_visible_target_and_authority_use_their_own_reach_samples(self):
        modes = GameplayModes.__new__(GameplayModes)
        bob = dict(id="bob", asset="baker_bob", activity="moving", position=[-0.03, 0, -0.67])
        pilot = SimpleNamespace(
            position=np.array([2.09, 0, -0.67]), forward=np.array([-1, 0, 0]), grounded=True
        )
        modes.connection = SimpleNamespace(interior_snapshot=lambda: {"occupants": [bob]})
        modes.building = SimpleNamespace(
            pilot=pilot,
            presented={"bob": (0.10, 0, -0.67)},
            room=SimpleNamespace(definition=BOBS_OVEN),
        )
        self.assertEqual(modes.choose_talk_target(), bob)
        self.assertGreater(math.dist(pilot.position, bob["position"]), 2)
        modes.building.presented.clear()
        self.assertIsNone(modes.choose_talk_target())

    def test_quarantine_releases_each_key_without_requiring_a_neutral_frame(self):
        keys = {glfw.KEY_W, glfw.KEY_ESCAPE, glfw.KEY_CAPS_LOCK}
        controls = Input()
        with (
            patch("glfw.get_key", side_effect=lambda _, key: int(key in keys)),
            patch("glfw.set_window_should_close") as quit_window,
        ):
            controls.poll(None, suspended=True)
            for key, attr, expected in (
                (glfw.KEY_S, "pilot_advance", -1),
                (glfw.KEY_Q, "pilot_lateral", -1),
                (glfw.KEY_E, "pilot_lateral", 1),
                (glfw.KEY_A, "pilot_strafe", -1),
                (glfw.KEY_D, "pilot_strafe", 1),
            ):
                keys.add(key)
                controls.poll(None)
                self.assertEqual(getattr(controls, attr), expected)
                keys.remove(key)
            self.assertIn(glfw.KEY_W, controls.quarantined)
            controls.key_event(glfw.KEY_W, glfw.RELEASE, suspended=False)
            controls.key_event(glfw.KEY_W, glfw.PRESS, suspended=False)
            controls.poll(None)
            self.assertEqual(controls.pilot_advance, 1)
            quit_window.assert_not_called()

    def test_end_button_requests_close(self):
        connection = SimpleNamespace(send_conversation=Mock(return_value=True))
        panel = ConversationPanel(connection)
        panel.state = dict(conversation="room-conversation", revision=4, status="active")
        panel.size = (100, 100)
        panel.buttons["end"] = (60, 80, 100, 100)
        with (
            patch("glfw.get_window_size", return_value=(100, 100)),
            patch("glfw.get_cursor_pos", return_value=(80, 90)),
        ):
            panel.on_mouse(None, glfw.MOUSE_BUTTON_LEFT, glfw.PRESS, 0)
        connection.send_conversation.assert_called_once_with(
            "conversation_close", conversation="room-conversation", revision=4
        )

    def test_contextual_target_and_input_quarantine(self):
        modes = GameplayModes.__new__(GameplayModes)
        bob = dict(id="bob", asset="baker_bob", activity="moving", position=[0, 0, -1])
        pilot = SimpleNamespace(position=np.zeros(3), forward=np.array([0, 0, -1]), grounded=True)
        modes.connection = SimpleNamespace(interior_snapshot=lambda: {"occupants": [bob]})
        modes.building = SimpleNamespace(
            pilot=pilot,
            room=SimpleNamespace(definition=BOBS_OVEN),
        )
        self.assertEqual(modes.choose_talk_target(), bob)
        bob["position"] = [0, 0, 3]
        self.assertIsNone(modes.choose_talk_target())
        keys = {glfw.KEY_W, glfw.KEY_T, glfw.KEY_SPACE, glfw.KEY_ESCAPE}
        controls = Input()
        with (
            patch("glfw.get_key", side_effect=lambda _, key: int(key in keys)),
            patch("glfw.set_window_should_close") as quit_window,
        ):
            controls.poll(None, suspended=True)
            controls.poll(None)
            self.assertEqual(controls.pilot_advance, 0)
            self.assertFalse(controls.inspect_pressed or controls.fire_gun)
            quit_window.assert_not_called()
            keys.clear()
            controls.poll(None)
            keys.add(glfw.KEY_W)
            controls.poll(None)
            self.assertEqual(controls.pilot_advance, 1)
