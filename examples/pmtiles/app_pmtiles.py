"""tipg app with PMTiles backend, reading a remote PMTiles archive.

The PMTiles opener (`pmtiles_io.py`) needs `obstore`, `async-cache` and `httpx2`,
which are not part of the `tipg[pmtiles]` extra:

cd examples/pmtiles
uv run --group server --extra pmtiles uvicorn app_pmtiles:app

http://127.0.0.1:8000/collections/
http://127.0.0.1:8000/collections/pmtiles.test
http://127.0.0.1:8000/collections/pmtiles.test/viewer.html#6.28/40.165/-120.727

"""

import datetime
from contextlib import asynccontextmanager

from fastapi import FastAPI
from morecantile import TileMatrixSets
from morecantile import tms as default_tms
from pmtiles_io import open as open_pmtiles
from starlette.middleware.cors import CORSMiddleware
from starlette_cramjam.middleware import CompressionMiddleware

from tipg import __version__ as tipg_version
from tipg.collections import Catalog
from tipg.errors import DEFAULT_STATUS_CODES, add_exception_handlers
from tipg.extensions.viewer import viewerExtension
from tipg.factory import Endpoints
from tipg.middleware import CacheControlMiddleware
from tipg.openapi import _update_openapi
from tipg.pmtiles import (
    PMTilesCatalogSettings,
    pmtiles_get_collection_index,
)
from tipg.settings import APISettings

settings = APISettings()

# PMTiles collections only support the WebMercatorQuad TMS
supported_tms = TileMatrixSets({"WebMercatorQuad": default_tms.get("WebMercatorQuad")})


async def register_collection_catalog(
    app: FastAPI,
) -> None:
    """Register Table catalog."""
    collections = await pmtiles_get_collection_index(
        settings=PMTilesCatalogSettings(
            sources={
                # By default TiPG expect collection to be in form of <schema>.<name>
                "pmtiles.test": "https://r2-public.protomaps.com/protomaps-sample-datasets/cb_2018_us_zcta510_500k.pmtiles"
            }
        ),
        pmtiles_opener=open_pmtiles,
    )

    app.state.collection_catalog = Catalog(
        collections={col.id: col for col in [*collections]},
        last_updated=datetime.datetime.now(),
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """FastAPI Lifespan."""
    await register_collection_catalog(app)
    yield


app = FastAPI(
    title=settings.name,
    version=tipg_version,
    openapi_url="/api",
    docs_url="/api.html",
    lifespan=lifespan,
    root_path=settings.root_path,
)

# Fix OpenAPI response header for OGC Common compatibility
_update_openapi(app)

# PMTiles collections only provide tiles (no features/items endpoints)
ogc_api = Endpoints(
    title=settings.name,
    supported_tms=supported_tms,
    with_tiles_viewer=False,
    extensions=[
        viewerExtension(),
    ],
)
app.include_router(ogc_api.router)


# Set all CORS enabled origins
if settings.cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET"],
        allow_headers=["*"],
    )

app.add_middleware(
    CacheControlMiddleware,
    cachecontrol=settings.cachecontrol,
    exclude_path={r"^/healthz$", r"^/metrics$"},
)

app.add_middleware(CompressionMiddleware, compression_level=6)

add_exception_handlers(app, DEFAULT_STATUS_CODES)


@app.get(
    "/healthz",
    description="Health Check.",
    summary="Health Check.",
    operation_id="healthCheck",
    tags=["Health Check"],
)
def ping():
    """Health check."""
    return {"ping": "pong!"}
