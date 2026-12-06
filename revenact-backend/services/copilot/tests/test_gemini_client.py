"""Unit tier: get_completion's Gemini branch (Vertex AI). The SDK is mocked
at its boundary (`google.genai.Client`) — no real, paid, live call is made
here — so these tests pin our own routing, translation and audit logic."""

from unittest.mock import MagicMock, patch

from django.test import TestCase, override_settings

from services.copilot import anthropic_client
from services.copilot.anthropic_client import (
    CopilotNotConfigured,
    CopilotRequestFailed,
    get_completion,
)
from services.copilot.models import ModelCall

TIERS = {
    "lite": {
        "model": "lite-model",
        "location": "asia-south1",
        "thinking_level": "MINIMAL",
        "thinking_headroom": 512,
    },
    "flash": {
        "model": "flash-model",
        "location": "asia-south1",
        "thinking_level": "MINIMAL",
        "thinking_headroom": 2048,
    },
    "pro": {
        "model": "pro-model",
        "location": "global",
        "thinking_level": "",
        "thinking_headroom": 8192,
    },
}
PURPOSE_TIERS = {"classification": "lite", "brief": "pro"}


def _fake_response(text="A real reply.", prompt=12, candidates=30, thoughts=100):
    usage = MagicMock(
        prompt_token_count=prompt, candidates_token_count=candidates, thoughts_token_count=thoughts
    )
    return MagicMock(text=text, usage_metadata=usage)


def _client(response=None, error=None):
    client = MagicMock()
    if error is not None:
        client.models.generate_content.side_effect = error
    else:
        client.models.generate_content.return_value = response or _fake_response()
    return client


@override_settings(
    COPILOT_LLM_PROVIDER="gemini",
    GOOGLE_CLOUD_PROJECT="revenact-test",
    GEMINI_TIERS=TIERS,
    GEMINI_PURPOSE_TIERS=PURPOSE_TIERS,
)
class GeminiProviderTests(TestCase):
    def setUp(self):
        anthropic_client._gemini_client.cache_clear()

    def _call(self, mock_client_cls, purpose="copilot", **kwargs):
        return get_completion(
            system="You are Copilot.",
            messages=[
                {"role": "user", "content": "Hi"},
                {"role": "assistant", "content": "Hello."},
                {"role": "user", "content": "How is Zoom?"},
            ],
            purpose=purpose,
            **kwargs,
        )

    @patch("google.genai.Client")
    def test_translates_messages_and_system_prompt(self, mock_cls):
        client = mock_cls.return_value = _client()

        reply = self._call(mock_cls)

        self.assertEqual(reply, "A real reply.")
        kwargs = client.models.generate_content.call_args.kwargs
        roles = [content.role for content in kwargs["contents"]]
        self.assertEqual(roles, ["user", "model", "user"])
        self.assertEqual(kwargs["contents"][2].parts[0].text, "How is Zoom?")
        self.assertEqual(kwargs["config"].system_instruction, "You are Copilot.")

    @patch("google.genai.Client")
    def test_unknown_purpose_uses_the_flash_tier(self, mock_cls):
        client = mock_cls.return_value = _client()

        self._call(mock_cls, purpose="copilot", max_tokens=1000)

        mock_cls.assert_called_once_with(
            vertexai=True, project="revenact-test", location="asia-south1"
        )
        kwargs = client.models.generate_content.call_args.kwargs
        self.assertEqual(kwargs["model"], "flash-model")
        # Thinking tokens share the output budget, so the caller's answer
        # budget gets the tier's thinking headroom on top.
        self.assertEqual(kwargs["config"].max_output_tokens, 1000 + 2048)
        self.assertEqual(kwargs["config"].thinking_config.thinking_level, "MINIMAL")

    @patch("google.genai.Client")
    def test_background_purpose_uses_the_lite_tier(self, mock_cls):
        client = mock_cls.return_value = _client()

        self._call(mock_cls, purpose="classification")

        self.assertEqual(client.models.generate_content.call_args.kwargs["model"], "lite-model")

    @patch("google.genai.Client")
    def test_precomputed_purpose_uses_pro_on_the_global_endpoint(self, mock_cls):
        client = mock_cls.return_value = _client()

        self._call(mock_cls, purpose="brief")

        mock_cls.assert_called_once_with(vertexai=True, project="revenact-test", location="global")
        kwargs = client.models.generate_content.call_args.kwargs
        self.assertEqual(kwargs["model"], "pro-model")
        self.assertIsNone(kwargs["config"].thinking_config)

    @override_settings(GEMINI_TIERS={**TIERS, "lite": {**TIERS["lite"], "model": "other-lite"}})
    @patch("google.genai.Client")
    def test_tier_models_come_from_settings(self, mock_cls):
        client = mock_cls.return_value = _client()

        self._call(mock_cls, purpose="classification")

        self.assertEqual(client.models.generate_content.call_args.kwargs["model"], "other-lite")

    @patch("google.genai.Client")
    def test_one_client_per_location(self, mock_cls):
        mock_cls.return_value = _client()

        self._call(mock_cls, purpose="copilot")
        self._call(mock_cls, purpose="classification")
        self._call(mock_cls, purpose="brief")

        locations = [call.kwargs["location"] for call in mock_cls.call_args_list]
        self.assertEqual(locations, ["asia-south1", "global"])

    @patch("google.genai.Client")
    def test_a_response_schema_makes_gemini_answer_json_in_that_shape(self, mock_cls):
        client = mock_cls.return_value = _client()
        schema = {"type": "object", "properties": {"a": {"type": "integer"}}, "required": ["a"]}
        self._call(mock_cls, response_schema=schema)
        config = client.models.generate_content.call_args.kwargs["config"]
        self.assertEqual(config.response_mime_type, "application/json")
        self.assertEqual(config.response_json_schema, schema)

    @patch("google.genai.Client")
    def test_without_a_schema_the_answer_is_free_text(self, mock_cls):
        client = mock_cls.return_value = _client()
        self._call(mock_cls)
        config = client.models.generate_content.call_args.kwargs["config"]
        self.assertIsNone(config.response_mime_type)
        self.assertIsNone(config.response_json_schema)

    @patch("google.genai.Client")
    def test_usage_is_audited_with_thinking_counted_as_output(self, mock_cls):
        mock_cls.return_value = _client(_fake_response(prompt=12, candidates=30, thoughts=100))

        self._call(mock_cls, purpose="classification")

        call = ModelCall.objects.get()
        self.assertEqual(call.provider, "gemini")
        self.assertEqual(call.model, "lite-model")
        self.assertEqual(call.outcome, ModelCall.Outcome.OK)
        self.assertEqual(call.input_tokens, 12)
        self.assertEqual(call.output_tokens, 130)

    @patch("google.genai.Client")
    def test_an_empty_reply_is_an_empty_string(self, mock_cls):
        mock_cls.return_value = _client(_fake_response(text=None, thoughts=None))

        self.assertEqual(self._call(mock_cls), "")

    @patch("google.genai.Client")
    def test_an_sdk_failure_becomes_copilot_request_failed(self, mock_cls):
        mock_cls.return_value = _client(error=RuntimeError("quota exceeded"))

        with self.assertRaises(CopilotRequestFailed):
            self._call(mock_cls)

        call = ModelCall.objects.get()
        self.assertEqual(call.outcome, ModelCall.Outcome.FAILED)
        self.assertIn("quota exceeded", call.error)

    @override_settings(GOOGLE_CLOUD_PROJECT="")
    def test_no_project_raises_copilot_not_configured(self):
        with self.assertRaises(CopilotNotConfigured):
            get_completion(system="You are Copilot.", messages=[{"role": "user", "content": "Hi"}])


@override_settings(
    COPILOT_LLM_PROVIDER="gemini",
    GOOGLE_CLOUD_PROJECT="revenact-test",
    GEMINI_TIERS=TIERS,
    GEMINI_PURPOSE_TIERS=PURPOSE_TIERS,
    GEMINI_IMPATIENT_SECONDS={"a2a": 8.0},
    GEMINI_IMPATIENT_LOCATION="global",
)
class ImpatientRoundTests(TestCase):
    """A round Google keeps queued is asked again instead of waited for."""

    def setUp(self):
        anthropic_client._gemini_client.cache_clear()

    def _clients(self, mock_client_cls, here, elsewhere):
        by_location = {"asia-south1": here, "global": elsewhere}
        mock_client_cls.side_effect = lambda **kwargs: by_location[kwargs["location"]]

    def _ask(self, purpose="a2a"):
        return get_completion(
            system="You are Alfred.",
            messages=[{"role": "user", "content": "What needs me?"}],
            purpose=purpose,
        )

    @patch("google.genai.Client")
    def test_a_quick_round_is_asked_once_with_the_limit(self, mock_client_cls):
        here, elsewhere = _client(), _client()
        self._clients(mock_client_cls, here, elsewhere)
        self.assertEqual(self._ask(), "A real reply.")
        config = here.models.generate_content.call_args.kwargs["config"]
        self.assertEqual(config.http_options.timeout, 8000)
        elsewhere.models.generate_content.assert_not_called()

    @patch("google.genai.Client")
    def test_a_stuck_round_is_asked_again_elsewhere(self, mock_client_cls):
        import httpx

        here, elsewhere = _client(error=httpx.ReadTimeout("slow")), _client()
        self._clients(mock_client_cls, here, elsewhere)
        self.assertEqual(self._ask(), "A real reply.")
        self.assertEqual(here.models.generate_content.call_count, 1)
        self.assertEqual(elsewhere.models.generate_content.call_count, 1)
        self.assertEqual(ModelCall.objects.latest("id").outcome, "ok")

    @patch("google.genai.Client")
    def test_stuck_everywhere_it_waits_as_long_as_it_takes(self, mock_client_cls):
        import httpx

        here = MagicMock()
        here.models.generate_content.side_effect = [httpx.ReadTimeout("slow"), _fake_response()]
        elsewhere = _client(error=httpx.ReadTimeout("slow"))
        self._clients(mock_client_cls, here, elsewhere)
        self.assertEqual(self._ask(), "A real reply.")
        last = here.models.generate_content.call_args.kwargs["config"]
        self.assertIsNone(last.http_options)

    @patch("google.genai.Client")
    @override_settings(
        GEMINI_IMPATIENT_SECONDS={"agent_diagnose_search": 8.0},
        GEMINI_BUDGET_SECONDS={"agent_diagnose_search": 12.0},
    )
    def test_work_that_can_be_done_without_is_given_up_on(self, mock_client_cls):
        import httpx

        here = _client(error=httpx.ReadTimeout("slow"))
        elsewhere = _client(error=httpx.ReadTimeout("slow"))
        self._clients(mock_client_cls, here, elsewhere)
        with self.assertRaises(CopilotRequestFailed):
            self._ask(purpose="agent_diagnose_search")
        # Once here, once elsewhere, and never the wait without a limit.
        self.assertEqual(here.models.generate_content.call_count, 1)
        self.assertEqual(elsewhere.models.generate_content.call_count, 1)

    @patch("google.genai.Client")
    @override_settings(
        GEMINI_IMPATIENT_SECONDS={"agent_diagnose_search": 8.0},
        GEMINI_BUDGET_SECONDS={"agent_diagnose_search": 12.0},
    )
    def test_its_attempts_share_one_budget(self, mock_client_cls):
        import httpx

        now = [0.0]

        def stuck_until(seconds):
            def stuck(**_):
                now[0] = seconds
                raise httpx.ReadTimeout("slow")

            return stuck

        here, elsewhere = MagicMock(), _client()
        here.models.generate_content.side_effect = stuck_until(9.0)
        self._clients(mock_client_cls, here, elsewhere)
        with patch.object(anthropic_client.time, "monotonic", lambda: now[0]):
            self.assertEqual(self._ask(purpose="agent_diagnose_search"), "A real reply.")
            # Nine of its twelve seconds went here: elsewhere gets the three left.
            config = elsewhere.models.generate_content.call_args.kwargs["config"]
            self.assertEqual(config.http_options.timeout, 3000)
            # With under a second left nothing more is asked.
            now[0] = 0.0
            elsewhere.models.generate_content.reset_mock()
            here.models.generate_content.side_effect = stuck_until(11.5)
            with self.assertRaises(CopilotRequestFailed):
                self._ask(purpose="agent_diagnose_search")
            elsewhere.models.generate_content.assert_not_called()

    @patch("google.genai.Client")
    def test_other_purposes_wait_as_before(self, mock_client_cls):
        here, elsewhere = _client(), _client()
        self._clients(mock_client_cls, here, elsewhere)
        self._ask(purpose="copilot")
        config = here.models.generate_content.call_args.kwargs["config"]
        self.assertIsNone(config.http_options)

    @patch("google.genai.Client")
    def test_a_real_failure_is_not_asked_again(self, mock_client_cls):
        here, elsewhere = _client(error=RuntimeError("denied")), _client()
        self._clients(mock_client_cls, here, elsewhere)
        with self.assertRaises(CopilotRequestFailed):
            self._ask()
        elsewhere.models.generate_content.assert_not_called()

    @patch("google.genai.Client")
    def test_googles_own_deadline_answer_counts_as_stuck(self, mock_client_cls):
        from google.genai import errors

        late = errors.ServerError(504, {"error": {"message": "Deadline expired", "status": "X"}})
        here, elsewhere = _client(error=late), _client()
        self._clients(mock_client_cls, here, elsewhere)
        self.assertEqual(self._ask(), "A real reply.")
        self.assertEqual(elsewhere.models.generate_content.call_count, 1)

    @patch("google.genai.Client")
    def test_another_answer_from_google_is_a_real_failure(self, mock_client_cls):
        from google.genai import errors

        denied = errors.ClientError(403, {"error": {"message": "No access", "status": "X"}})
        here, elsewhere = _client(error=denied), _client()
        self._clients(mock_client_cls, here, elsewhere)
        with self.assertRaises(CopilotRequestFailed):
            self._ask()
        elsewhere.models.generate_content.assert_not_called()


class ImpatientDefaultsTests(TestCase):
    def test_the_guided_steps_a_person_waits_on_are_impatient(self):
        from django.conf import settings

        from services.agents import diagnose_search, diagnosis

        waits = settings.GEMINI_IMPATIENT_SECONDS
        for purpose in (diagnosis.DIAGNOSE, diagnosis.COMPOSE, diagnose_search.SEARCH, "a2a"):
            self.assertGreaterEqual(waits[purpose], 8, purpose)


@override_settings(
    COPILOT_LLM_PROVIDER="gemini",
    GOOGLE_CLOUD_PROJECT="revenact-test",
    GEMINI_TIERS=TIERS,
    GEMINI_PURPOSE_TIERS=PURPOSE_TIERS,
    GEMINI_IMPATIENT_SECONDS={},
)
class GroundingTests(TestCase):
    """A call asked to search the web says what its answer rests on."""

    def setUp(self):
        anthropic_client._gemini_client.cache_clear()

    def _response(self):
        response = _fake_response(text="- Twilio grew.")
        page = MagicMock(web=MagicMock(title="twilio.com", uri="https://x.test/a"))
        support = MagicMock(
            segment=MagicMock(start_index=2, end_index=14), grounding_chunk_indices=[0, 9]
        )
        response.candidates = [
            MagicMock(
                grounding_metadata=MagicMock(grounding_chunks=[page], grounding_supports=[support])
            )
        ]
        return response

    @patch("google.genai.Client")
    def test_the_search_tool_is_sent_and_the_pages_come_back(self, mock_client_cls):
        client = _client(self._response())
        mock_client_cls.return_value = client
        grounding = []
        text = get_completion(
            system="Find news.",
            messages=[{"role": "user", "content": "Company: Twilio"}],
            purpose="news_scout",
            grounding=grounding,
        )
        self.assertEqual(text, "- Twilio grew.")
        config = client.models.generate_content.call_args.kwargs["config"]
        self.assertIsNotNone(config.tools[0].google_search)
        self.assertEqual(
            grounding,
            [
                {
                    "start": 2,
                    "end": 14,
                    "sources": [{"title": "twilio.com", "url": "https://x.test/a"}],
                }
            ],
        )

    @patch("google.genai.Client")
    def test_a_call_that_did_not_ask_searches_nothing(self, mock_client_cls):
        client = _client()
        mock_client_cls.return_value = client
        get_completion(system="Hi.", messages=[{"role": "user", "content": "Hi"}])
        self.assertIsNone(client.models.generate_content.call_args.kwargs["config"].tools)
