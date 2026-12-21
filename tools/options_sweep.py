#!/usr/bin/env python3
"""Build a map for every combination of the options that shape the terrain.

    python tools/options_sweep.py [processes] [part/parts]

The options of the form and of ``zh-map create`` must give a playable map in
every combination. This tool builds 3374 maps, in three parts:

- 2376 maps: each number of players, each layout, size, ground and middle,
  with and without chokepoints, once with no extra objects and once with all
  of them.
- 704 maps for the landscape: each number of players and layout, each map
  edge, with and without a river, lakes and mountains. The seed of the
  combination takes the other options, twice.
- 294 maps by chance: ``random_options`` for each number of players, with 30
  seeds. This is what the Quick tab of the GUI makes. Then 3 seeds for each
  size that a person can give there: small, large, and the smallest and the
  largest side in cells.

A map fails when the validator has an error or a warning for it, when the
generator had to repair it, or when a player has a building that another
player does not have.

The run takes about 8 minutes on 8 processor cores. ``2/4`` builds the second
quarter of the maps: each part holds every fourth map, so the parts take the
same time. The CI runs the four parts side by side.
"""

from __future__ import annotations

import collections
import itertools
import os
import random
import sys
import time
from multiprocessing import Pool

from cnc_zh_map_maker.generator import (
    EDGES,
    GROUNDS,
    MIDDLES,
    SIZES,
    THEMES,
    TIMES,
    TREE_AMOUNTS,
    MapOptions,
    build_map,
    cell_range,
    random_options,
    spec_from_options,
    unfair_buildings,
)

BARE = dict(forests=False, rocks=False, village=False, trees="none", supplies=1, oil=0, center_tech=False)
FULL = dict(forests=True, rocks=True, village=True, trees="many", supplies=3, oil=2, center_tech=True)


def combinations() -> list[dict]:
    themes, times = sorted(THEMES), list(TIMES)
    choices: list[dict] = []
    for players in range(2, 9):
        # Corners and sides exist for 2 and 4 players only.
        layouts = ("corners", "sides", "circle") if players in (2, 4) else ("circle",)
        for layout, size, ground, middle, chokepoints in itertools.product(
            layouts, SIZES, GROUNDS, MIDDLES, (False, True)
        ):
            for extras in (BARE, FULL):
                number = len(choices)
                choices.append(dict(
                    extras, players=players, layout=layout, size=size, ground=ground, middle=middle,
                    chokepoints=chokepoints, theme=themes[number % len(themes)], time_of_day=times[number % len(times)],
                ))
    return choices


def landscapes() -> list[dict]:
    """The options for water, mountains and the map edge, with the other options by the seed."""
    themes, times = sorted(THEMES), list(TIMES)
    choices: list[dict] = []
    for players in range(2, 9):
        layouts = ("corners", "sides", "circle") if players in (2, 4) else ("circle",)
        for layout, edge, river, lakes, mountains in itertools.product(
            layouts, EDGES, (False, True), (False, True), (False, True)
        ):
            for draw in range(2):
                number = len(choices)
                pick = random.Random(number)
                choices.append(dict(
                    players=players, layout=layout, edge=edge, river=river, lakes=lakes, mountains=mountains,
                    size=pick.choice(SIZES), ground=pick.choice(list(GROUNDS)), middle=pick.choice(MIDDLES),
                    chokepoints=pick.random() < 0.3, forests=pick.random() < 0.5, rocks=pick.random() < 0.5,
                    village=pick.random() < 0.5, roads=pick.random() < 0.8, trees=pick.choice(list(TREE_AMOUNTS)),
                    supplies=pick.choice((1, 2, 3)), oil=pick.choice((0, 1, 2)), center_tech=pick.random() < 0.7,
                    theme=themes[number % len(themes)], time_of_day=times[number % len(times)], seed=1 + draw + number,
                ))
    return choices


def by_chance() -> list[dict]:
    """The maps of the Quick tab: only the number of players is given."""
    choices = [random_options(players, seed=seed).to_dict() for players in range(2, 9) for seed in range(1, 31)]
    for players in range(2, 9):
        sizes = [("small", 0), ("large", 0)] + [(None, cells) for cells in cell_range(players)]
        for size, cells in sizes:
            for seed in range(31, 34):
                choices.append(random_options(players, seed=seed, size=size, cells=cells).to_dict())
    return choices


def build(choice: dict) -> tuple[dict, list[str]]:
    """The problems of the map for one set of choices. An empty list is a pass."""
    try:
        generated = build_map(spec_from_options(MapOptions.from_dict(choice)))
    except Exception as exc:  # noqa: BLE001 - every failure is a result here
        return choice, [f"exception: {exc!r}"]
    problems = [str(issue) for issue in generated.issues]
    problems += [f"repair: {repair}" for repair in generated.repairs]
    problems += [f"not fair: {building}" for building in unfair_buildings(generated)]
    return choice, problems


def share(choices: list, text: str) -> list:
    """One part of the maps: "2/4" gives every fourth map, from the second one."""
    part, parts = (int(value) for value in text.split("/"))
    if not 1 <= part <= parts:
        raise ValueError(f"{text}: the part must be from 1 to {parts}")
    return choices[part - 1::parts]


def main() -> int:
    arguments = sys.argv[1:]
    shares = [argument for argument in arguments if "/" in argument]
    counts = [argument for argument in arguments if "/" not in argument]
    processes = int(counts[0]) if counts else max(1, os.cpu_count() or 1)
    parts = (combinations(), landscapes(), by_chance())
    print("Maps: " + ", ".join(
        f"{len(part)} {name}" for part, name in zip(parts, ("for the options", "for the landscape", "by chance"))
    ), flush=True)
    choices = [choice for part in parts for choice in part]
    if shares:
        choices = share(choices, shares[0])
        print(f"Part {shares[0]}: {len(choices)} maps", flush=True)
    started = time.time()
    failed: list[tuple[dict, list[str]]] = []
    with Pool(processes) as pool:
        for done, (choice, problems) in enumerate(pool.imap_unordered(build, choices, chunksize=4), 1):
            if problems:
                failed.append((choice, problems))
            if done % 200 == 0:
                print(f"{done} of {len(choices)} maps, {time.time() - started:.0f} s", flush=True)

    kinds = collections.Counter(problem.split(":")[0] for _, problems in failed for problem in problems)
    for choice, problems in failed[:20]:
        print(f"FAIL {choice}")
        for problem in problems[:4]:
            print(f"     {problem}")
    print(
        f"{len(choices) - len(failed)} of {len(choices)} combinations give a valid and fair map "
        f"with no warning and no repair ({time.time() - started:.0f} s)."
    )
    if failed:
        print(f"Problems by kind: {dict(kinds)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
