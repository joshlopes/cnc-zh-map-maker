"""Make a map from a text description.

With an API key, Claude turns the description into a map spec: plain data
that says how many players, which theme and which terrain features. Without
a key, keywords in the description give the spec.

In both cases ``generator.build_map`` builds the map from the spec and the
engine rules in ``validate.py`` check the result. The model never writes
code or file content, so it cannot produce a map that the game rejects.
"""

from __future__ import annotations

import json

from cnc_zh_map_maker.generator import (
    EDGES,
    FEATURE_TYPES,
    LAYOUTS,
    TECH_KINDS,
    THEMES,
    TIMES,
    GeneratedMap,
    MapSpec,
    build_map,
    map_size,
    spec_from_text,
    start_positions,
)
from cnc_zh_map_maker.map_file import MapFile

DEFAULT_MODEL = "claude-opus-5-5"
MAX_DESCRIPTION_CHARS = 4000


# Why a description did not become a map spec: code -> English text. A window
# in another language shows its own text for the code (i18n: "error.<code>").
ERROR_TEXTS = {
    "description-empty": "The description is empty.",
    "description-long": "The description has {count} characters. Use {limit} or fewer.",
    "sdk-missing": "The anthropic package is not installed. Install it with: pip install anthropic",
    "sdk-old": "The anthropic package is too old. Update it with: pip install -U anthropic",
    "api-key": "The API key is not valid.",
    "api-model-denied": "The API key cannot use the model {model}.",
    "api-model-unknown": "The model {model} does not exist.",
    "api-rate": "The API rate limit is reached. Try again in a minute.",
    "api-status": "The API returned error {status}: {message}",
    "api-network": "No connection to the Anthropic API. Check the network.",
    "model-refused": "The model declined this description. Describe the map in other words.",
    "model-cut": "The answer of the model was cut off. Use a shorter description.",
    "model-answer": "The model did not answer with a map spec.",
}


class MapGenerationError(RuntimeError):
    """The description could not be turned into a map spec.

    ``code`` is a key of ``ERROR_TEXTS`` and ``values`` fill the places of
    its text. The message of the error is the English text.
    """

    def __init__(self, code: str, **values: object):
        self.code = code
        self.values = values
        text = ERROR_TEXTS.get(code, code)
        try:
            text = text.format(**values)
        except (KeyError, IndexError, ValueError):
            pass        # a text whose values do not fit shows as it is
        super().__init__(text)


_NUMBER = {"type": "number"}
_FEATURE_SCHEMA = {
    "type": "object",
    "properties": {
        "type": {"type": "string", "enum": list(FEATURE_TYPES)},
        "x": _NUMBER,
        "y": _NUMBER,
        "radius": _NUMBER,
        "height": _NUMBER,
        "x2": _NUMBER,
        "y2": _NUMBER,
        "width": _NUMBER,
        "density": _NUMBER,
        "count": {"type": "integer"},
        "kind": {"type": "string", "enum": list(TECH_KINDS)},
        "ramps": {"type": "integer"},
        "rugged": _NUMBER,
    },
    "required": [
        "type", "x", "y", "radius", "height", "x2", "y2",
        "width", "density", "count", "kind", "ramps", "rugged",
    ],
    "additionalProperties": False,
}

SPEC_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "players": {"type": "integer", "enum": [2, 3, 4, 5, 6, 7, 8]},
        "size": {"type": "string", "enum": ["small", "medium", "large"]},
        "theme": {"type": "string", "enum": sorted(THEMES)},
        "time_of_day": {"type": "string", "enum": list(TIMES)},
        "layout": {"type": "string", "enum": list(LAYOUTS)},
        "roughness": _NUMBER,
        "trees": _NUMBER,
        "supplies_per_player": {"type": "integer", "enum": [1, 2, 3]},
        "oil_per_player": {"type": "integer", "enum": [0, 1, 2]},
        "center_tech": {"type": "boolean"},
        "edge": {"type": "string", "enum": list(EDGES)},
        "roads": {"type": "boolean"},
        "features": {"type": "array", "items": _FEATURE_SCHEMA},
    },
    "required": [
        "name", "players", "size", "theme", "time_of_day", "layout", "roughness",
        "trees", "supplies_per_player", "oil_per_player", "center_tech", "edge", "roads", "features",
    ],
    "additionalProperties": False,
}


def _first_start_table() -> str:
    """Where the first base is, for each number of players and layout."""
    lines = []
    for players in range(2, 9):
        for layout in ("corners", "sides", "circle"):
            if layout != "circle" and players not in (2, 4):
                continue
            spec = MapSpec(players=players, layout=layout)
            width, height = map_size(spec)
            x, y = start_positions(spec)[0]
            lines.append(f"- {players} players, {layout}: ({x / width:.2f}, {y / height:.2f})")
    return "\n".join(lines)


SYSTEM_PROMPT = f"""\
You design skirmish maps for the strategy game Command & Conquer: Generals Zero Hour. \
The player describes a map in a sentence or two. You answer with a map spec: a JSON \
object that a map generator turns into a playable map.

The generator does the work that must be exact. It places each base with its supply \
docks, supply piles and oil derricks, keeps the ground under a base flat, adds the \
paths the computer player uses to attack, lays the roads, paints the textures, adds \
trees, rocks and sounds, and repairs the terrain if units cannot reach a base. So you \
do not place bases or supplies. Your job is the character of the map: its size, theme, \
mood and the terrain features that make it interesting to play.

Coordinates are fractions of the map. x goes from 0 (west) to 1 (east), y from 0 \
(south) to 1 (north). The middle of the map is (0.5, 0.5).

Bases sit evenly around the middle. The other bases follow from the first one by a \
turn of 360 / players degrees around the middle. The first base is at:
{_first_start_table()}
The layout "auto" means corners for 2 or 4 players and circle for the other counts.

Each feature you give is repeated for every player by the same turn around the middle. \
Give a feature once, for the part of the map near the first base, and every player gets \
the same one. A feature at the middle appears once. This keeps the map fair, so do not \
list the copies yourself.

Fields of the spec:
- name: a short name, letters, digits and spaces only.
- players: 2 to 8. Use the number in the description; without one, use 2.
- size: small, medium or large, relative to the number of players.
- theme: {", ".join(sorted(THEMES))}. The theme sets the ground textures, the trees and the rocks.
- time_of_day: {", ".join(TIMES)}.
- layout: {", ".join(LAYOUTS)}.
- roughness: 0 (flat ground) to 1 (rolling ground).
- trees: 0 (none) to 1 (many groups of trees over the whole map).
- supplies_per_player: 1 to 3 supply docks for each base. 2 is the usual value.
- oil_per_player: 0 to 2 oil derricks near each base.
- center_tech: true puts a tech building in the middle, something to fight for.
- edge: what lies around the land. {", ".join(EDGES)}. "sea" makes the map an island, \
"mountains" puts the land in a ring of mountains, "forest" puts thick woods along the edge.
- roads: true lays roads between the bases. Use false only for a wild map without roads.
- features: 0 to 12 features, see below.

Feature types. Every feature has all fields; use 0 or the first allowed value for a \
field that the type does not use.
- hill: x, y, radius (0.05 to 0.3), height (4 to 30), rugged (0 for a round hill, up to 1 \
for an irregular one). Units can drive over a hill.
- valley: x, y, radius, height (the depth, 2 to 10).
- plateau: x, y, radius (0.08 to 0.2), height (12 to 30), ramps (the number of ways up), \
rugged (0 for a round table, up to 1 for an irregular outline). The edge is a cliff, so \
the ramps are the only ways up. A plateau in the middle gets one ramp towards each base \
when ramps equals players.
- lake: x, y, radius (0.04 to 0.13), height (the depth, 6 to 10). Ground units cannot \
cross water: they go around a lake.
- river: from (x, y) to (x2, y2), with width (0.012 to 0.02) and ramps (the number of \
fords, 1 to 3). Units cross a river only at its fords. A river that ends at the edge of \
the map (a coordinate of 0 or 1) leaves the map there. Good places: between two \
neighbouring bases, or through the middle of a map for 2 players.
- mountains: a chain of mountains from (x, y) to (x2, y2), with width (0.025 to 0.04), \
height (25 to 45) and ramps (the number of passes, 1 or 2). Units cannot cross the chain, \
only its passes; a short chain has none and units go around it.
- peak: one mountain at x, y with radius (0.04 to 0.13) and height (25 to 45). Units go \
around it. A peak in the middle of the map is a group of peaks.
- ridge: a wall from (x, y) to (x2, y2), with width (0.02 to 0.06) and height (12 to 30). \
Units cannot cross it, except at the gap the generator cuts in its middle. Use ridges to \
make chokepoints, for example between two neighbouring bases.
- forest: x, y, radius, density (0 to 1). Trees are scenery: they do not stop units.
- rocks: x, y, radius, density.
- village: x, y, radius, count (1 to 12 civilian buildings that infantry can enter).
- tech: x, y, kind ({", ".join(TECH_KINDS)}).
- supply: x, y. An extra supply dock, a place to expand to.

What makes a map good to play: open ground around each base, two or three different \
ways from a base to the middle, something worth holding between the bases (high ground, \
a tech building, extra supplies), and cover or chokepoints on the way. Keep features \
out of a circle of about 0.12 around a base: the generator makes a lake or a mountain \
smaller, or leaves it out, when it is too near a base. Water, mountains, a village and \
roads make a map look like a real place. Follow the description first; fill in the rest \
with these ideas.
"""


def spec_from_description(
    description: str,
    api_key: str = "",
    model: str = DEFAULT_MODEL,
    client: object = None,
) -> MapSpec:
    """Ask Claude for a map spec.

    ``client`` is an ``anthropic.Anthropic`` object. Without it, one is made
    from ``api_key``, or from the credentials in the environment.
    """
    description = description.strip()
    if not description:
        raise MapGenerationError("description-empty")
    if len(description) > MAX_DESCRIPTION_CHARS:
        raise MapGenerationError("description-long", count=len(description), limit=MAX_DESCRIPTION_CHARS)
    try:
        import anthropic
    except ImportError as exc:
        raise MapGenerationError("sdk-missing") from exc

    if client is None:
        client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()

    try:
        # A refused request runs again on the model Anthropic recommends.
        response = client.beta.messages.create(  # type: ignore[attr-defined]
            model=model,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": description}],
            output_config={
                "effort": "medium",
                "format": {"type": "json_schema", "schema": SPEC_SCHEMA},
            },
        )
    except TypeError as exc:
        # An old SDK does not know the arguments of this request.
        raise MapGenerationError("sdk-old") from exc
    except anthropic.AuthenticationError as exc:
        raise MapGenerationError("api-key") from exc
    except anthropic.PermissionDeniedError as exc:
        raise MapGenerationError("api-model-denied", model=model) from exc
    except anthropic.NotFoundError as exc:
        raise MapGenerationError("api-model-unknown", model=model) from exc
    except anthropic.RateLimitError as exc:
        raise MapGenerationError("api-rate") from exc
    except anthropic.APIStatusError as exc:
        raise MapGenerationError("api-status", status=exc.status_code, message=exc.message) from exc
    except anthropic.APIConnectionError as exc:
        raise MapGenerationError("api-network") from exc

    if response.stop_reason == "refusal":
        raise MapGenerationError("model-refused")
    if response.stop_reason == "max_tokens":
        raise MapGenerationError("model-cut")
    text = next((block.text for block in response.content if block.type == "text"), "")
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise MapGenerationError("model-answer") from exc
    if not isinstance(data, dict):
        raise MapGenerationError("model-answer")
    return MapSpec.from_dict(data)


def generate(description: str, api_key: str = "", model: str = DEFAULT_MODEL) -> GeneratedMap:
    """Make a map from a description: with Claude if there is a key, else from keywords."""
    if api_key:
        spec = spec_from_description(description, api_key, model)
    else:
        spec = spec_from_text(description)
    return build_map(spec)


def generate_map_from_description(
    description: str,
    api_key: str,
    model: str = DEFAULT_MODEL,
) -> tuple[MapFile, str, str]:
    """Make a map with Claude. Returns (map_file, map_name, spec as JSON text)."""
    generated = build_map(spec_from_description(description, api_key, model))
    return generated.map_file, generated.name, json.dumps(generated.spec.to_dict(), indent=2)


def generate_map_offline(description: str) -> tuple[MapFile, str]:
    """Make a map from the keywords in a description. Needs no API key."""
    generated = build_map(spec_from_text(description))
    return generated.map_file, generated.name
