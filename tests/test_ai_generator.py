"""The description-to-spec step. A stub stands in for the Anthropic API."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from cnc_zh_map_maker import ai_generator
from cnc_zh_map_maker.ai_generator import (
    DEFAULT_MODEL,
    MAX_DESCRIPTION_CHARS,
    SPEC_SCHEMA,
    SYSTEM_PROMPT,
    MapGenerationError,
    generate,
    generate_map_offline,
    spec_from_description,
)
from cnc_zh_map_maker.generator import FEATURE_TYPES, THEMES, MapSpec, build_map

ANSWER = {
    "name": "Frozen Pass",
    "players": 4,
    "size": "medium",
    "theme": "snow",
    "time_of_day": "evening",
    "layout": "corners",
    "roughness": 0.5,
    "trees": 0.3,
    "supplies_per_player": 2,
    "oil_per_player": 1,
    "center_tech": True,
    "edge": "mountains",
    "roads": True,
    "features": [
        {
            "type": "ridge", "x": 0.5, "y": 0.35, "x2": 0.5, "y2": 0.0, "radius": 0, "height": 20,
            "width": 0.03, "density": 0, "count": 1, "kind": "TechOilDerrick", "ramps": 1, "rugged": 0,
        },
        {
            "type": "plateau", "x": 0.5, "y": 0.5, "x2": 0, "y2": 0, "radius": 0.12, "height": 16,
            "width": 0.02, "density": 0, "count": 1, "kind": "TechOilDerrick", "ramps": 4, "rugged": 0.5,
        },
    ],
}


class StubClient:
    """Answers like ``anthropic.Anthropic().beta.messages.create``."""

    def __init__(self, text: str = "", stop_reason: str = "end_turn", error: Exception | None = None):
        self.text, self.stop_reason, self.error = text, stop_reason, error
        self.requests: list[dict] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **request):
        self.requests.append(request)
        if self.error:
            raise self.error
        content = [SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=self.text)]
        return SimpleNamespace(stop_reason=self.stop_reason, content=content)


@pytest.fixture(autouse=True)
def _needs_the_sdk():
    pytest.importorskip("anthropic")


def test_answer_of_the_model_becomes_a_map_that_plays():
    client = StubClient(json.dumps(ANSWER))
    spec = spec_from_description("a frozen pass for four players", client=client)
    assert (spec.name, spec.players, spec.theme, spec.time_of_day) == ("Frozen Pass", 4, "snow", "evening")
    assert [feature.type for feature in spec.features] == ["ridge", "plateau"]
    generated = build_map(spec)
    assert not generated.issues and not generated.repairs
    assert generated.map_file.num_start_positions == 4


def test_request_asks_for_the_schema():
    client = StubClient(json.dumps(ANSWER))
    spec_from_description("  a frozen pass  ", client=client)
    (request,) = client.requests
    assert request["model"] == DEFAULT_MODEL
    assert request["system"] == SYSTEM_PROMPT
    assert request["messages"] == [{"role": "user", "content": "a frozen pass"}]
    assert request["output_config"]["format"] == {"type": "json_schema", "schema": SPEC_SCHEMA}
    # A request that the model declines runs again on the model Anthropic recommends.
    assert request["fallbacks"] == "default" and request["betas"]


def _objects(schema: dict):
    if schema.get("type") == "object":
        yield schema
        for child in schema["properties"].values():
            yield from _objects(child)
    elif schema.get("type") == "array":
        yield from _objects(schema["items"])


def test_schema_follows_the_rules_for_structured_output():
    for schema in _objects(SPEC_SCHEMA):
        assert schema["additionalProperties"] is False
        assert sorted(schema["required"]) == sorted(schema["properties"])


def test_schema_and_spec_reader_agree():
    """Every value the schema allows is a value the generator accepts as it is."""
    properties = SPEC_SCHEMA["properties"]
    assert set(properties["theme"]["enum"]) == set(THEMES)
    assert set(properties["features"]["items"]["properties"]["type"]["enum"]) == set(FEATURE_TYPES)
    for players in properties["players"]["enum"]:
        for size in properties["size"]["enum"]:
            spec = MapSpec.from_dict({**ANSWER, "players": players, "size": size})
            assert spec.players == players and spec.size and not spec.notes
    spec = MapSpec.from_dict(ANSWER)
    assert set(vars(spec.features[0])) >= set(SPEC_SCHEMA["properties"]["features"]["items"]["properties"])


def test_prompt_names_every_choice():
    for word in (*THEMES, *FEATURE_TYPES):
        assert word in SYSTEM_PROMPT
    assert "- 2 players, corners: (0.20, 0.20)" in SYSTEM_PROMPT


@pytest.mark.parametrize(
    "client, message",
    [
        (StubClient("", stop_reason="refusal"), "declined"),
        (StubClient('{"name": "Cut', stop_reason="max_tokens"), "cut off"),
        (StubClient("Here is your map!"), "did not answer with a map spec"),
        (StubClient("[1, 2, 3]"), "did not answer with a map spec"),
    ],
    ids=["refusal", "cut off", "not JSON", "not an object"],
)
def test_bad_answers_give_a_clear_error(client, message):
    with pytest.raises(MapGenerationError, match=message):
        spec_from_description("a map", client=client)


def test_bad_descriptions_do_not_reach_the_api():
    client = StubClient(json.dumps(ANSWER))
    with pytest.raises(MapGenerationError, match="empty"):
        spec_from_description("   ", client=client)
    with pytest.raises(MapGenerationError, match="characters"):
        spec_from_description("x" * (MAX_DESCRIPTION_CHARS + 1), client=client)
    assert not client.requests


def test_api_errors_give_a_clear_error():
    import anthropic

    try:                                    # the HTTP library of the SDK
        import httpx2 as http
    except ImportError:
        import httpx as http

    request = http.Request("POST", "https://api.anthropic.com/v1/messages")

    def status_error(kind, code):
        return kind("failed", response=http.Response(code, request=request), body=None)

    cases = [
        (status_error(anthropic.AuthenticationError, 401), "API key is not valid"),
        (status_error(anthropic.RateLimitError, 429), "rate limit"),
        (status_error(anthropic.NotFoundError, 404), "does not exist"),
        (status_error(anthropic.InternalServerError, 500), "error 500"),
        (anthropic.APIConnectionError(request=request), "No connection"),
    ]
    for error, message in cases:
        with pytest.raises(MapGenerationError, match=message):
            spec_from_description("a map", client=StubClient(error=error))


def test_an_error_has_a_code_for_a_window_in_another_language():
    with pytest.raises(MapGenerationError) as caught:
        spec_from_description("   ", client=StubClient(json.dumps(ANSWER)))
    assert (caught.value.code, caught.value.values) == ("description-empty", {})

    with pytest.raises(MapGenerationError) as caught:
        spec_from_description("x" * (MAX_DESCRIPTION_CHARS + 1), client=StubClient(json.dumps(ANSWER)))
    assert caught.value.code == "description-long"
    assert caught.value.values == {"count": MAX_DESCRIPTION_CHARS + 1, "limit": MAX_DESCRIPTION_CHARS}
    assert str(caught.value) == f"The description has {MAX_DESCRIPTION_CHARS + 1} characters. Use {MAX_DESCRIPTION_CHARS} or fewer."

    with pytest.raises(MapGenerationError) as caught:
        spec_from_description("a map", client=StubClient("", stop_reason="refusal"))
    assert caught.value.code == "model-refused"

    # A code with no text, and values that do not fit a text, do not raise.
    assert str(MapGenerationError("something new")) == "something new"
    assert str(MapGenerationError("api-model-unknown")) == "The model {model} does not exist."


def test_without_a_key_the_keywords_are_used(monkeypatch):
    def no_api(*args, **kwargs):
        raise AssertionError("the API must not be used without a key")

    monkeypatch.setattr(ai_generator, "spec_from_description", no_api)
    generated = generate("3 player snow map with hills")
    assert generated.spec.players == 3 and generated.spec.theme == "snow"
    map_file, name = generate_map_offline("2p desert plateau")
    assert map_file.num_start_positions == 2 and name


def test_with_a_key_the_model_is_asked(monkeypatch):
    asked = []

    def fake(description, api_key, model):
        asked.append((description, api_key, model))
        return MapSpec.from_dict(ANSWER)

    monkeypatch.setattr(ai_generator, "spec_from_description", fake)
    generated = generate("a frozen pass", api_key="test-key", model="some-model")
    assert asked == [("a frozen pass", "test-key", "some-model")]
    assert generated.spec.name == "Frozen Pass"
