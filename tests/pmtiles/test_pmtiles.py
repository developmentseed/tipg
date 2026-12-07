"""Test the PMTiles backend."""

import gzip

import mapbox_vector_tile
import pytest

from tipg.pmtiles import (
    PMTilesCatalogSettings,
    PMTilesCollection,
    pmtiles_get_collection_index,
)

from .conftest import RASTER_PMTILES, VECTOR_LAYERS, VECTOR_PMTILES, open_pmtiles


@pytest.mark.asyncio
async def test_collection_index():
    """Create collections from the archives header and metadata."""
    collections = await pmtiles_get_collection_index(
        settings=PMTilesCatalogSettings(sources={"pmtiles.vector": VECTOR_PMTILES}),
        pmtiles_opener=open_pmtiles,
    )
    assert len(collections) == 1

    collection = collections[0]
    assert isinstance(collection, PMTilesCollection)
    assert collection.id == "pmtiles.vector"
    assert collection.type == "pmtiles"
    assert collection.bounds == [-10.0, -5.0, 10.0, 5.0]
    assert collection.vector_layers == VECTOR_LAYERS
    assert collection.crs == "http://www.opengis.net/def/crs/EPSG/0/3857"


@pytest.mark.asyncio
async def test_collection_index_not_mvt():
    """Only vector (MVT) archives are supported."""
    with pytest.raises(AssertionError, match="expected MVT"):
        await pmtiles_get_collection_index(
            settings=PMTilesCatalogSettings(sources={"pmtiles.raster": RASTER_PMTILES}),
            pmtiles_opener=open_pmtiles,
        )


def test_collections(pmtiles_app):
    """List PMTiles collections and their extent."""
    response = pmtiles_app.get("/collections")
    assert response.status_code == 200
    ids = [c["id"] for c in response.json()["collections"]]
    assert ids == ["pmtiles.vector"]

    response = pmtiles_app.get("/collections/pmtiles.vector")
    assert response.status_code == 200
    body = response.json()
    assert body["extent"]["spatial"]["bbox"] == [[-10.0, -5.0, 10.0, 5.0]]
    assert "temporal" not in body["extent"]


def test_tile(pmtiles_app):
    """Tiles are returned as stored in the archive."""
    response = pmtiles_app.get(
        "/collections/pmtiles.vector/tiles/WebMercatorQuad/1/1/1"
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/vnd.mapbox-vector-tile"
    assert response.headers["content-encoding"] == "gzip"

    # NOTE: the test client decodes the `gzip` content-encoding
    tile = mapbox_vector_tile.decode(response.content)
    assert tile["points"]["features"][0]["properties"] == {"name": "1-1-1"}

    # Raw body is the tile as stored in the archive (still compressed)
    with pmtiles_app.stream(
        "GET", "/collections/pmtiles.vector/tiles/WebMercatorQuad/1/1/1"
    ) as response:
        raw = b"".join(response.iter_raw())
    assert mapbox_vector_tile.decode(gzip.decompress(raw)) == tile


def test_tile_empty(pmtiles_app):
    """Tiles missing from the archive return 204."""
    response = pmtiles_app.get(
        "/collections/pmtiles.vector/tiles/WebMercatorQuad/1/0/1"
    )
    assert response.status_code == 204

    # outside of the archive zoom levels
    response = pmtiles_app.get(
        "/collections/pmtiles.vector/tiles/WebMercatorQuad/5/0/0"
    )
    assert response.status_code == 204


def test_tile_parameters(pmtiles_app):
    """Tile parameters are ignored, with a warning."""
    with pytest.warns(UserWarning, match="Parameter handling not implemented"):
        response = pmtiles_app.get(
            "/collections/pmtiles.vector/tiles/WebMercatorQuad/0/0/0",
            params={"limit": 1},
        )
    assert response.status_code == 200


def test_tile_tms(pmtiles_app):
    """Only the WebMercatorQuad TileMatrixSet is supported."""
    response = pmtiles_app.get("/collections/pmtiles.vector/tiles/WorldCRS84Quad/0/0/0")
    assert response.status_code == 400


def test_tilejson(pmtiles_app):
    """TileJSON vector_layers come from the archive metadata."""
    response = pmtiles_app.get(
        "/collections/pmtiles.vector/tiles/WebMercatorQuad/tilejson.json"
    )
    assert response.status_code == 200
    body = response.json()
    assert body["vector_layers"] == VECTOR_LAYERS
    assert body["bounds"] == [-10.0, -5.0, 10.0, 5.0]


def test_items(pmtiles_app):
    """Features endpoints are not implemented."""
    response = pmtiles_app.get("/collections/pmtiles.vector/items")
    assert response.status_code == 501
