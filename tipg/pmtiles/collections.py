"""tipg PMTiles collection models."""

from __future__ import annotations

import asyncio
import warnings
from functools import cached_property
from typing import Any, Awaitable, Callable

from async_pmtiles import PMTilesReader
from morecantile import Tile, TileMatrixSet
from pydantic import ConfigDict, InstanceOf
from starlette.exceptions import HTTPException
from starlette.responses import Response

from ..collections import Collection, Column, ItemList, Srid
from ..model import Extent
from ..resources.enums import MediaType
from .settings import PMTilesCatalogSettings


class PMTilesCollection(Collection):
    """Model for PMTiles source.

    The PMTiles reader (header + store) and the archive's `vector_layers` metadata are
    loaded once, when the collection is created, and re-used for every request.
    If the archive is replaced in place, the catalog must be refreshed.
    """

    pmtiles: InstanceOf[PMTilesReader]
    vector_layers: list[dict[str, Any]] = []

    model_config = ConfigDict(arbitrary_types_allowed=True)

    @cached_property
    def extent(self) -> Extent | None:
        """Return extent."""
        extent: dict[str, Any] = {}
        if bbox := self.bounds:
            extent["spatial"] = {
                "bbox": [bbox],
                "crs": "http://www.opengis.net/def/crs/OGC/1.3/CRS84",
            }

        if extent:
            return Extent(**extent)

        return None

    @cached_property
    def dt_bounds(self) -> list[str] | None:
        """Return temporal bounds from collection extent."""
        return None

    @property
    def crs(self):
        """Return crs of set geometry column."""
        return "http://www.opengis.net/def/crs/EPSG/0/3857"

    def get_geometry_column(self, name: str | None = None) -> Column | None:
        """Return the name of the first geometry column."""
        return Column(name="geometry", type="geometry")

    def _tag_geometry_literal(self, geom: Any, srid: Srid) -> Any:
        """Tag a cql2-json geometry literal, whose coordinates are already in
        ``srid``, with that CRS (returns a cql2-json function call node).

        Not applicable for PMTiles collections.
        """
        raise NotImplementedError(
            "Tagging geometry literals not implemented for PMTiles collections."
        )

    def _reproject_geometry_literal(self, geom: Any, srid: Srid) -> Any:
        """Reproject a EPSG:4326 cql2-json geometry literal to ``srid``
        (returns a cql2-json function call node).

        Not applicable for PMTiles collections.
        """
        raise NotImplementedError(
            "Reprojecting geometry literals not implemented for PMTiles collections."
        )

    @cached_property
    def bounds(self) -> list[float] | None:
        """Return spatial bounds from collection extent."""
        return list(self.pmtiles.bounds)

    async def get_vector_layers(
        self,
        set_mvt_layername: bool,
    ) -> list[dict[str, Any]]:
        """Return vector layers (from the archive metadata, cached at creation)."""
        return self.vector_layers

    async def features(self, **kwargs) -> ItemList:
        """Items from PMTiles.

        Not applicable for PMTiles collections.
        """
        raise NotImplementedError(
            "Features endpoint not implemented for PMTiles collections."
        )

    async def get_tile(
        self,
        *,
        tms: TileMatrixSet,
        tile: Tile,
        **kwargs,
    ) -> Response:  # type: ignore
        """Tile for PmTiles."""
        # NOTE: the factory always passes `properties_filter=[]` and `function_parameters={}`
        # so we only warn for parameters with an actual value.
        params = {k for k, v in (kwargs or {}).items() if v}
        if params:
            warnings.warn(
                "Parameter handling not implemented for PMTiles collections. Received parameters: "
                f"{params}",
                stacklevel=2,
            )

        # TODO: Check TMS support, assume they are in WebMercatorQuad
        if tms.id != "WebMercatorQuad":
            raise HTTPException(
                status_code=400,
                detail="Only WebMercatorQuad TMS is supported for PMTiles collections.",
            )

        tile_body = await self.pmtiles.get_tile(tile.x, tile.y, tile.z)
        if not tile_body:
            raise HTTPException(status_code=204, detail="Empty")

        headers: dict[str, str] = {}
        if self.pmtiles.tile_compression.value != 1:  # None
            compr = self.pmtiles.tile_compression.name.lower()
            compr = "br" if compr == "brotli" else compr
            headers["Content-Encoding"] = compr

        return Response(
            bytes(tile_body),
            media_type=MediaType[self.pmtiles.tile_type.name.lower()].value,
            headers=headers,
        )


async def pmtiles_get_collection_index(
    *,
    settings: PMTilesCatalogSettings | None = None,
    pmtiles_opener: Callable[[str], Awaitable[PMTilesReader]],
) -> list[Collection]:
    """Fetch Table and Functions index."""
    if not settings:
        # `sources` is loaded from the environment (`TIPG_PMTILES_SOURCES`)
        settings = PMTilesCatalogSettings()  # type: ignore[call-arg]

    async def _create_collection(name: str, path: str) -> Collection:
        pmtiles: PMTilesReader = await pmtiles_opener(path)
        assert pmtiles.tile_type.name == "MVT", (
            f"invalid tile type {pmtiles.tile_type}, expected MVT"
        )

        # NOTE: By specification, vector_layers should always be present in Vector Tiles PMTiles metadata
        metadata = await pmtiles.metadata()

        return PMTilesCollection(
            pmtiles=pmtiles,
            vector_layers=metadata.get("vector_layers", []),
            description=path,
            type="pmtiles",
            id=name,
            table=name,
        )

    return list(
        await asyncio.gather(
            *[_create_collection(name, path) for name, path in settings.sources.items()]
        )
    )
