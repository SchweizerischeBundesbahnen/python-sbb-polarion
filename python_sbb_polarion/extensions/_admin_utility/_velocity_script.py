"""Admin Utility Velocity scripts mixin."""

from __future__ import annotations

from typing import TYPE_CHECKING

from python_sbb_polarion.core.annotations import restapi_endpoint
from python_sbb_polarion.extensions._base import BaseMixin
from python_sbb_polarion.types import Header, MediaType


if TYPE_CHECKING:
    from requests import Response


class VelocityScriptMixin(BaseMixin):
    """Files in the Velocity scripts folders. LiveReport pages load these files with #parse and #include.

    Without ``project_id`` the methods use the global folder ``/.polarion/pages/scripts/velocity/``.
    With ``project_id`` they use the same folder in this project.
    """

    @restapi_endpoint(
        method="GET",
        path="/api/velocity-scripts",
        query_params={
            "projectId": "project_id",
        },
        response_type="json",
    )
    def get_velocity_scripts(self, project_id: str | None = None) -> Response:
        """Get sorted file names in a Velocity scripts folder

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/velocity-scripts"
        params: dict[str, str] = {}
        if project_id:
            params["projectId"] = project_id
        return self.polarion_connection.api_request_get(url, params=params or None)

    @restapi_endpoint(
        method="GET",
        path="/api/velocity-scripts/{name}",
        path_params={
            "name": "name",
        },
        query_params={
            "projectId": "project_id",
        },
        required_params=["name"],
        response_type="text",
    )
    def get_velocity_script(self, name: str, project_id: str | None = None) -> Response:
        """Get the content of a Velocity script

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/velocity-scripts/{name}"
        headers: dict[str, str] = {
            Header.ACCEPT: MediaType.PLAIN,
        }
        params: dict[str, str] = {}
        if project_id:
            params["projectId"] = project_id
        return self.polarion_connection.api_request_get(url, headers=headers, params=params or None)

    @restapi_endpoint(
        method="PUT",
        path="/api/velocity-scripts/{name}",
        path_params={
            "name": "name",
        },
        query_params={
            "projectId": "project_id",
        },
        body_param="content",
        required_params=["name"],
    )
    def save_velocity_script(self, name: str, content: str, project_id: str | None = None) -> Response:
        """Create or replace a Velocity script: 201 if the file is new, 204 if it is replaced

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/velocity-scripts/{name}"
        headers: dict[str, str] = {
            Header.CONTENT_TYPE: MediaType.PLAIN,
        }
        params: dict[str, str] = {}
        if project_id:
            params["projectId"] = project_id
        return self.polarion_connection.api_request_put(url, headers=headers, params=params or None, payload=content.encode("utf-8"))

    @restapi_endpoint(
        method="DELETE",
        path="/api/velocity-scripts/{name}",
        path_params={
            "name": "name",
        },
        query_params={
            "projectId": "project_id",
        },
        required_params=["name"],
    )
    def delete_velocity_script(self, name: str, project_id: str | None = None) -> Response:
        """Delete a Velocity script

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/velocity-scripts/{name}"
        params: dict[str, str] = {}
        if project_id:
            params["projectId"] = project_id
        return self.polarion_connection.api_request_delete(url, params=params or None)
