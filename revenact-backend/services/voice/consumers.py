"""`ws/voice/`: a spoken session with Alfred (voice spec V-1).

The app connects with the same access token as every other socket here
(`?token=`, core/ws_auth.py). Then:

- binary frames up: the microphone, 16 kHz 16-bit mono PCM;
- binary frames down: Alfred's voice, 24 kHz 16-bit mono PCM;
- JSON up: `{"type": "text", "text": ...}` (typed words, where there is no
  microphone), `{"type": "confirm", "ref": ...}` (the Confirm button),
  `{"type": "stop"}`;
- JSON down: `ready`, `transcript` (`role`: user or alfred), `tool`
  (`state`: running or done, with `result`), `interrupted` (drop what is
  still queued to play), `turn_complete`, `error` (`detail`, then the
  socket closes).

Close codes: 4003 not signed in, 4004 voice is off for this deployment.
"""

import asyncio
import contextlib
import json
from urllib.parse import parse_qs

from channels.generic.websocket import AsyncWebsocketConsumer
from django.conf import settings

from .live import Bridge, Unavailable

#: One microphone frame is a few KB. Anything far larger is not audio from our app.
MAX_FRAME = 64 * 1024
NOT_SIGNED_IN, VOICE_OFF = 4003, 4004


class VoiceConsumer(AsyncWebsocketConsumer):
    bridge_class = Bridge

    async def connect(self):
        user = self.scope["user"]
        if user.is_anonymous:
            await self.close(code=NOT_SIGNED_IN)
            return
        if not settings.VOICE_ENABLED:
            await self.close(code=VOICE_OFF)
            return
        await self.accept()
        # TA-7: `?about=task:41` or `?about=bundle:12`, the thing it was opened from.
        query = parse_qs(self.scope.get("query_string", b"").decode("utf-8", "ignore"))
        about = (query.get("about") or [""])[0]
        self.bridge = self.bridge_class(user, self._json, self._bytes, about=about)
        self.session = asyncio.create_task(self._hold())

    async def _hold(self):
        try:
            await self.bridge.run()
        except Unavailable as stopped:
            await self._json({"type": "error", "detail": str(stopped)})
        with contextlib.suppress(Exception):
            await self.close()

    async def receive(self, text_data=None, bytes_data=None):
        if not hasattr(self, "bridge"):
            return
        if bytes_data is not None:
            if len(bytes_data) <= MAX_FRAME:
                self.bridge.audio(bytes_data)
            return
        try:
            message = json.loads(text_data or "")
        except ValueError:
            return
        if not isinstance(message, dict):
            return
        kind = message.get("type")
        if kind == "text" and isinstance(message.get("text"), str) and message["text"].strip():
            self.bridge.text(message["text"].strip())
        elif kind == "confirm" and isinstance(message.get("ref"), str):
            self.bridge.press_confirm(message["ref"])
        elif kind == "stop":
            await self.close()

    async def disconnect(self, close_code):
        session = getattr(self, "session", None)
        if session is not None and not session.done():
            session.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await session

    async def _json(self, payload):
        with contextlib.suppress(Exception):  # the app has gone: nothing to tell
            await self.send(text_data=json.dumps(payload))

    async def _bytes(self, data):
        with contextlib.suppress(Exception):
            await self.send(bytes_data=data)
