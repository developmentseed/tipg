"""Create the PMTiles test fixtures (`tests/fixtures/pmtiles`).

uv run python tests/fixtures/create_pmtiles_fixtures.py

- `vector.pmtiles`: gzip compressed MVT tiles 0/0/0, 1/0/0 and 1/1/1, each with one
  point in a `points` layer, named after the tile index (e.g `1-1-1`).
  Bounds: [-10, -5, 10, 5].
- `raster.pmtiles`: one PNG tile (0/0/0).

"""

import gzip
import os
from pathlib import Path

import mapbox_vector_tile
from pmtiles.tile import Compression, TileType, zxy_to_tileid
from pmtiles.writer import Writer

OUTPUT_DIR = Path(os.path.dirname(__file__)) / "pmtiles"

# Tiles stored in the vector archive (z, x, y)
TILES = [(0, 0, 0), (1, 0, 0), (1, 1, 1)]

VECTOR_LAYERS = [
    {
        "id": "points",
        "fields": {"name": "String"},
        "minzoom": 0,
        "maxzoom": 1,
    }
]


def mvt(z: int, x: int, y: int) -> bytes:
    """Encode a MVT tile with one point, named after the tile index."""
    return mapbox_vector_tile.encode(
        [
            {
                "name": "points",
                "features": [
                    {
                        "geometry": "POINT(2048 2048)",
                        "properties": {"name": f"{z}-{x}-{y}"},
                    }
                ],
            }
        ]
    )


def write_archive(
    path: Path,
    tiles: dict[tuple[int, int, int], bytes],
    *,
    tile_type: TileType,
    tile_compression: Compression,
    metadata: dict,
) -> None:
    """Write a PMTiles (v3) archive."""
    with open(path, "wb") as f:
        writer = Writer(f)
        for tile_id, data in sorted(
            (zxy_to_tileid(z, x, y), data) for (z, x, y), data in tiles.items()
        ):
            writer.write_tile(tile_id, data)

        writer.finalize(
            {
                "tile_type": tile_type,
                "tile_compression": tile_compression,
                "min_lon_e7": int(-10.0 * 10_000_000),
                "min_lat_e7": int(-5.0 * 10_000_000),
                "max_lon_e7": int(10.0 * 10_000_000),
                "max_lat_e7": int(5.0 * 10_000_000),
                "center_zoom": 0,
                "center_lon_e7": 0,
                "center_lat_e7": 0,
            },
            metadata,
        )


def main() -> None:
    """Create the fixtures."""
    OUTPUT_DIR.mkdir(exist_ok=True)

    write_archive(
        OUTPUT_DIR / "vector.pmtiles",
        # mtime=0: reproducible gzip output
        {zxy: gzip.compress(mvt(*zxy), mtime=0) for zxy in TILES},
        tile_type=TileType.MVT,
        tile_compression=Compression.GZIP,
        metadata={"vector_layers": VECTOR_LAYERS},
    )
    write_archive(
        OUTPUT_DIR / "raster.pmtiles",
        {(0, 0, 0): b"\x89PNG\r\n\x1a\n"},
        tile_type=TileType.PNG,
        tile_compression=Compression.NONE,
        metadata={},
    )


if __name__ == "__main__":
    main()
