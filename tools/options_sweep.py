#!/usr/bin/env python3
"""Build a map for every combination of the options that shape the terrain.

    python tools/options_sweep.py [processes]

The options of the form and of ``zh-map create`` must give a playable map in
every combination. This tool builds 1584 maps: each number of players, each
layout, size, ground and middle, with and without chokepoints, once with no
extra objects and once with all of them. A map fails when the validator has
an error or a warning for it, when the generator had to repair it, or when a
player has a building that another player does not have.

The run takes about 2 minutes on 8 processor cores.
"""

from __future__ import annotations

import collections
import itertools
import os
import sys
import time
from multiprocessing import Pool

from cnc_zh_map_maker.generator import (
    GROUNDS,
    MIDDLES,
    SIZES,
    THEMES,
    TIMES,
    MapOptions,
    build_map,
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


def main() -> int:
    processes = int(sys.argv[1]) if len(sys.argv) > 1 else max(1, os.cpu_count() or 1)
    choices = combinations()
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
