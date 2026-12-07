
`TiPg` can serve vector [PMTiles](https://github.com/protomaps/PMTiles) archives (local files, HTTP(S) URLs or S3 objects) as OGC Tiles collections, alongside or instead of PostgreSQL/PostGIS or DuckDB collections.

Tiles are read from the archive and returned as they are stored: `TiPg` doesn't decode, filter or re-encode them.

!!! warning "Experimental"

    The PMTiles backend is **experimental**: its API, settings and behavior may change in future releases, without following the deprecation policy of the rest of `TiPg`. Please report any issue or feedback on [GitHub](https://github.com/developmentseed/tipg/issues).

!!! note

    The PMTiles backend is not used by the default `tipg.main:app` application: you need to create your own application (see examples below, and the [example application](#example-application)).

### Install

```bash
python -m pip install "tipg[pmtiles]"
```

The `pmtiles` extra only installs [`async-pmtiles`](https://github.com/developmentseed/async-pmtiles). It doesn't include a storage library: you provide the function that opens the archives (see [PMTiles opener](#pmtiles-opener)).

### Settings

`tipg.pmtiles.PMTilesCatalogSettings` can be set with `TIPG_PMTILES_` prefixed environment variables.

| Setting | Env | Default | Description |
| ------- | --- | ------- | ----------- |
| `sources` | `TIPG_PMTILES_SOURCES` | **required** | Mapping of collection id to archive path/URL (e.g `'{"pmtiles.zcta": "https://example.com/zcta.pmtiles"}'`) |

Each source becomes a collection, identified by its key in `sources`. The default `collectionId` path dependency expects ids in the `{schema}.{name}` form, so use a key with a dot in it, such as `pmtiles.zcta`.

### PMTiles opener

`pmtiles_get_collection_index()` takes a required `pmtiles_opener` argument: an async function that takes a source path/URL and returns an [`async_pmtiles.PMTilesReader`](https://github.com/developmentseed/async-pmtiles).

The simplest opener uses an [obstore](https://developmentseed.org/obstore/) store:

```python
from urllib.parse import urlparse

from async_pmtiles import PMTilesReader
from obstore.store import from_url


async def open_pmtiles(url: str) -> PMTilesReader:
    """Open a PMTiles archive."""
    parsed = urlparse(url)
    directory, filename = parsed.path.rsplit("/", 1)
    store = from_url(f"{parsed.scheme}://{parsed.netloc}{directory}")
    return await PMTilesReader.open(filename, store=store)
```

[`examples/pmtiles/pmtiles_io.py`](https://github.com/developmentseed/tipg/blob/main/examples/pmtiles/pmtiles_io.py) is a more complete opener. It supports local paths, HTTP(S) URLs and `s3://` URLs, finds the region of S3 buckets, and supports `AWS_PROFILE`, `AWS_S3_ENDPOINT` and `AWS_HTTPS`. It needs `obstore`, `async-cache` and `httpx2`.

### PMTiles application

```python
"""TiPg PMTiles application."""

import datetime
from contextlib import asynccontextmanager

from fastapi import FastAPI
from morecantile import TileMatrixSets
from morecantile import tms as default_tms

from tipg.collections import Catalog
from tipg.errors import DEFAULT_STATUS_CODES, add_exception_handlers
from tipg.factory import Endpoints
from tipg.middleware import CatalogUpdateMiddleware
from tipg.pmtiles import PMTilesCatalogSettings, pmtiles_get_collection_index

from pmtiles_io import open as open_pmtiles

catalog_settings = PMTilesCatalogSettings()

# PMTiles collections only support the WebMercatorQuad TMS
supported_tms = TileMatrixSets({"WebMercatorQuad": default_tms.get("WebMercatorQuad")})


async def register_collection_catalog(app: FastAPI) -> None:
    """Register Collection catalog."""
    collections = await pmtiles_get_collection_index(
        settings=catalog_settings,
        pmtiles_opener=open_pmtiles,
    )
    app.state.collection_catalog = Catalog(
        collections={col.id: col for col in collections},
        last_updated=datetime.datetime.now(),
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """FastAPI Lifespan."""
    await register_collection_catalog(app)
    yield


app = FastAPI(title="TiPg PMTiles", lifespan=lifespan)

ogc_api = Endpoints(title="TiPg PMTiles", supported_tms=supported_tms)
app.include_router(ogc_api.router)

app.add_middleware(CatalogUpdateMiddleware, func=register_collection_catalog, ttl=300)

add_exception_handlers(app, DEFAULT_STATUS_CODES)
```

```bash
TIPG_PMTILES_SOURCES='{"pmtiles.zcta": "https://r2-public.protomaps.com/protomaps-sample-datasets/cb_2018_us_zcta510_500k.pmtiles"}' \
uvicorn app:app --port 8000
```

`Endpoints` registers both the OGC Features and the OGC Tiles endpoints, so `/collections` and `/collections/{collectionId}` list the PMTiles collections. Their `/items` endpoints return `501 Not Implemented` (see [Differences with the other backends](#differences-with-the-other-backends)).

Each archive is opened, and its header and metadata read, once, when the catalog is built. If an archive is replaced in place, the collection keeps serving it with the old header until the next catalog refresh. `CatalogUpdateMiddleware` in the application above refreshes the catalog every 5 minutes.

!!! note

    Archives are opened concurrently. If one source can't be opened, or isn't a vector (`MVT`) archive, building the catalog fails.

### Example application

Two PMTiles applications can be found in [`examples/pmtiles`](https://github.com/developmentseed/tipg/tree/main/examples/pmtiles):

- [`app_pmtiles.py`](https://github.com/developmentseed/tipg/blob/main/examples/pmtiles/app_pmtiles.py): serves a remote archive as the `pmtiles.test` collection, with CORS, cache-control and compression middlewares, the viewer extension and a `/healthz` endpoint.
- [`app_pmtiles_ext.py`](https://github.com/developmentseed/tipg/blob/main/examples/pmtiles/app_pmtiles_ext.py): serves any remote archive passed in the `url` query parameter as the `external` collection, with an `OGCTilesFactory` and a custom `collection_dependency`. Opened collections are kept in an LRU cache.
- [`pmtiles_io.py`](https://github.com/developmentseed/tipg/blob/main/examples/pmtiles/pmtiles_io.py): the `obstore` based opener used by both applications.

```bash
cd examples/pmtiles

uv run --extra pmtiles --group server uvicorn app_pmtiles:app
# http://127.0.0.1:8000/collections/pmtiles.test/viewer.html

uv run --extra pmtiles --group server uvicorn app_pmtiles_ext:app
# http://127.0.0.1:8000/collections/external/viewer.html?url=https://r2-public.protomaps.com/protomaps-sample-datasets/cb_2018_us_zcta510_500k.pmtiles
```

!!! warning

    `app_pmtiles_ext.py` makes the server fetch any `http(s)://` or `s3://` URL a user sends. Don't expose it publicly without restricting the allowed hosts or buckets.

### Differences with the other backends

- **Tiles only**: `/collections/{collectionId}/items` and `/collections/{collectionId}/items/{itemId}` return `501 Not Implemented`. The example applications turn off the default tiles viewer (`with_tiles_viewer=False` / `with_viewer=False`) and add the `viewerExtension` instead.
- **TileMatrixSet**: archives are assumed to be in `WebMercatorQuad`. Requests for other TileMatrixSets return `400 Bad Request`. In a PMTiles-only application, set `supported_tms` to `WebMercatorQuad` only so the other TileMatrixSets aren't listed.
- **Tile type**: only vector (`MVT`) archives are supported.
- **Tile parameters**: tiles aren't generated, so the tile query parameters (`filter`, `properties`, `datetime`, `geom`, `dt`, `limit`, function parameters, ...) are ignored: a Python warning is emitted when one is set. `TIPG_MAX_FEATURES_PER_TILE`, `TIPG_TILE_BUFFER` and `TIPG_TILE_RESOLUTION` don't apply either.
- **Compression**: tiles are returned as stored in the archive, with a `Content-Encoding` header matching the archive's tile compression (`gzip`, `br`, `zstd`).
- **Empty tiles**: tiles missing from the archive return `204 No Content`.
- **Zoom levels**: the archive's `minzoom`/`maxzoom` aren't used: the TileJSON zoom levels come from the TileMatrixSet defaults (`TIPG_DEFAULT_MINZOOM`/`TIPG_DEFAULT_MAXZOOM`, or the `minzoom`/`maxzoom` query parameters), and tiles outside of the archive's zoom levels return `204`.
- **Layers**: the TileJSON and StyleJSON `vector_layers` come from the archive metadata (`vector_layers`), as written by the tool that created the archive. `TIPG_SET_MVT_LAYERNAME` doesn't apply.
- **Extent and CRS**: the spatial extent is the archive header `bounds` (`CRS84`). The collection `crs` is `EPSG:3857`, and collections have no temporal extent and no properties.
