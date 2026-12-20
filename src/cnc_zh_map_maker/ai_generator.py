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


class MapGenerationError(RuntimeError):
    """The description could not be turned into a map spec."""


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
    },
    "required": [
        "type", "x", "y", "radius", "height", "x2", "y2",
        "width", "density", "count", "kind", "ramps",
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
        "features": {"type": "array", "items": _FEATURE_SCHEMA},
    },
    "required": [
        "name", "players", "size", "theme", "time_of_day", "layout", "roughness",
        "trees", "supplies_per_player", "oil_per_player", "center_tech", "features",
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
paths the computer player uses to attack, paints the textures, and repairs the terrain \
if units cannot reach a base. So you do not place bases or supplies. Your job is the \
character of the map: its size, theme, mood and the terrain features that make it \
interesting to play.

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
- features: 0 to 12 features, see below.

Feature types. Every feature has all fields; use 0 or the first allowed value for a \
field that the type does not use.
- hill: x, y, radius (0.05 to 0.3), height (4 to 30). Units can drive over a hill.
- valley: x, y, radius, height (the depth, 2 to 10).
- plateau: x, y, radius (0.08 to 0.2), height (12 to 30), ramps (the number of ways up). \
The edge is a cliff, so the ramps are the only ways up. A plateau in the middle gets \
one ramp towards each base when ramps equals players.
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
out of a circle of about 0.12 around a base. Follow the description first; fill in the \
rest with these ideas.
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
        raise MapGenerationError("The description is empty.")
    if len(description) > MAX_DESCRIPTION_CHARS:
        raise MapGenerationError(
            f"The description has {len(description)} characters. Use {MAX_DESCRIPTION_CHARS} or fewer."
        )
    try:
        import anthropic
    except ImportError as exc:
        raise MapGenerationError(
            "The anthropic package is not installed. Install it with: pip install anthropic"
        ) from exc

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
        raise MapGenerationError(
            "The anthropic package is too old. Update it with: pip install -U anthropic"
        ) from exc
    except anthropic.AuthenticationError as exc:
        raise MapGenerationError("The API key is not valid.") from exc
    except anthropic.PermissionDeniedError as exc:
        raise MapGenerationError(f"The API key cannot use the model {model}.") from exc
    except anthropic.NotFoundError as exc:
        raise MapGenerationError(f"The model {model} does not exist.") from exc
    except anthropic.RateLimitError as exc:
        raise MapGenerationError("The API rate limit is reached. Try again in a minute.") from exc
    except anthropic.APIStatusError as exc:
        raise MapGenerationError(f"The API returned error {exc.status_code}: {exc.message}") from exc
    except anthropic.APIConnectionError as exc:
        raise MapGenerationError("No connection to the Anthropic API. Check the network.") from exc

    if response.stop_reason == "refusal":
        raise MapGenerationError("The model declined this description. Describe the map in other words.")
    if response.stop_reason == "max_tokens":
        raise MapGenerationError("The answer of the model was cut off. Use a shorter description.")
    text = next((block.text for block in response.content if block.type == "text"), "")
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise MapGenerationError("The model did not answer with a map spec.") from exc
    if not isinstance(data, dict):
        raise MapGenerationError("The model did not answer with a map spec.")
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
