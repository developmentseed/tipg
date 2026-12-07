
`Tipg` is designed to be fully customizable, in respect to the OGC standard. This page aims to show some example of customizations.


### Application

While `Tipg` provides a default application `tipg.main:app`, users can easily create their own FastAPI application and register the OGC API endpoints using the [endpoint factories](/tipg/user_guide/factories/) provided by `Tipg`.

```python
import datetime
from contextlib import asynccontextmanager

from tipg.collections import Catalog
from tipg.errors import DEFAULT_STATUS_CODES, add_exception_handlers
from tipg.factory import OGCFeaturesFactory
from tipg.pg import (
    PostgresCatalogSettings,
    PostgresSettings,
    close_db_connection,
    connect_to_db,
    pg_get_collection_index,
)

from fastapi import FastAPI


async def register_collection_catalog(
    app: FastAPI,
    catalog_settings: PostgresCatalogSettings | None = None,
) -> None:
    """Register Collection catalog."""
    collections = await pg_get_collection_index(
        connection_pool=app.state.pool,
        settings=catalog_settings,
    )

    app.state.collection_catalog = Catalog(
        collections={col.id: col for col in collections},
        last_updated=datetime.datetime.now(),
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """FastAPI Lifespan

    - Create DB connection POOL and `register` the custom tipg SQL function within `pg_temp`
    - Create the collection_catalog (see `register_collection_catalog` above)
    - Close the connection pool when closing the application

    """
    await connect_to_db(
        app,
        schemas=["public"],
        tipg_schema="pg_temp",
        settings=PostgresSettings(database_url="postgres://...."),
    )
    await register_collection_catalog(
        app,
        catalog_settings=PostgresCatalogSettings(
            schemas=["public"],
            application_schema="pg_temp",
        ),
    )

    yield

    await close_db_connection(app)


app = FastAPI(openapi_url="/api", docs_url="/api.html", lifespan=lifespan)

endpoints = OGCFeaturesFactory(with_common=True)
app.include_router(endpoints.router)

add_exception_handlers(app, DEFAULT_STATUS_CODES)
```

### HTML Templates

The default `HTML` responses are generated using [Jinja](https://jinja.palletsprojects.com) HTML [templates](https://github.com/developmentseed/tipg/tree/main/tipg/templates).

You can override part or a complete list of templates and then provide `TIPG_TEMPLATE_DIRECTORY` environment to tell the `tipg` application to first look in the provided directory for HTML templates.

When building custom `tipg` application you can set the `templates` attribute of the `Endpoints` Factory.

```python
from fastapi import FastAPI
import jinja2

from tipg.factory import Endpoints

app = FastAPI(openapi_url="/api", docs_url="/api.html")

templates_location = [
    jinja2.FileSystemLoader("{PATH TO YOUR CUSTOM TEMPLATE DIRECTORY}"),
    jinja2.PackageLoader("tipg", "templates"),  # Fallback to default's tipg templates
]

jinja2_env = jinja2.Environment(loader=jinja2.ChoiceLoader(templates_location))
templates = Jinja2Templates(env=jinja2_env)

ogc_api = Endpoints(templates=templates)
app.include_router(ogc_api.router)
```

Example:

In [`eoAPI`](https://github.com/developmentseed/eoAPI), we use a custom logo by overriding the `header.html` : https://github.com/developmentseed/eoAPI/blob/8a3b3de4e82499994fec022229ac3be70bbc1388/runtime/eoapi/vector/eoapi/vector/templates/header.html

![](https://github.com/developmentseed/tipg/assets/10407788/8c79e668-252b-464c-a50b-8efe7a99d931)


### SQL Functions

`tipg` support SQL functional layers (see [Functions](../functions/)).

`Functions` will be either found by `tipg` at startup within the specified schemas or by registering them dynamically to the [`pg_temp`](https://www.postgresql.org/docs/current/runtime-config-client.html) schema when creating the [Database connection](https://github.com/developmentseed/tipg/blob/2543707238a97a0527effff710a83f9bea66440f/tipg/db.py#L63-L65).

To `register` custom SQL functions, user can set `TIPG_CUSTOM_SQL_DIRECTORY` environment variable when using `tipg` demo application or set `user_sql_files` option in `tipg.pg.connect_to_db`.

```python
from tipg.pg import PostgresCatalogSettings, PostgresSettings, connect_to_db

# `register_collection_catalog` defined as in the "Application" example above

postgres_settings = PostgresSettings()

app = FastAPI()


@app.on_event("startup")
async def startup_event() -> None:
    """Connect to database on startup."""
    await connect_to_db(
        app,
        settings=postgres_settings,
        schemas=["public"],
        user_sql_files="tests/fixtures/functions",  # <----
    )
    await register_collection_catalog(
        app,
        catalog_settings=PostgresCatalogSettings(
            schemas=["public"],
            exclude_function_schemas=["public"],
        ),
    )
```

```bash
TIPG_DB_EXCLUDE_FUNCTION_SCHEMAS='["public"]' TIPG_CUSTOM_SQL_DIRECTORY=tests/fixtures/functions  uvicorn tipg.main:app --port 8000 --reload
```

```
curl -s http://127.0.0.1:8000/collections\?f\=json | jq -r '.collections[].id' | grep "pg_temp"
pg_temp.landsat_centroids
pg_temp.hexagons_g
pg_temp.hexagons
pg_temp.squares
pg_temp.landsat
```

### Custom schema for `tipg` catalog method

By default, when users start the `tipg` application, we will register some SQL function to the `pg_temp` schema. This schema might not always be available to the user deploying the application (e.g in AWS Aurora).

Starting with `tipg>=0.12`, users can use environment variable `TIPG_DB_APPLICATION_SCHEMA` to change the schema where `tipg` will register the catalog function.

!!! important

    This schema must already exist, and the logged in user must have full permissions to the schema!).


### PostgreSQL, DuckDB and PMTiles in a single application

`TiPg` endpoints don't depend on a backend: they look up the requested collection in `app.state.collection_catalog` and call its methods (`features()`, `get_tile()`, ...). Each collection carries what it needs to read its data:

| Backend | Collection | Collection index | Data access |
| ------- | ---------- | ---------------- | ----------- |
| PostgreSQL/PostGIS | `PgCollection` | `tipg.pg.pg_get_collection_index()` | `connection_pool` (`app.state.pool`) |
| [DuckDB](duckdb.md) | `DuckCollection` | `tipg.duck.duck_get_collection_index()` | `connection` (`app.state.duckdb_connection`) |
| [PMTiles](pmtiles.md) | `PMTilesCollection` | `tipg.pmtiles.pmtiles_get_collection_index()` | `pmtiles` (archive reader) |

So one application can serve collections from several backends: open the connections in the lifespan, then merge the collections from every backend into a single catalog in your `register_collection_catalog` function. Collection ids must be unique across backends.

The application below needs the `duckdb` and `pmtiles` extras (`python -m pip install "tipg[duckdb,pmtiles]"`), and a PMTiles opener (here `pmtiles_io.open`, from [`examples/pmtiles/pmtiles_io.py`](https://github.com/developmentseed/tipg/blob/main/examples/pmtiles/pmtiles_io.py)). Each backend is configured with its own environment variables (`DATABASE_URL` and `TIPG_DB_`, `TIPG_DUCKDB_`, `TIPG_PMTILES_`). To combine only two backends, remove the third one's index call and connection.

```python
"""TiPg PostgreSQL + DuckDB + PMTiles application."""

import datetime
from contextlib import asynccontextmanager

from fastapi import FastAPI

from tipg import duck, pg, pmtiles
from tipg.collections import Catalog
from tipg.errors import DEFAULT_STATUS_CODES, add_exception_handlers
from tipg.factory import Endpoints

from pmtiles_io import open as open_pmtiles

pg_catalog_settings = pg.PostgresCatalogSettings()


async def register_collection_catalog(app: FastAPI) -> None:
    """Register Collection catalog."""
    pg_collections = await pg.pg_get_collection_index(
        connection_pool=app.state.pool,
        settings=pg_catalog_settings,
    )

    duck_collections = await duck.duck_get_collection_index(
        connection=app.state.duckdb_connection,
    )

    pmtiles_collections = await pmtiles.pmtiles_get_collection_index(
        pmtiles_opener=open_pmtiles,
    )

    # NOTE: make sure the PMTiles `sources` keys don't collide with
    # the PostgreSQL and DuckDB `{schema}.{table}` ids.
    app.state.collection_catalog = Catalog(
        collections={
            col.id: col
            for col in [*pg_collections, *duck_collections, *pmtiles_collections]
        },
        last_updated=datetime.datetime.now(),
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """FastAPI Lifespan."""
    await pg.connect_to_db(
        app,
        schemas=pg_catalog_settings.schemas,
        tipg_schema=pg_catalog_settings.tipg_schema,
        settings=pg.PostgresSettings(),
    )
    await duck.connect_to_duckdb(app, settings=duck.DuckDBSettings())
    await register_collection_catalog(app)
    yield
    await duck.close_duckdb_connection(app)
    await pg.close_db_connection(app)


app = FastAPI(title="TiPg", lifespan=lifespan)
app.include_router(Endpoints(title="TiPg").router)
add_exception_handlers(app, DEFAULT_STATUS_CODES)
```

PMTiles archives need no connection to open or close: the readers are created by `pmtiles_get_collection_index()` and kept on the collections.

In a mixed application, keep the default `supported_tms`: PostgreSQL and DuckDB collections can use every TileMatrixSet, while requests for a PMTiles collection in a TileMatrixSet other than `WebMercatorQuad` return `400`.
