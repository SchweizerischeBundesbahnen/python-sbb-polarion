"""Spaces operations mixin."""

from __future__ import annotations

from typing import TYPE_CHECKING

from python_sbb_polarion.core.annotations import restapi_endpoint
from python_sbb_polarion.core.polarion_api._base import PAGE_NUMBER, PAGE_SIZE, BaseMixin


if TYPE_CHECKING:
    from requests import Response

    from python_sbb_polarion.types import JsonDict, SparseFields


class SpacesMixin(BaseMixin):
    """Spaces operations.

    Provides methods for managing the Spaces of projects and of the repository level.
    New in Polarion 2612.
    """

    @restapi_endpoint(
        method="GET",
        path="/all/spaces",
        query_params={
            PAGE_SIZE: "page_size",
            PAGE_NUMBER: "page_number",
            "fields": "fields",
            "include": "include",
        },
        response_type="json",
    )
    def get_all_spaces(
        self,
        page_size: int | None = None,
        page_number: int | None = None,
        fields: SparseFields | None = None,
        include: str | None = None,
    ) -> Response:
        """Get the Spaces of all projects and of the repository level.

        Args:
            page_size: Number of items per page
            page_number: Page number (1-based)
            fields: JSON:API sparse fieldsets dict (e.g., {"spaces": "@all"})
            include: Include related resources

        Returns:
            Response: List of spaces from API
        """
        url: str = f"{self.base_url}/all/spaces"
        params: dict[str, str] = {}
        if page_size is not None:
            params[PAGE_SIZE] = str(page_size)
        if page_number is not None:
            params[PAGE_NUMBER] = str(page_number)
        self._add_sparse_fields(params, fields)
        if include:
            params["include"] = include
        return self.polarion_connection.api_request_get(url, params=params or None)

    # Project Spaces

    @restapi_endpoint(
        method="GET",
        path="/projects/{projectId}/spaces",
        path_params={
            "projectId": "project_id",
        },
        query_params={
            PAGE_SIZE: "page_size",
            PAGE_NUMBER: "page_number",
            "fields": "fields",
            "include": "include",
        },
        required_params=["projectId"],
        response_type="json",
    )
    def get_project_spaces(
        self,
        project_id: str,
        page_size: int | None = None,
        page_number: int | None = None,
        fields: SparseFields | None = None,
        include: str | None = None,
    ) -> Response:
        """Get the Spaces of a project.

        Args:
            project_id: Project identifier
            page_size: Number of items per page
            page_number: Page number (1-based)
            fields: JSON:API sparse fieldsets dict (e.g., {"spaces": "@all"})
            include: Include related resources

        Returns:
            Response: List of spaces from API
        """
        url: str = f"{self.base_url}/projects/{project_id}/spaces"
        params: dict[str, str] = {}
        if page_size is not None:
            params[PAGE_SIZE] = str(page_size)
        if page_number is not None:
            params[PAGE_NUMBER] = str(page_number)
        self._add_sparse_fields(params, fields)
        if include:
            params["include"] = include
        return self.polarion_connection.api_request_get(url, params=params or None)

    @restapi_endpoint(
        method="POST",
        path="/projects/{projectId}/spaces",
        path_params={
            "projectId": "project_id",
        },
        body_param="data",
        required_params=["projectId", "__request_body__"],
        response_type="json",
    )
    def create_project_spaces(
        self,
        project_id: str,
        data: JsonDict,
    ) -> Response:
        """Create Spaces in a project.

        Args:
            project_id: Project identifier
            data: Spaces data in JSON:API format

        Returns:
            Response: Created spaces data from API
        """
        url: str = f"{self.base_url}/projects/{project_id}/spaces"
        return self.polarion_connection.api_request_post(url, data=data)

    @restapi_endpoint(
        method="DELETE",
        path="/projects/{projectId}/spaces",
        path_params={
            "projectId": "project_id",
        },
        body_param="data",
        required_params=["projectId", "__request_body__"],
        response_type="json",
    )
    def delete_project_spaces(
        self,
        project_id: str,
        data: JsonDict,
    ) -> Response:
        """Delete Spaces of a project.

        Args:
            project_id: Project identifier
            data: Spaces to delete in JSON:API format

        Returns:
            Response: Deletion result from API
        """
        url: str = f"{self.base_url}/projects/{project_id}/spaces"
        return self.polarion_connection.api_request_delete(url, data=data)

    @restapi_endpoint(
        method="GET",
        path="/projects/{projectId}/spaces/{spaceId}",
        path_params={
            "projectId": "project_id",
            "spaceId": "space_id",
        },
        query_params={
            "fields": "fields",
            "include": "include",
        },
        required_params=["projectId", "spaceId"],
        response_type="json",
    )
    def get_project_space(
        self,
        project_id: str,
        space_id: str,
        fields: SparseFields | None = None,
        include: str | None = None,
    ) -> Response:
        """Get a Space of a project.

        Args:
            project_id: Project identifier
            space_id: Space identifier
            fields: JSON:API sparse fieldsets dict (e.g., {"spaces": "@all"})
            include: Include related resources

        Returns:
            Response: Space data from API
        """
        url: str = f"{self.base_url}/projects/{project_id}/spaces/{space_id}"
        params: dict[str, str] = {}
        self._add_sparse_fields(params, fields)
        if include:
            params["include"] = include
        return self.polarion_connection.api_request_get(url, params=params or None)

    @restapi_endpoint(
        method="PATCH",
        path="/projects/{projectId}/spaces/{spaceId}",
        path_params={
            "projectId": "project_id",
            "spaceId": "space_id",
        },
        body_param="data",
        required_params=["projectId", "spaceId", "__request_body__"],
        response_type="json",
    )
    def update_project_space(
        self,
        project_id: str,
        space_id: str,
        data: JsonDict,
    ) -> Response:
        """Update a Space of a project.

        Args:
            project_id: Project identifier
            space_id: Space identifier
            data: Space data in JSON:API format

        Returns:
            Response: Update result from API
        """
        url: str = f"{self.base_url}/projects/{project_id}/spaces/{space_id}"
        return self.polarion_connection.api_request_patch(url, data=data)

    @restapi_endpoint(
        method="DELETE",
        path="/projects/{projectId}/spaces/{spaceId}",
        path_params={
            "projectId": "project_id",
            "spaceId": "space_id",
        },
        required_params=["projectId", "spaceId"],
        response_type="json",
    )
    def delete_project_space(
        self,
        project_id: str,
        space_id: str,
    ) -> Response:
        """Delete a Space of a project.

        Args:
            project_id: Project identifier
            space_id: Space identifier

        Returns:
            Response: Deletion result from API
        """
        url: str = f"{self.base_url}/projects/{project_id}/spaces/{space_id}"
        return self.polarion_connection.api_request_delete(url)

    # Repository Spaces

    @restapi_endpoint(
        method="GET",
        path="/spaces",
        query_params={
            PAGE_SIZE: "page_size",
            PAGE_NUMBER: "page_number",
            "fields": "fields",
            "include": "include",
        },
        response_type="json",
    )
    def get_repository_spaces(
        self,
        page_size: int | None = None,
        page_number: int | None = None,
        fields: SparseFields | None = None,
        include: str | None = None,
    ) -> Response:
        """Get the Spaces of the repository level.

        Args:
            page_size: Number of items per page
            page_number: Page number (1-based)
            fields: JSON:API sparse fieldsets dict (e.g., {"spaces": "@all"})
            include: Include related resources

        Returns:
            Response: List of spaces from API
        """
        url: str = f"{self.base_url}/spaces"
        params: dict[str, str] = {}
        if page_size is not None:
            params[PAGE_SIZE] = str(page_size)
        if page_number is not None:
            params[PAGE_NUMBER] = str(page_number)
        self._add_sparse_fields(params, fields)
        if include:
            params["include"] = include
        return self.polarion_connection.api_request_get(url, params=params or None)

    @restapi_endpoint(
        method="POST",
        path="/spaces",
        body_param="data",
        required_params=["__request_body__"],
        response_type="json",
    )
    def create_repository_spaces(
        self,
        data: JsonDict,
    ) -> Response:
        """Create Spaces on the repository level.

        Args:
            data: Spaces data in JSON:API format

        Returns:
            Response: Created spaces data from API
        """
        url: str = f"{self.base_url}/spaces"
        return self.polarion_connection.api_request_post(url, data=data)

    @restapi_endpoint(
        method="DELETE",
        path="/spaces",
        body_param="data",
        required_params=["__request_body__"],
        response_type="json",
    )
    def delete_repository_spaces(
        self,
        data: JsonDict,
    ) -> Response:
        """Delete Spaces of the repository level.

        Args:
            data: Spaces to delete in JSON:API format

        Returns:
            Response: Deletion result from API
        """
        url: str = f"{self.base_url}/spaces"
        return self.polarion_connection.api_request_delete(url, data=data)

    @restapi_endpoint(
        method="GET",
        path="/spaces/{spaceId}",
        path_params={
            "spaceId": "space_id",
        },
        query_params={
            "fields": "fields",
            "include": "include",
        },
        required_params=["spaceId"],
        response_type="json",
    )
    def get_repository_space(
        self,
        space_id: str,
        fields: SparseFields | None = None,
        include: str | None = None,
    ) -> Response:
        """Get a Space of the repository level.

        Args:
            space_id: Space identifier
            fields: JSON:API sparse fieldsets dict (e.g., {"spaces": "@all"})
            include: Include related resources

        Returns:
            Response: Space data from API
        """
        url: str = f"{self.base_url}/spaces/{space_id}"
        params: dict[str, str] = {}
        self._add_sparse_fields(params, fields)
        if include:
            params["include"] = include
        return self.polarion_connection.api_request_get(url, params=params or None)

    @restapi_endpoint(
        method="PATCH",
        path="/spaces/{spaceId}",
        path_params={
            "spaceId": "space_id",
        },
        body_param="data",
        required_params=["spaceId", "__request_body__"],
        response_type="json",
    )
    def update_repository_space(
        self,
        space_id: str,
        data: JsonDict,
    ) -> Response:
        """Update a Space of the repository level.

        Args:
            space_id: Space identifier
            data: Space data in JSON:API format

        Returns:
            Response: Update result from API
        """
        url: str = f"{self.base_url}/spaces/{space_id}"
        return self.polarion_connection.api_request_patch(url, data=data)

    @restapi_endpoint(
        method="DELETE",
        path="/spaces/{spaceId}",
        path_params={
            "spaceId": "space_id",
        },
        required_params=["spaceId"],
        response_type="json",
    )
    def delete_repository_space(
        self,
        space_id: str,
    ) -> Response:
        """Delete a Space of the repository level.

        Args:
            space_id: Space identifier

        Returns:
            Response: Deletion result from API
        """
        url: str = f"{self.base_url}/spaces/{space_id}"
        return self.polarion_connection.api_request_delete(url)
