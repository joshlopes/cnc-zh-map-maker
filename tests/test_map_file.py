"""Reader and writer of .map files, checked against real maps."""

import pytest

from cnc_zh_map_maker import refpack
from cnc_zh_map_maker.datachunk import ChunkReader, MapFormatError
from cnc_zh_map_maker.map_file import MapFile

from tests.helpers import plain_bytes

# The order and the versions WorldBuilder writes for Zero Hour.
ZERO_HOUR_CHUNKS = [
    ("HeightMapData", 4),
    ("BlendTileData", 8),
    ("WorldInfo", 1),
    ("SidesList", 3),
    ("ObjectsList", 3),
    ("PolygonTriggers", 4),
    ("GlobalLighting", 3),
    ("WaypointsList", 1),
]


def top_level_chunks(data: bytes) -> list[tuple[str, int]]:
    reader = ChunkReader(data)
    chunks = []
    while not reader.at_end_of_file():
        info = reader.open_chunk()
        chunks.append((info.name, info.version))
        reader.skip_chunk()
    return chunks


def test_real_map_is_the_same_bytes_after_read_and_write(real_map_path):
    data = plain_bytes(real_map_path)
    assert MapFile.from_bytes(data).to_bytes() == data


def test_real_maps_use_the_chunk_layout_we_write(real_map_path):
    assert top_level_chunks(plain_bytes(real_map_path)) == ZERO_HOUR_CHUNKS


def test_generated_map_uses_the_chunk_layout_of_real_maps(built_map):
    assert top_level_chunks(built_map.to_bytes()) == ZERO_HOUR_CHUNKS


def test_generated_map_is_stable_after_read_and_write(built_map):
    data = built_map.to_bytes()
    again = MapFile.from_bytes(data)
    assert again.to_bytes() == data
    assert again.summary() == built_map.summary()


def test_compressed_file_reads_back(built_map, tmp_path):
    path = tmp_path / "packed.map"
    built_map.save(path, compress=True)
    raw = path.read_bytes()
    assert refpack.is_compressed(raw)
    assert len(raw) < len(built_map.to_bytes()) // 4
    loaded = MapFile.from_file(path)
    assert loaded.was_compressed
    assert loaded.to_bytes() == built_map.to_bytes()


def test_real_map_content(real_maps):
    crows = real_maps["[RANK] Winter Crows ZH v1"]
    hm = crows.height_map
    assert (hm.width, hm.height, hm.border_size) == (280, 280, 40)
    assert (hm.playable_width, hm.playable_height) == (200, 200)
    assert len(hm.data) == 280 * 280
    assert crows.num_start_positions == 2
    assert crows.world_info.items()[0][0] == "weather"
    assert len(crows.sides.sides) == 14
    assert crows.sides.sides[0].name == ""               # the neutral player
    assert crows.sides.sides[2].name == "SkirmishAmerica"
    assert len(crows.waypoint_links) == 67
    assert crows.waypoint("Player_1_Start") is not None
    names = {tex.name for tex in crows.blend_tiles.texture_classes}
    assert any(name.startswith("Snow") for name in names)

    target = real_maps["[RANK] Target Tournament ZH v1"]
    assert target.num_start_positions == 4
    assert len(target.objects) == 598


def test_heights_are_one_byte_for_each_cell(real_maps):
    for map_file in real_maps.values():
        hm = map_file.height_map
        assert hm.version == 4
        assert max(hm.data) <= 255
        # World height is the byte times 0.625.
        assert hm.world_height(hm.border_size, hm.border_size) == hm.get(hm.border_size, hm.border_size) * 0.625


def test_file_that_is_not_a_map_is_an_error():
    with pytest.raises(MapFormatError):
        MapFile.from_bytes(b"This is not a map file at all.")


@pytest.mark.parametrize("keep", [0.2, 0.5, 0.9, 0.999])
def test_cut_file_is_an_error(built_map, keep):
    data = built_map.to_bytes()
    with pytest.raises(MapFormatError):
        MapFile.from_bytes(data[: int(len(data) * keep)])


def test_extra_bytes_at_the_end_are_an_error(built_map):
    with pytest.raises(MapFormatError):
        MapFile.from_bytes(built_map.to_bytes() + b"\x01\x02\x03")
