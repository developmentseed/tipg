"""Create the DuckDB backend test fixtures (`tests/fixtures/duckdb`).

uv run python tests/fixtures/create_duckdb_fixtures.py

- `landmarks.parquet`: 5 points (x, x), `id` and `name` (`point {x}`) columns,
  `geo` metadata written by DuckDB (bbox [1, 1, 5, 5], `Point` geometry type)
- `geoparquet/part-a.parquet` / `geoparquet/part-b.parquet`: one Point (1, 2) / one
  Polygon (buffer around (10, 20)), `id` column, `geo` metadata written by DuckDB
- `geoparquet/nongeo.parquet`: no geometry column
- `geoparquet/noid.parquet`: 25 points (x, x), `name` and `value` (`100 - x`, not in
  insertion order) columns, no id column
- `geoparquet/frn.parquet`: a `file_row_number` column (42) and one point
- `geoparquet/covering/points.parquet`: GeoParquet 1.1, 10 000 points on a diagonal
  from 0 to 99.99 (`x / 100`), 5 row groups (2048 rows), WKB geometry and a `bbox`
  covering column (`xmin`, `ymin`, `xmax`, `ymax`)
- `geoparquet/badcovering/points.parquet`: same covering metadata, but the `bbox`
  struct fields are `min_x`, `min_y`, `max_x`, `max_y` (10 points)
- `geoparquet/invalidcovering/points.parquet`: same covering metadata, `bbox` struct
  fields `a`, `b`, `c`, `d` (10 points)
- `geoparquet/projjson/points.parquet`: `LONLAT_POINTS` in `CUSTOM_LCC`, with the
  PROJJSON CRS (no authority code) in the `geo` metadata

The DuckDB database used by the tests (`test.duckdb`) is not a fixture file: it's
created from `FIXTURE_SQL` (`tests/duck/conftest.py`) when the tests start.

"""

import json
import os
from pathlib import Path

import duckdb
from pyproj import CRS, Transformer

OUTPUT_DIR = Path(os.path.dirname(__file__)) / "duckdb"

# Custom Lambert Conformal Conic projection (no EPSG code), keep in sync with
# `tests/duck/test_geoparquet.py`
CUSTOM_LCC = (
    "+proj=lcc +lat_0=47.5 +lon_0=13.3333333333333 +lat_1=49 +lat_2=46 "
    "+x_0=400000 +y_0=400000 +ellps=GRS80 +units=m +no_defs"
)
# (lon, lat) of the points of the PROJJSON CRS file
LONLAT_POINTS = [(13.0, 47.0), (13.5, 47.5), (14.0, 48.0), (16.0, 48.2)]


def main() -> None:  # noqa: C901
    """Create the fixtures."""
    out = OUTPUT_DIR
    pq = out / "geoparquet"
    for d in ["covering", "badcovering", "invalidcovering", "projjson"]:
        (pq / d).mkdir(parents=True, exist_ok=True)

    conn = duckdb.connect()
    conn.execute("INSTALL spatial")
    conn.execute("LOAD spatial")

    # DuckDB writes the GeoParquet `geo` metadata
    conn.execute(
        "COPY (SELECT x::INTEGER AS id, 'point ' || x AS name, ST_Point(x, x) AS geom "
        f"FROM range(1, 6) r(x)) TO '{out}/landmarks.parquet' (FORMAT parquet)"
    )
    conn.execute(
        f"COPY (SELECT 1 AS id, ST_Point(1, 2) AS geom) TO '{pq}/part-a.parquet'"
    )
    conn.execute(
        "COPY (SELECT 2 AS id, ST_Buffer(ST_Point(10, 20), 1) AS geom) "
        f"TO '{pq}/part-b.parquet'"
    )
    conn.execute(f"COPY (SELECT 1 AS id, 'a' AS name) TO '{pq}/nongeo.parquet'")
    # no id column, `value` not in insertion order
    conn.execute(
        "COPY (SELECT 'f' || x AS name, 100 - x AS value, ST_Point(x, x) AS geom "
        f"FROM range(1, 26) r(x)) TO '{pq}/noid.parquet'"
    )
    conn.execute(
        "COPY (SELECT 42 AS file_row_number, ST_Point(0, 0) AS geom) "
        f"TO '{pq}/frn.parquet'"
    )

    # GeoParquet 1.1 with a bbox covering column: DuckDB doesn't write coverings,
    # so the geometry is written as WKB with our own `geo` metadata
    geo = json.dumps(
        {
            "version": "1.1.0",
            "primary_column": "geom",
            "columns": {
                "geom": {
                    "encoding": "WKB",
                    "geometry_types": ["Point"],
                    "bbox": [0, 0, 99.99, 99.99],
                    "covering": {
                        "bbox": {
                            "xmin": ["bbox", "xmin"],
                            "ymin": ["bbox", "ymin"],
                            "xmax": ["bbox", "xmax"],
                            "ymax": ["bbox", "ymax"],
                        }
                    },
                }
            },
        }
    )
    conn.execute(
        f"""
        COPY (
            SELECT
                x AS fid,
                ST_AsWKB(ST_Point(x / 100, x / 100)) AS geom,
                {{'xmin': x / 100, 'ymin': x / 100, 'xmax': x / 100, 'ymax': x / 100}} AS bbox
            FROM range(0, 10000) r(x)
        ) TO '{pq}/covering/points.parquet'
        (FORMAT parquet, ROW_GROUP_SIZE 2048, KV_METADATA {{geo: '{geo}'}})
        """
    )

    # Same covering metadata, but the struct fields don't match it (`min_x`
    # instead of `xmin`, like some source.coop datasets)
    conn.execute(
        f"""
        COPY (
            SELECT
                x AS fid,
                ST_AsWKB(ST_Point(x, x)) AS geom,
                {{'min_x': x, 'min_y': x, 'max_x': x, 'max_y': x}} AS bbox
            FROM range(0, 10) r(x)
        ) TO '{pq}/badcovering/points.parquet'
        (FORMAT parquet, KV_METADATA {{geo: '{geo}'}})
        """
    )

    # covering metadata pointing to a struct with unknown field names
    conn.execute(
        f"""
        COPY (
            SELECT
                x AS fid,
                ST_AsWKB(ST_Point(x, x)) AS geom,
                {{'a': x, 'b': x, 'c': x, 'd': x}} AS bbox
            FROM range(0, 10) r(x)
        ) TO '{pq}/invalidcovering/points.parquet'
        (FORMAT parquet, KV_METADATA {{geo: '{geo}'}})
        """
    )

    # GeoParquet with a PROJJSON CRS without authority code (custom Lambert
    # projection, like the Austria Lambert of some fiboa datasets)
    crs = CRS.from_proj4(CUSTOM_LCC)
    to_crs = Transformer.from_crs(4326, crs, always_xy=True)
    points = [to_crs.transform(lon, lat) for lon, lat in LONLAT_POINTS]
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    geo = json.dumps(
        {
            "version": "1.1.0",
            "primary_column": "geom",
            "columns": {
                "geom": {
                    "encoding": "WKB",
                    "geometry_types": ["Point"],
                    "crs": crs.to_json_dict(),
                    "bbox": [min(xs), min(ys), max(xs), max(ys)],
                }
            },
        }
    )
    values = ", ".join(
        f"({i}, ST_AsWKB(ST_Point({x}, {y})))" for i, (x, y) in enumerate(points)
    )
    conn.execute(
        f"""
        COPY (SELECT * FROM (VALUES {values}) t(fid, geom))
        TO '{pq}/projjson/points.parquet'
        (FORMAT parquet, KV_METADATA {{geo: '{geo}'}})
        """
    )

    conn.close()


if __name__ == "__main__":
    main()
