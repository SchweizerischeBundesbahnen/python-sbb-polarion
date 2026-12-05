"""Toolbar appearance mixin for extensions that expose /api/appearance.

The exporters draw their toolbar buttons themselves and read from this
endpoint which buttons to draw. It is a separate mixin, like RolesMixin,
so that only extensions with the endpoint carry its annotation.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from python_sbb_polarion.core.annotations import restapi_endpoint
from python_sbb_polarion.extensions._base._mixin import BaseMixin


if TYPE_CHECKING:
    from requests import Response


class ToolbarAppearanceMixin(BaseMixin):
    """Read the toolbar appearance of an extension."""

    @restapi_endpoint(
        method="GET",
        path="/api/appearance",
        query_params={
            "projectId": "project_id",
        },
        required_params=[],
        response_type="json",
    )
    def get_toolbar_appearance(self, project_id: str | None = None) -> Response:
        """Get which toolbar buttons to display, and whether the current user may export.

        Args:
            project_id: Project to read the appearance of, None for the global scope

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/appearance"
        params: dict[str, str] = {}
        if project_id:
            params["projectId"] = project_id
        return self.polarion_connection.api_request_get(url, params=params or None)
