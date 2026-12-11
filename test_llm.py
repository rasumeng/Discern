"""The model interface: provider selection and the cloud adapter. Never calls a real model."""

import io
import json
import unittest
import urllib.error
from unittest import mock

import discern_server
import llm
from conversation import answer_question, cited_answer
from llm import (
    InvalidModelResponseError,
    ModelUnavailableError,
    OllamaGenerator,
    OpenAICompatibleGenerator,
    make_generator,
)
from retrieval.models import Verse
from safety import CLASSIFIER_SCHEMA, ModelCrisisClassifier

RUTH = [Verse(1, 8, "Ruth", "RUT", 1, 16, "Ruth said, \"Don't urge me to leave you\"", "WEBP")]

CLOUD = {"DISCERN_PROVIDER": "openai", "DISCERN_CLOUD_API_KEY": "sk-test-secret", "DISCERN_MODEL": "cloud-model"}


class FakeGenerator:
    """Stands in for any provider: records prompts, returns a fixed reply."""

    model = "fake-model"

    def __init__(self, reply):
        self.reply, self.prompts = reply, []

    def __call__(self, prompt, on_text=None):
        self.prompts.append(prompt)
        if on_text:
            on_text(json.dumps(self.reply))
        return self.reply


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def env(**values):
    return mock.patch.dict("os.environ", values, clear=True)


class ProviderSelectionTests(unittest.TestCase):
    def test_default_is_local_ollama_with_default_model(self):
        with env():
            generator = make_generator()
        self.assertIsInstance(generator, OllamaGenerator)
        self.assertEqual(generator.model, llm.DEFAULT_MODEL)
        self.assertEqual(generator.endpoint, llm.DEFAULT_ENDPOINT)

    def test_explicit_model_wins_over_setting(self):
        with env(DISCERN_MODEL="from-env"):
            self.assertEqual(make_generator().model, "from-env")
            self.assertEqual(make_generator("from-flag").model, "from-flag")

    def test_options_reach_ollama(self):
        with env():
            generator = make_generator(schema=CLASSIFIER_SCHEMA, num_predict=20, temperature=0.0)
        self.assertIs(generator.schema, CLASSIFIER_SCHEMA)
        self.assertEqual(generator.options["num_predict"], 20)

    def test_cloud_provider_by_setting(self):
        with env(**CLOUD):
            generator = make_generator(num_predict=20)
        self.assertIsInstance(generator, OpenAICompatibleGenerator)
        self.assertEqual(generator.model, "cloud-model")
        self.assertEqual(generator.base_url, llm.DEFAULT_CLOUD_BASE_URL)
        self.assertNotIn("sk-test-secret", repr(generator))

    def test_cloud_needs_key_and_model(self):
        with env(DISCERN_PROVIDER="openai", DISCERN_MODEL="m"), self.assertRaisesRegex(ValueError, "API_KEY"):
            make_generator()
        with env(DISCERN_PROVIDER="openai", DISCERN_CLOUD_API_KEY="k"), self.assertRaisesRegex(ValueError, "DISCERN_MODEL"):
            make_generator()

    def test_unknown_provider_is_rejected(self):
        with env(DISCERN_PROVIDER="mystery"), self.assertRaisesRegex(ValueError, "DISCERN_PROVIDER"):
            make_generator()

    def test_cloud_url_must_be_https_unless_local(self):
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            OpenAICompatibleGenerator("m", api_key="k", base_url="http://example.com/v1")
        OpenAICompatibleGenerator("m", api_key="k", base_url="http://localhost:1234/v1")


class CloudAdapterTests(unittest.TestCase):
    def setUp(self):
        self.generator = OpenAICompatibleGenerator("cloud-model", api_key="sk-test-secret", schema=CLASSIFIER_SCHEMA,
                                                   num_predict=20, temperature=0.0)

    def call(self, body, **kwargs):
        with mock.patch("llm.urllib.request.urlopen", return_value=FakeResponse(body)) as urlopen:
            result = self.generator("Sort this message", **kwargs)
        return result, urlopen.call_args[0][0]

    def test_request_and_reply(self):
        body = json.dumps({"choices": [{"message": {"content": '{"category": "none"}'}}]}).encode()
        result, request = self.call(body)
        self.assertEqual(result, {"category": "none"})
        self.assertEqual(request.full_url, "https://api.openai.com/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer sk-test-secret")
        payload = json.loads(request.data)
        self.assertEqual(payload["response_format"]["json_schema"]["schema"], CLASSIFIER_SCHEMA)
        self.assertEqual(payload["max_completion_tokens"], 20)
        self.assertFalse(payload["stream"])
        self.assertEqual(payload["messages"][-1], {"role": "user", "content": "Sort this message"})

    def test_streaming(self):
        chunks = ['{"answer": "Hel', 'lo"}']
        body = "".join(f"data: {json.dumps({'choices': [{'delta': {'content': c}}]})}\n\n" for c in chunks)
        seen = []
        result, request = self.call((body + "data: [DONE]\n\n").encode(), on_text=seen.append)
        self.assertEqual(result, {"answer": "Hello"})
        self.assertEqual(seen, ['{"answer": "Hel', '{"answer": "Hello"}'])
        self.assertTrue(json.loads(request.data)["stream"])

    def test_non_json_reply(self):
        body = json.dumps({"choices": [{"message": {"content": "Sure! Here you go"}}]}).encode()
        with self.assertRaises(InvalidModelResponseError):
            self.call(body)

    def test_http_error_hides_key(self):
        error = urllib.error.HTTPError("u", 401, "Unauthorized", {}, io.BytesIO(b"bad key sk-test-secret"))
        with mock.patch("llm.urllib.request.urlopen", side_effect=error):
            with self.assertRaises(ModelUnavailableError) as caught:
                self.generator("x")
        self.assertIn("401", str(caught.exception))
        self.assertNotIn("sk-test-secret", str(caught.exception))


class CallersUseTheInterfaceTests(unittest.TestCase):
    def test_crisis_classifier_uses_configured_provider(self):
        with env(**CLOUD):
            classifier = ModelCrisisClassifier()
        self.assertIsInstance(classifier._generate, OpenAICompatibleGenerator)
        self.assertIs(classifier._generate.schema, CLASSIFIER_SCHEMA)
        self.assertEqual(classifier.model, "cloud-model")

    def test_crisis_classifier_with_fake_generator(self):
        fake = FakeGenerator({"category": "none"})
        self.assertEqual(ModelCrisisClassifier(generator=fake)("What does Ruth 1 mean?"), "none")
        self.assertIn("What does Ruth 1 mean?", fake.prompts[0])

    def test_answer_question_builds_generators_through_make_generator(self):
        fakes = {"category": FakeGenerator({"category": "chat"}), "answer": FakeGenerator({"answer": "Hi there!"})}

        def fake_make(model=None, *, schema=llm.DEFAULT_SCHEMA, **_):
            return fakes["category" if "category" in schema["properties"] else "answer"]

        with mock.patch("llm.make_generator", side_effect=fake_make), \
                mock.patch("conversation.make_generator", side_effect=fake_make):
            result = answer_question("hey")
        self.assertEqual(result.answer, "Hi there!")
        self.assertEqual(result.model, "chat:fake-model")

    def test_cited_answer_uses_configured_generator(self):
        fake = FakeGenerator({"answer": "Ruth stays with Naomi. [E1]", "citations": ["E1"]})
        with mock.patch("conversation.make_generator", return_value=fake):
            result = cited_answer("q", [RUTH], lambda evidence: "prompt", model=None, generator=None,
                                  emit=lambda e: None, stream=False)
        self.assertEqual(result.model, "fake-model")
        self.assertEqual(result.citations[0].reference, RUTH[0].reference)

    def test_provider_errors_map_to_server_replies(self):
        garbled = FakeGenerator({"answer": "No markers", "citations": ["E9"]})
        run = lambda: cited_answer("q", [RUTH], lambda e: "p", model=None, generator=garbled,
                                   emit=lambda e: None, stream=False)
        self.assertEqual(discern_server._reply(run)[0], 502)

        def not_json():  # what a provider raises when its reply isn't JSON
            raise InvalidModelResponseError("Model did not return valid JSON")
        self.assertEqual(discern_server._reply(not_json)[0], 502)

        def down():
            raise ModelUnavailableError("down")
        with env(**CLOUD):
            status, payload = discern_server._reply(down)
        self.assertEqual(status, 503)
        self.assertNotIn("Ollama", payload["message"])


if __name__ == "__main__":
    unittest.main()
