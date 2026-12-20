"""Fixtures. The helpers are in tests/helpers.py."""

from __future__ import annotations

from pathlib import Path

import pytest

from cnc_zh_map_maker.map_file import MapFile

from tests.helpers import REAL_MAPS, make_builder


@pytest.fixture(params=REAL_MAPS, ids=lambda path: path.stem)
def real_map_path(request) -> Path:
    return request.param


@pytest.fixture(scope="session")
def real_maps() -> dict[str, MapFile]:
    return {path.stem: MapFile.from_file(path) for path in REAL_MAPS}


@pytest.fixture(scope="session")
def built_map() -> MapFile:
    return make_builder().build()
