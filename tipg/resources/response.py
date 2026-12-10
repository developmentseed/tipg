"""tipg custom responses."""

from typing import Any

from pydantic_core import to_json

from starlette.responses import JSONResponse as _JSONResponse


def _fallback(obj: Any) -> None:
    """Serialize types pydantic-core does not know about as `null`."""
    return None


def jsonDumps(content: Any) -> bytes:
    """Serialize content to JSON bytes using pydantic-core.

    datetime/date/time are encoded as ISO 8601 strings, Decimal and UUID as strings,
    NaN/Infinity as `null` and unknown types as `null`.
    """
    return to_json(content, inf_nan_mode="null", fallback=_fallback)


class JSONResponse(_JSONResponse):
    """JSON Response using pydantic-core serializer."""

    def render(self, content: Any) -> bytes:
        """Render the content into a JSON response."""
        return jsonDumps(content)


class GeoJSONResponse(JSONResponse):
    """GeoJSON Response"""

    media_type = "application/geo+json"


class SchemaJSONResponse(JSONResponse):
    """Schema Response"""

    media_type = "application/schema+json"
