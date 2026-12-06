"""Integration tier: `ws/voice/` through the real ASGI application and the
real JWT middleware, with the bridge replaced (no Live session, no model)."""

import json
from unittest.mock import patch

from channels.testing import WebsocketCommunicator
from django.test import TransactionTestCase, override_settings
from rest_framework_simplejwt.tokens import RefreshToken

from config.asgi import application
from services.accounts.models import Organisation, User
from services.voice.consumers import NOT_SIGNED_IN, VOICE_OFF, VoiceConsumer
from services.voice.live import Unavailable


class EchoBridge:
    """Says what it was given, so the socket's two directions can be seen."""

    made = []

    def __init__(self, user, send_json, send_bytes, about=""):
        self.about = about
        self.user, self.send_json, self.send_bytes = user, send_json, send_bytes
        self.got = []
        EchoBridge.made.append(self)

    async def run(self):
        import asyncio

        await self.send_json({"type": "ready"})
        await self.send_bytes(b"\x10\x20")
        while len(self.got) < 3:
            await asyncio.sleep(0.01)
        raise Unavailable("This voice session reached its time limit.")

    def audio(self, data):
        self.got.append(("audio", data))

    def text(self, text):
        self.got.append(("text", text))

    def press_confirm(self, ref):
        self.got.append(("confirm", ref))


@override_settings(VOICE_ENABLED=True)
@patch.object(VoiceConsumer, "bridge_class", EchoBridge)
class VoiceConsumerTests(TransactionTestCase):
    def setUp(self):
        EchoBridge.made = []
        org = Organisation.objects.create(name="Acme Inc")
        self.user = User.objects.create_user(
            email="carl@acme.io", password="supersecret1", name="Carl", organisation=org
        )
        # Made here: issuing a token writes a row, which async code may not do.
        self.token = str(RefreshToken.for_user(self.user).access_token)

    def socket(self, user=None):
        token = self.token if user else ""
        return WebsocketCommunicator(application, f"/ws/voice/?token={token}")

    async def test_someone_not_signed_in_is_turned_away(self):
        connected, code = await self.socket().connect()
        self.assertEqual((connected, code), (False, NOT_SIGNED_IN))
        self.assertEqual(EchoBridge.made, [])

    async def test_the_thing_it_was_opened_from_reaches_the_session(self):
        socket = WebsocketCommunicator(application, f"/ws/voice/?token={self.token}&about=task:41")
        connected, _ = await socket.connect()
        self.assertTrue(connected)
        self.assertEqual(EchoBridge.made[0].about, "task:41")
        await socket.disconnect()

    async def test_voice_switched_off_opens_no_session(self):
        with override_settings(VOICE_ENABLED=False):
            connected, code = await self.socket(self.user).connect()
        self.assertEqual((connected, code), (False, VOICE_OFF))
        self.assertEqual(EchoBridge.made, [])

    async def test_audio_and_words_pass_both_ways_and_an_end_is_said(self):
        socket = self.socket(self.user)
        connected, _ = await socket.connect()
        self.assertTrue(connected)
        self.assertEqual(json.loads(await socket.receive_from()), {"type": "ready"})
        self.assertEqual(await socket.receive_from(), b"\x10\x20")
        await socket.send_to(bytes_data=b"\x00" * 320)
        await socket.send_to(bytes_data=b"\x00" * (64 * 1024 + 1))  # not ours: dropped
        await socket.send_to(text_data="not json")
        await socket.send_to(text_data=json.dumps({"type": "text", "text": "  hello  "}))
        await socket.send_to(text_data=json.dumps({"type": "confirm", "ref": "bundle:7"}))
        error = json.loads(await socket.receive_from())
        self.assertEqual(error["type"], "error")
        self.assertIn("time limit", error["detail"])
        [bridge] = EchoBridge.made
        self.assertEqual(bridge.user, self.user)
        self.assertEqual(
            bridge.got, [("audio", b"\x00" * 320), ("text", "hello"), ("confirm", "bundle:7")]
        )
        await socket.disconnect()

    async def test_leaving_ends_the_session(self):
        socket = self.socket(self.user)
        await socket.connect()
        await socket.receive_from()
        await socket.disconnect()
        [bridge] = EchoBridge.made
        self.assertEqual(bridge.got, [])
