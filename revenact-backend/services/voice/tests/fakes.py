"""A stand-in for a Gemini Live session: it plays scripted turns and keeps
what the bridge sent it. Messages have the Live API's own attribute names."""

import contextlib
from types import SimpleNamespace as NS


def heard(text):
    return NS(server_content=NS(input_transcription=NS(text=text)))


def said(text, audio=b""):
    parts = [NS(inline_data=NS(data=audio))] if audio else []
    return NS(
        server_content=NS(
            output_transcription=NS(text=text), model_turn=NS(parts=parts) if parts else None
        )
    )


def calls(name, call_id="c1", **args):
    return NS(tool_call=NS(function_calls=[NS(id=call_id, name=name, args=args)]))


def done(tokens_in=0, tokens_out=0):
    return NS(
        server_content=NS(turn_complete=True),
        usage_metadata=NS(prompt_token_count=tokens_in, response_token_count=tokens_out),
    )


def interrupted():
    return NS(server_content=NS(interrupted=True))


class FakeLive:
    """`turns`: a list of lists of messages; one list per `receive()`."""

    def __init__(self, turns, *, fail=None):
        self.turns = list(turns)
        self.fail = fail
        self.audio, self.texts, self.tool_responses = [], [], []

    def connect(self, user):
        self.user = user

        @contextlib.asynccontextmanager
        async def session():
            if self.fail is not None:
                raise self.fail
            yield self

        return session()

    async def receive(self):
        if not self.turns:
            return
        for message in self.turns.pop(0):
            yield message

    async def send_realtime_input(self, *, audio):
        self.audio.append(audio.data)

    async def send_client_content(self, *, turns, turn_complete):
        self.texts.append(turns.parts[0].text)

    async def send_tool_response(self, *, function_responses):
        self.tool_responses.extend(function_responses)

    def answer_to(self, name):
        """The last result the bridge gave the model for tool `name`."""
        return [r.response for r in self.tool_responses if r.name == name][-1]
