"""PMTiles backend test fixtures."""

import datetime
import os
from contextlib import asynccontextmanager

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

pytest.importorskip("async_pmtiles")

from async_pmtiles import PMTilesReader  # noqa: E402

from tipg.collections import Catalog  # noqa: E402
from tipg.pmtiles import (  # noqa: E402
    PMTilesCatalogSettings,
    pmtiles_get_collection_index,
)

FIXTURES_DIR = os.path.join(os.path.dirname(__file__), "..", "fixtures", "pmtiles")

# `vector.pmtiles`: gzip compressed MVT tiles 0/0/0, 1/0/0 and 1/1/1, each with one
# point in a `points` layer, named after the tile index (e.g `1-1-1`).
# Bounds: [-10, -5, 10, 5].
# `raster.pmtiles`: one PNG tile (0/0/0).
VECTOR_PMTILES = os.path.join(FIXTURES_DIR, "vector.pmtiles")
RASTER_PMTILES = os.path.join(FIXTURES_DIR, "raster.pmtiles")

VECTOR_LAYERS = [
    {
        "id": "points",
        "fields": {"name": "String"},
        "minzoom": 0,
        "maxzoom": 1,
    }
]


class LocalStore:
    """Minimal async store reading byte ranges from local files."""

    async def get_range_async(self, path: str, *, start: int, length: int) -> bytes:
        """Read a byte range."""
        with open(path, "rb") as f:
            f.seek(start)
            return f.read(length)


async def open_pmtiles(path: str) -> PMTilesReader:
    """Open a local PMTiles archive."""
    return await PMTilesReader.open(path, store=LocalStore())


@pytest.fixture
def pmtiles_app():
    """PMTiles-only TiPg app."""
    # NOTE: imported here (not at module level) so module-level settings are
    # read after the environment set by the PostgreSQL test fixtures.
    from tipg.errors import DEFAULT_STATUS_CODES, add_exception_handlers
    from tipg.factory import Endpoints

    settings = PMTilesCatalogSettings(sources={"pmtiles.vector": VECTOR_PMTILES})

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        collections = await pmtiles_get_collection_index(
            settings=settings,
            pmtiles_opener=open_pmtiles,
        )
        app.state.collection_catalog = Catalog(
            collections={col.id: col for col in collections},
            last_updated=datetime.datetime.now(),
        )
        yield

    app = FastAPI(lifespan=lifespan)
    app.include_router(Endpoints(title="TiPg PMTiles").router)
    add_exception_handlers(app, DEFAULT_STATUS_CODES)

    with TestClient(app) as client:
        yield client
