# Migration Guide: tipg 1.6 → 2.0

!!! note

    This migration guide was written by Claude (Anthropic's AI assistant), working from the tipg source code and changelog. If you find a mistake, please [open an issue](https://github.com/developmentseed/tipg/issues).

tipg 2.0 makes the core of the library backend-agnostic. All PostgreSQL-specific code now lives in a new `tipg.pg` submodule, and `PgCollection` holds its own reference to the connection pool.

**The HTTP API did not change**: endpoints, query parameters and responses are the same as in 1.6 (except for the [UTC datetime format](#json-serialization) in feature properties), and the endpoint factories (`EndpointsFactory`, `OGCFeaturesFactory`, `OGCTilesFactory`, `Endpoints`) work as before. Clients of a tipg service need no changes.

If you only run tipg as an application (`uvicorn tipg.main:app` or the Docker image), **no changes are needed** either: the environment variables (`DATABASE_URL`, `TIPG_DB_*`, `TIPG_*`) are unchanged.

This guide is for users who import tipg as a library: custom applications, custom `Collection` subclasses or scripts that call the catalog functions directly.

## Imports

PostgreSQL-specific modules, classes and functions moved to `tipg.pg`.

| 1.6 | 2.0 |
|-----|-----|
| `tipg.database.connect_to_db` | `tipg.pg.database.connect_to_db` |
| `tipg.database.close_db_connection` | `tipg.pg.database.close_db_connection` |
| `tipg.collections.PgCollection` | `tipg.pg.collections.PgCollection` |
| `tipg.collections.pg_get_collection_index` | `tipg.pg.collections.pg_get_collection_index` |
| `tipg.collections.register_collection_catalog` | removed: write your own (see [Catalog registration](#catalog-registration)) or use `tipg.main.register_collection_catalog` |
| `tipg.settings.PostgresSettings` | `tipg.pg.settings.PostgresSettings` |
| `tipg.settings.CustomSQLSettings` | `tipg.pg.settings.CustomSQLSettings` |
| `tipg.settings.DatabaseSettings` | `tipg.pg.settings.PostgresCatalogSettings` (**renamed**) |
| `tipg/sql/dbcatalog.sql` | `tipg/pg/sql/dbcatalog.sql` |

`connect_to_db`, `close_db_connection`, `pg_get_collection_index`, `PostgresSettings`, `PostgresCatalogSettings` and `CustomSQLSettings` are also exported from `tipg.pg`:

```python
# Before
from tipg.collections import pg_get_collection_index, register_collection_catalog
from tipg.database import close_db_connection, connect_to_db
from tipg.settings import CustomSQLSettings, DatabaseSettings, PostgresSettings

# Now
from tipg.pg import (
    CustomSQLSettings,
    PostgresCatalogSettings,
    PostgresSettings,
    close_db_connection,
    connect_to_db,
    pg_get_collection_index,
)
```

`PostgresCatalogSettings` has the same fields as `DatabaseSettings` and still reads the `TIPG_DB_` environment variables.

The backend-agnostic parts stay where they were: `tipg.collections.Collection`, `Catalog`, `CollectionList`, and `APISettings`, `TableSettings`, `TMSSettings`, `FeaturesSettings` and `MVTSettings` in `tipg.settings`.

## Catalog registration

In 1.6, `pg_get_collection_index` took an `asyncpg.Connection` and `register_collection_catalog` (in `tipg.collections`) took an optional `db_settings`.

In 2.0, `pg_get_collection_index` takes the **connection pool**, as a keyword argument, and gets a connection from it itself. The returned `PgCollection` objects keep a reference to that pool.

```python
# Before
async with app.state.pool.acquire() as conn:
    collections = await pg_get_collection_index(conn, settings=db_settings)

# Now
collections = await pg_get_collection_index(
    connection_pool=app.state.pool,
    settings=catalog_settings,
)
```

`register_collection_catalog` is no longer part of `tipg.collections`, because the catalog can now hold collections from more than one backend. `tipg.main` keeps one for the default application, with a **required** `catalog_settings` argument in place of the optional `db_settings`. In a custom application, define your own:

```python
import datetime

from fastapi import FastAPI

from tipg.collections import Catalog
from tipg.pg import PostgresCatalogSettings, pg_get_collection_index


async def register_collection_catalog(
    app: FastAPI,
    catalog_settings: PostgresCatalogSettings,
) -> None:
    """Register Table catalog."""
    collections = await pg_get_collection_index(
        connection_pool=app.state.pool,
        settings=catalog_settings,
    )
    app.state.collection_catalog = Catalog(
        collections={col.id: col for col in collections},
        last_updated=datetime.datetime.now(),
    )
```

If you pass extra options to `CatalogUpdateMiddleware`, rename them as well:

```python
# Before
app.add_middleware(
    CatalogUpdateMiddleware,
    func=register_collection_catalog,
    ttl=300,
    db_settings=db_settings,
)

# Now
app.add_middleware(
    CatalogUpdateMiddleware,
    func=register_collection_catalog,
    ttl=300,
    catalog_settings=catalog_settings,
)
```

## `PgCollection`

### New `connection_pool` attribute

`PgCollection` has a new **required** attribute, `connection_pool: asyncpg.Pool`. It is not included when the model is serialized. `pg_get_collection_index` sets it for you. If you build `PgCollection` objects yourself, pass the pool:

```python
collection = PgCollection(
    ...,
    connection_pool=app.state.pool,
)
```

### `features()` and `get_tile()` no longer take a connection

Since 1.2, `PgCollection.features()` and `PgCollection.get_tile()` took an `asyncpg.Connection` as their first positional argument. In 2.0 that argument is removed: each method gets a connection from `connection_pool`.

```python
# Before
async with app.state.pool.acquire() as conn:
    items = await collection.features(conn, bbox_filter=[...], limit=10)
    tile = await collection.get_tile(conn, tms=tms, tile=tile)

# Now
items = await collection.features(bbox_filter=[...], limit=10)
tile = await collection.get_tile(tms=tms, tile=tile)
```

If you subclass `PgCollection` and override these methods, remove the `conn` parameter and use `async with self.connection_pool.acquire() as conn:` inside the method.

## Custom `Collection` subclasses

`tipg.collections.Collection` has two new abstract methods. They define how the geometry literals in CQL2 and `bbox` filters are linked to the CRS of the geometry column:

- `_tag_geometry_literal(geom, srid)`: tags a geometry whose coordinates are already in `srid` with that CRS
- `_reproject_geometry_literal(geom, srid)`: reprojects a geometry from EPSG:4326 to `srid`

Each method returns a cql2-json function call node. A subclass that does not implement them can no longer be instantiated. The PostgreSQL implementation is:

```python
from typing import Any

from tipg.collections import Collection


class MyCollection(Collection):
    def _tag_geometry_literal(self, geom: Any, srid: int) -> Any:
        return {"op": "st_setsrid", "args": [geom, srid]}

    def _reproject_geometry_literal(self, geom: Any, srid: int) -> Any:
        return {"op": "st_transform", "args": [geom, srid]}
```

The return type of `Collection.get_tile()` is now `bytes | Response`, so a backend can return a ready-made response (for example, a tile that is already compressed). Implementations that return `bytes` still work.

## JSON serialization

tipg no longer depends on `orjson`. JSON is now encoded and decoded with `pydantic_core` (`to_json` / `from_json`), which is already a dependency through `pydantic`.

| 1.6 | 2.0 |
|-----|-----|
| `tipg.resources.response.ORJSONResponse` | `tipg.resources.response.JSONResponse` |
| `tipg.resources.response.orjsonDumps` | `tipg.resources.response.jsonDumps` |
| `tipg.resources.response.default` | removed (`Decimal` and `UUID` are encoded as strings natively) |

Output is the same as before (compact UTF-8, `Decimal`/`UUID` as strings, `NaN`/`Infinity` and unknown types as `null`), with one exception: timezone-aware datetimes in UTC are written with a `Z` suffix instead of `+00:00` (`2005-10-19T10:23:54Z` instead of `2005-10-19T10:23:54+00:00`). Both are valid RFC 3339; clients that compare datetime strings literally may need an update.

## Dependencies

- `orjson` is no longer a dependency
- `pydantic` minimum version is now `2.7`
- `starlette-cramjam` minimum version is now `0.8`
