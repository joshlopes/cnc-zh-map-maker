"""What each kind of landscape is made of: textures, plants, buildings, roads.

Every name is in the catalog (``catalog.py``), so real maps use it. The
choice of names follows the 406 real maps: for each kind of landscape, these
are the textures and objects that its maps use most. ``tests/test_themes.py``
checks every name.

A palette has more than one answer for most questions (three sets of ground
textures, several roads). The generator takes one with the seed of the map,
so that two maps of the same kind do not look the same.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Palette:
    """The parts of one kind of landscape."""

    # Ground textures: (ground, large patches, small patches). The seed takes one set.
    grounds: tuple[tuple[str, str, str], ...]
    dirt: str                               # worn ground: a base, a ford, a yard
    stone: str                              # a slope that units can still climb
    cliffs: tuple[str, ...]                 # rock walls; the seed takes one
    shore: str                              # the edge of the water
    bed: str                                # the ground under the water
    peak: str                               # high ground
    trees: tuple[tuple[str, ...], ...]      # trees that grow together; the seed takes one set
    woods: tuple[str, ...]                  # the trees of a dense wood
    bushes: tuple[str, ...]
    rocks: tuple[str, ...]
    houses: tuple[tuple[str, float], ...]   # a building and the room it needs, in cells
    props: tuple[str, ...]                  # small things next to a building
    sounds: tuple[str, ...]                 # ambient sounds of the land
    roads: tuple[str, ...]                  # the road between the bases; the seed takes one
    tracks: tuple[str, ...]                 # a small road to a village or a supply dock
    bridge: str = "WoodenSectional"


# Sounds of water: a lake, the sea.
LAKE_SOUNDS = ("Amb_WaterLakeLapping", "Amb_WaterLakeLappingLoop")
SEA_SOUNDS = ("Amb_WaterOceanWaves", "Amb_WaterLakeLapping")

_LEAF = ("TreeDogwood1", "TreeDogwood2", "TreeDogwood3", "TreeDogwood5", "TreeDogwood7", "TreeDogwood8")
_FALL = ("TreeOakFall2", "TreeOakFall4", "TreeOakFall6", "TreeBirch01", "TreeBirch02", "TreeMaple04", "TreeMaple06")
_PINE = ("TreePine", "TreePine2", "TreePine3", "TreePine5", "TreeSpruce", "TreeSpruce2")
_PALM = ("TreePalm1", "TreePalm1short", "TreePalm2", "TreePalm2short", "TreePalm03", "TreePalm04")
_SNOW_PINE = (
    "TreePineSnow", "TreePine3snow", "TreePine4snow", "TreePine5snow", "TreePine5snow2",
    "TreeSpruceSnow", "TreeSpruce05Snow",
)
_SNOW_LEAF = ("TreeOak02Snow", "TreeDogwood1Snow", "TreeMaple04Snow", "TreeFir07Snow", "TreePine4snow2")
_BUSH = ("Bush11", "Bush03", "Bush07", "Bush06", "Bush10", "Bush01")
_DRY_BUSH = ("Bush11", "Bush10", "Bush03", "Bush01", "Bush07", "DesertShrub09")
_GREY_ROCK = (
    "RocksG02", "RocksG05", "RocksG07", "RocksG09", "RocksG10", "RocksG11", "RocksG12",
    "RockClusterSmall01", "RockClusterMedium01", "RockClusterLarge01", "Rocks2", "Rocks4",
)
_BROWN_ROCK = (
    "Rocks1Brown", "Rocks2Brown", "Rocks3Brown", "Rocks2", "Rocks3", "Rocks4",
    "RockClusterSmall01", "RockClusterMedium01", "RocksG04", "RocksG08", "RocksG10",
)
_DESERT_SOUNDS = (
    "Amb_DesertNatureWindThickLoop", "Amb_DesertNatureWindThinLoop", "Amb_DesertNatureDayInsects2",
    "Amb_DesertNatureDayInsects3", "Amb_DesertNatureDayBirds", "Amb_DesertNatureDayInsects",
)
_DESERT_HOUSES = (
    ("MogadishuHouse04", 6.0), ("MogadishuHouse05", 6.0), ("MogadishuHouse06", 6.0), ("MogadishuHouse17", 6.0),
    ("MogadishuHouse01", 6.0), ("MogadishuGarage", 6.0), ("MogadishuShop01", 5.0), ("GrassHut03", 4.0),
)
_DESERT_PROPS = (
    "Barrel", "55GallonDrum", "Crate", "Tire", "Cart", "CanvasSunShader", "MarketVender01",
    "MarketVender02", "MarketVender03", "MogadishuWell", "Tent", "FirePit", "ClothesLine",
)

PALETTES: dict[str, Palette] = {
    "grass": Palette(
        grounds=(
            ("GrassMediumType31", "GrassMediumType8", "GrassMediumType30"),
            ("GrassMediumType35", "GrassMediumType30", "GrassMediumType11"),
            ("GrassMediumType8", "GrassMediumType21", "GrassMediumType7"),
            ("GrassMediumType30", "GrassMediumType22", "GrassMediumType10"),
        ),
        dirt="DirtMediumType5",
        stone="RocksMediumType1",
        cliffs=("CliffMediumType12", "CliffLargeType6b", "CliffMediumType15b", "CliffMediumType5"),
        shore="SandMediumType13",
        bed="SandMediumType9blue2",
        peak="RocksType2",
        trees=(_LEAF, _FALL, _LEAF + _PINE[:2]),
        woods=_PINE,
        bushes=_BUSH,
        rocks=_GREY_ROCK,
        houses=(
            ("FarmHouse", 6.0), ("BarnCoop", 5.0), ("BarnShed", 5.0), ("GermanPub01", 6.0),
            ("GermanTownHouse1", 6.0), ("GermanTownHouse2", 6.0), ("GermanCotage01", 5.0), ("Chalet", 6.0),
        ),
        props=(
            "Haystack", "ScareCrow", "Barrel", "Crate", "Cart", "OldWoodenWagon", "FeedingTroughs",
            "CropBundle", "GardenWell",
        ),
        sounds=(
            "Amb_TemperateForestTrees", "Amb_TemperateForestBirds", "Amb_TemperateForestTreesLoop",
            "Amb_TemperateForestBirdsLoop", "Amb_MountainBirds2", "Amb_TemperateMeadowBirds",
        ),
        roads=("TwoLaneOld2", "GravelRoad", "TwoLaneOld"),
        tracks=("DirtRoad", "DirtPath1", "DirtRoadTracks2"),
        bridge="EuropeanBridge",
    ),
    "desert": Palette(
        grounds=(
            ("SandLargeType4", "SandMediumType9", "SandType3wavy"),
            ("SandMediumType9", "SandType6", "SandMediumType11"),
            ("SandLargeType3", "SandMediumType13", "SandType3"),
        ),
        dirt="DirtMediumType12",
        stone="DirtMediumType13",
        cliffs=("CliffLargeType12", "CliffLargeType10", "CliffMediumType15b", "CliffMediumType8b"),
        shore="SandType3wet",
        bed="RocksType3blue",
        peak="RocksType7",
        trees=(_PALM, _PALM[:4], _PALM + ("TreeDogwood3", "TreeDogwood4")),
        woods=_PALM,
        bushes=_DRY_BUSH,
        rocks=_BROWN_ROCK,
        houses=_DESERT_HOUSES,
        props=_DESERT_PROPS,
        sounds=_DESERT_SOUNDS,
        roads=("DirtRoad4", "GravelRoad", "TwoLaneOld"),
        tracks=("DirtPath1", "SandRoad1", "DirtRoadTracks2"),
        bridge="KandaharBridge",
    ),
    "sand": Palette(
        grounds=(
            ("SandType6", "SandMediumType11", "SandLargeType4Grassy"),
            ("SandType3", "SandType3wavy", "SandMediumType13grassy4"),
            ("SandMediumType13", "SandMediumType13b", "SandLargeType4Grassy"),
        ),
        dirt="DirtMediumType13",
        stone="DirtMediumType12",
        cliffs=("CliffLargeType10", "CliffMediumType5b", "CliffMediumType20", "CliffLargeType12"),
        shore="SandType3wet",
        bed="RocksType3blue",
        peak="RocksType7",
        trees=(_PALM, _PALM[:3] + ("TreeDogwood1", "TreeDogwood3")),
        woods=_PALM,
        bushes=_DRY_BUSH,
        rocks=_BROWN_ROCK,
        houses=_DESERT_HOUSES[2:] + (("GrassHut01", 4.0), ("GrassHut04", 4.0)),
        props=_DESERT_PROPS,
        sounds=_DESERT_SOUNDS,
        roads=("GravelRoad", "DirtRoad4"),
        tracks=("SandRoad1", "DirtPath1"),
    ),
    "snow": Palette(
        grounds=(
            ("SnowLargeType1", "SnowType6", "SnowType5"),
            ("SnowType6", "SnowType5", "SnowType7c"),
            ("SnowType5", "SnowType4", "SnowType7b"),
        ),
        dirt="DirtMediumType15Snow",
        stone="RocksMediumType1Snow",
        cliffs=("CliffLargeType1snow", "CliffMediumType15snow", "CliffMediumType22", "CliffMediumType17bsnowy"),
        shore="SnowType7",
        bed="SnowType2",
        peak="SnowType3",
        trees=(_SNOW_PINE, _SNOW_PINE[:4] + _SNOW_LEAF),
        woods=_SNOW_PINE,
        bushes=("Bush12Snow", "Bush13Snow", "Bush14Snow"),
        rocks=(
            "RockClusterSmallSnow01", "RockClusterMediumSnow01", "RockClusterLargeSnow01",
            "Rocks8", "Rocks9", "Rocks10",
        ),
        houses=(
            ("Chalet", 6.0), ("QuonsetHut01", 5.0), ("Shack", 4.0), ("BarnShed", 5.0),
            ("CivilianBunker01", 4.0), ("GermanCotage01", 5.0), ("WoodTower", 3.0),
        ),
        props=("Barrel", "Crate", "55GallonDrum", "FirePit", "Snowman", "OldWoodenWagon", "Tent"),
        sounds=(
            "Amb_WinterNatureWindCold", "Amb_WinterNatureWind", "Amb_WinterNatureCrows",
            "Amb_WinterNatureCrows2", "Amb_WinterNatureWindLoop", "Amb_WinterNatureWoodpecker",
        ),
        roads=("TwoLaneOld2Snow", "GravelRoadSnow"),
        tracks=("DirtRoadSnow",),
        bridge="EuropeanBridgeSNOW",
    ),
    "dirt": Palette(
        grounds=(
            ("DirtMediumType12", "DirtMediumType10", "DirtMediumType13"),
            ("DirtMediumType5", "DirtMediumType12", "DirtMediumType14"),
            ("DirtMediumType10", "DirtMediumType11", "DirtMediumType1"),
        ),
        dirt="DirtMediumType13",
        stone="RocksMediumType1",
        cliffs=("CliffLargeType12", "CliffMediumType15b", "CliffLargeType13", "CliffLargeType10"),
        shore="SandType3wet",
        bed="DirtMediumType1",
        peak="RocksType2",
        trees=(_LEAF[:4] + ("TreeOak1", "TreeMaple06"), _PINE, _LEAF[:3] + _PALM[:2]),
        woods=_PINE,
        bushes=("Bush03", "Bush11", "Bush10", "Bush07", "Bush16", "DesertShrub09"),
        rocks=(
            "RocksG02", "Rocks3", "Boulders", "RockClusterSmall01", "RockClusterMedium01",
            "RockClusterLarge01", "RocksG15", "Rocks1", "Rocks1Brown", "Rocks2Brown",
        ),
        houses=(
            ("Shack", 4.0), ("QuonsetHut01", 5.0), ("GrassHut01", 4.0), ("GrassHut02", 4.0),
            ("CivilianBunker01", 4.0), ("WatchTower03", 3.0), ("FuelTank", 4.0), ("WaterTower", 4.0),
        ),
        props=(
            "Tire02", "TrashPile02", "BurntRubble01", "BurntTruckHulk", "TireObstacle", "Barrel",
            "Barrel03", "Crate", "CarScrap", "CarJunk01", "Tent03", "BrokenWallPiece03",
        ),
        sounds=_DESERT_SOUNDS,
        roads=("GravelRoad", "DirtRoad4", "DirtRoad"),
        tracks=("DirtRoadTracks2", "DirtPath1", "DirtRoadTracks"),
        bridge="IronSectionalDoublewide2",
    ),
    "mud": Palette(
        grounds=(
            ("DirtMediumType14", "DirtMediumType13", "GrassMediumType35"),
            ("DirtMediumType14", "DirtMediumType5", "DirtMediumType11"),
            ("DirtMediumType11", "DirtMediumType14", "GrassMediumType30"),
        ),
        dirt="DirtMediumType10",
        stone="RocksMediumType1",
        cliffs=("CliffMediumType15b", "CliffMediumType12", "CliffLargeType6b"),
        shore="DirtMediumType1",
        bed="SandMediumType9blue2",
        peak="RocksType2",
        trees=(_PINE, _LEAF[:3] + ("TreeWillow01", "TreeWillow02"), _FALL),
        woods=_PINE,
        bushes=_BUSH,
        rocks=_GREY_ROCK,
        houses=(
            ("Shack", 4.0), ("BarnShed", 5.0), ("QuonsetHut01", 5.0), ("GrassHut03", 4.0),
            ("RiverHouse01", 6.0), ("RiverHouse02", 6.0), ("CivilianBunker01", 4.0), ("OutHouse", 2.0),
        ),
        props=("Barrel", "Crate", "Cart", "OldWoodenWagon", "Tire", "FirePit", "Tent", "55GallonDrum"),
        sounds=(
            "Amb_TemperateForestTrees", "Amb_TemperateForestBirds", "Amb_TemperateForestTreesLoop",
            "Amb_MountainNatureAmbientLoop", "Amb_MountainBirds",
        ),
        roads=("DirtRoad", "GravelRoad"),
        tracks=("DirtRoadTracks2", "DirtPath1"),
    ),
    "rock": Palette(
        grounds=(
            ("RocksType2", "RocksType7", "RocksMediumType1"),
            ("RocksMediumType1", "RocksType2", "DirtMediumType12"),
            ("RocksType6", "RocksType4", "RocksType5"),
        ),
        dirt="DirtMediumType12",
        stone="RocksType1",
        cliffs=("CliffLargeType8", "CliffMediumType23", "CliffLargeType1", "CliffMediumType9"),
        shore="SandType3wet",
        bed="RocksType3blue",
        peak="RocksType1",
        trees=(_PINE, _PINE[:3] + _LEAF[:2]),
        woods=_PINE,
        bushes=("Bush03", "Bush08", "Bush11", "DesertShrub09"),
        rocks=(
            "RocksG02", "RocksG03", "RocksG05", "RocksG06", "RocksG07", "RocksG17", "RocksG18",
            "RockClusterSmall01", "RockClusterMedium01", "RockClusterLarge01", "Boulders",
        ),
        houses=(
            ("QuonsetHut01", 5.0), ("Shack", 4.0), ("GuardTower", 3.0), ("WatchTower03", 3.0),
            ("CivilianBunker01", 4.0), ("FuelTank", 4.0),
        ),
        props=("Barrel", "55GallonDrum", "Crate", "Tire", "Tent", "FirePit", "ConstructionSupplyPile", "RailTie"),
        sounds=(
            "Amb_MountainNatureAmbientLoop", "AmbientWindMountain", "Amb_MountainBirds",
            "Amb_DesertNatureWindThickLoop", "Amb_DesertNatureDayInsects2",
        ),
        roads=("GravelRoad", "DirtRoad4"),
        tracks=("DirtPath1", "DirtRoadTracks"),
        bridge="IronSectionalDoublewide2",
    ),
    "urban": Palette(
        grounds=(
            ("ConcreteType4", "AsphaltType3", "ConcreteType1"),
            ("AsphaltType2", "AsphaltType1", "ConcreteType4"),
            ("ConcreteType4", "AsphaltType2", "CobblestoneType1"),
        ),
        dirt="DirtMediumType14",
        stone="RocksType1",
        cliffs=("CliffMediumType23", "CliffLargeType6b", "CliffMediumType3"),
        shore="ConcreteType6",
        bed="RocksType3",
        peak="RocksType1",
        trees=(("TreeDogwood6", "TreeDogwood1", "TreeDogwood3", "TreeDogwood8"), ("TreeCherryBlossom01", "TreeMaple04", "TreeCypress01", "TreeDogwood6")),
        woods=("TreeDogwood6", "TreeDogwood1", "TreeSpruce", "TreeSpruce2", "TreeMaple04"),
        bushes=("Hedge1", "Bush09", "Bush07", "Bush03", "Bush06"),
        rocks=("Rocks1", "Rocks2", "Rocks7", "RockClusterSmall01", "RocksG03", "RocksG04"),
        houses=(
            ("QuonsetHut01", 5.0), ("GuardTower", 3.0), ("WaterStorageTank01", 5.0), ("GasStorageTank02", 5.0),
            ("StanOilTank01", 5.0), ("CivilianBunker01", 4.0), ("FuelTank", 4.0), ("WatchTower03", 3.0),
        ),
        props=(
            "Barrel", "55GallonDrum", "ShippingContainer01", "ShippingContainer02", "ShippingContainer03",
            "Dumpster", "ConstructionBarricade", "ParkBench", "PlanterRound", "TrashCanA", "Crate",
        ),
        sounds=("Amb_UrbanCityAmbientLoop", "Amb_UrbanParkBirds", "Amb_UrbanDocksBirds"),
        roads=("TwoLane", "TwoLaneDarkDotted", "FourLane"),
        tracks=("TwoLaneOld2", "Cobblestone"),
        bridge="EuropeanBridgeWide",
    ),
}


def palette(theme: str) -> Palette:
    """The palette of a theme; grass for a name that is not known."""
    return PALETTES.get(theme, PALETTES["grass"])
