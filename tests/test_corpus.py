"""All real maps of the corpus. Needs the maps: python tools/fetch_corpus.py

These are the proof behind the reader, the writer and the validator: every
map that the community plays must come out of a read and a write with the same
bytes, and must pass the rules that generated maps have to pass.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from cnc_zh_map_maker import MapFile
from cnc_zh_map_maker.validate import validate_map

from tests.helpers import corpus_dir, plain_bytes

CORPUS = corpus_dir()
pytestmark = pytest.mark.skipif(CORPUS is None, reason="no corpus: run tools/fetch_corpus.py")


@pytest.fixture(scope="module")
def corpus_maps():
    def fail(error):
        raise error

    paths = sorted(
        Path(root) / name
        for root, _dirs, files in os.walk(CORPUS, onerror=fail)
        for name in files if name.lower().endswith(".map")
    )
    assert len(paths) >= 100, "the corpus folder holds too few maps"
    return paths


def test_every_real_map_is_the_same_after_read_and_write(corpus_maps):
    different = []
    for path in corpus_maps:
        data = plain_bytes(path)
        if MapFile.from_bytes(data).to_bytes() != data:
            different.append(path.name)
    assert not different


def test_no_real_map_breaks_a_rule_of_the_validator(corpus_maps):
    with_errors = {}
    for path in corpus_maps:
        errors = [str(issue) for issue in validate_map(MapFile.from_file(path)) if issue.is_error]
        if errors:
            with_errors[path.name] = errors[:3]
    assert not with_errors
