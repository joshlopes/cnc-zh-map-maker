# Real maps for tests

These three maps come from the repository [TheSuperHackers/GeneralsRankedMaps](https://github.com/TheSuperHackers/GeneralsRankedMaps) (commit `794ca94`, folder `release/`). The MIT license of that repository is in `LICENSE`. The files are unchanged.

The tests use them as ground truth. The reader must read each map, and the writer must give back the same bytes. The validator must find no error in them.

| File | Players | Height map | Notes |
|------|---------|------------|-------|
| `[RANK] Target Tournament ZH v1.map` | 4 | 330 x 330, border 30 | few blends, no computer player paths |
| `[RANK] Winter Crows ZH v1.map` | 2 | 280 x 280, border 40 | snow, complete computer player data |
| `[RANK] Desert Quadrant ZH v1.map` | 2 | 260 x 260, border 30 | many textures and blends |

`tools/fetch_corpus.py` downloads the full set of 406 maps for the slow tests.
