"""Diff Tool utility operations mixin."""

from __future__ import annotations

from typing import TYPE_CHECKING

from python_sbb_polarion.core.annotations import restapi_endpoint
from python_sbb_polarion.extensions._base import BaseMixin


if TYPE_CHECKING:
    from requests import Response

    from python_sbb_polarion.types import JsonDict, JsonList


class UtilityMixin(BaseMixin):
    """Utility operations for spaces, documents, work items, and extension info."""

    # =========================================================================
    # Projects
    # =========================================================================

    @restapi_endpoint(
        method="GET",
        path="/api/projects",
    )
    def get_projects(self) -> Response:
        """Gets list of projects accessible to the current user

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/projects"
        return self.polarion_connection.api_request_get(url)

    @restapi_endpoint(
        method="POST",
        path="/api/projects/duplicate",
        body_param="data",
    )
    def create_project_duplicate(self, data: JsonDict | None = None) -> Response:
        """Post request to create duplicate of given project

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/projects/duplicate"
        if data is not None:
            return self.polarion_connection.api_request_post(url, data=data)
        return self.polarion_connection.api_request_post(url)

    @restapi_endpoint(
        method="GET",
        path="/api/projects/duplicate/jobs",
    )
    def get_duplication_jobs(self) -> Response:
        """Gets list of project duplication jobs

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/projects/duplicate/jobs"
        return self.polarion_connection.api_request_get(url)

    # =========================================================================
    # Spaces and Documents
    # =========================================================================

    @restapi_endpoint(
        method="GET",
        path="/api/projects/{projectId}/spaces",
        path_params={
            "projectId": "project_id",
        },
        required_params=["projectId"],
    )
    def get_spaces(self, project_id: str) -> Response:
        """Gets list of spaces (folders) located in specified project

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/projects/{project_id}/spaces"
        return self.polarion_connection.api_request_get(url)

    @restapi_endpoint(
        method="GET",
        path="/api/projects/{projectId}/spaces/{spaceId}/documents",
        path_params={
            "projectId": "project_id",
            "spaceId": "space_id",
        },
        required_params=["projectId", "spaceId"],
    )
    def get_documents_in_space(self, project_id: str, space_id: str) -> Response:
        """Gets list of documents located in specified space of specified project

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/projects/{project_id}/spaces/{space_id}/documents"
        return self.polarion_connection.api_request_get(url)

    @restapi_endpoint(
        method="GET",
        path="/api/projects/{projectId}/spaces/{spaceId}/documents/{docName}/revisions",
        path_params={
            "projectId": "project_id",
            "spaceId": "space_id",
            "docName": "document_name",
        },
        required_params=["projectId", "spaceId", "docName"],
    )
    def get_document_revisions(self, project_id: str, space_id: str, document_name: str) -> Response:
        """Gets list of revisions for the document located in specified space of specified project

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/projects/{project_id}/spaces/{space_id}/documents/{document_name}/revisions"
        return self.polarion_connection.api_request_get(url)

    @restapi_endpoint(
        method="POST",
        path="/api/projects/{projectId}/spaces/{spaceId}/documents/{documentName}/duplicate",
        path_params={
            "projectId": "project_id",
            "spaceId": "space_id",
            "documentName": "document_name",
        },
        query_params={
            "revision": "revision",
        },
        body_param="data",
        required_params=["projectId", "spaceId", "documentName", "__request_body__"],
    )
    def create_document_duplicate(self, project_id: str, space_id: str, document_name: str, data: JsonDict, revision: str | None = None) -> Response:
        """Post request to create duplicate of given document

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/projects/{project_id}/spaces/{space_id}/documents/{document_name}/duplicate"
        params: dict[str, str] = {}
        if revision:
            params["revision"] = revision
        return self.polarion_connection.api_request_post(url, params=params or None, data=data)

    # =========================================================================
    # Work Item Fields and Statuses
    # =========================================================================

    @restapi_endpoint(
        method="GET",
        path="/api/projects/{projectId}/document-fields",
        path_params={
            "projectId": "project_id",
        },
        required_params=["projectId"],
    )
    def get_all_document_fields(self, project_id: str) -> Response:
        """Gets list of all custom fields configured for documents of all types in specified project

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/projects/{project_id}/document-fields"
        return self.polarion_connection.api_request_get(url)

    @restapi_endpoint(
        method="GET",
        path="/api/projects/{projectId}/workitem-fields",
        path_params={
            "projectId": "project_id",
        },
        required_params=["projectId"],
    )
    def get_all_workitem_fields(self, project_id: str) -> Response:
        """Gets full list of all general and custom fields configured for all kind of work items in specified project

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/projects/{project_id}/workitem-fields"
        return self.polarion_connection.api_request_get(url)

    @restapi_endpoint(
        method="GET",
        path="/api/projects/{projectId}/workitem-statuses",
        path_params={
            "projectId": "project_id",
        },
        required_params=["projectId"],
    )
    def get_all_workitem_statuses(self, project_id: str) -> Response:
        """Gets list of all statuses configured for all kind of work items in specified project

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/projects/{project_id}/workitem-statuses"
        return self.polarion_connection.api_request_get(url)

    @restapi_endpoint(
        method="GET",
        path="/api/projects/{projectId}/hyperlink-roles",
        path_params={
            "projectId": "project_id",
        },
        required_params=["projectId"],
    )
    def get_all_hyperlink_roles(self, project_id: str) -> Response:
        """Gets list of all hyperlink roles configured in specified project

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/projects/{project_id}/hyperlink-roles"
        return self.polarion_connection.api_request_get(url)

    @restapi_endpoint(
        method="GET",
        path="/api/projects/{projectId}/linked-workitem-roles",
        path_params={
            "projectId": "project_id",
        },
        required_params=["projectId"],
    )
    def get_all_linked_workitem_roles(self, project_id: str) -> Response:
        """Gets list of all linked workitem roles configured in specified project

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/projects/{project_id}/linked-workitem-roles"
        return self.polarion_connection.api_request_get(url)

    # =========================================================================
    # Queue Statistics
    # =========================================================================

    @restapi_endpoint(
        method="POST",
        path="/api/queueStatistics",
        body_param="data",
    )
    def receive_queue_statistics(self, data: JsonDict | None = None) -> Response:
        """Gets queue statistics

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/queueStatistics"
        if data is not None:
            return self.polarion_connection.api_request_post(url, data=data)
        return self.polarion_connection.api_request_post(url)

    @restapi_endpoint(
        method="DELETE",
        path="/api/queueStatistics",
    )
    def clear_queue_statistics(self) -> Response:
        """Clears queue statistics

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/queueStatistics"
        return self.polarion_connection.api_request_delete(url)

    # =========================================================================
    # Extension Info
    # =========================================================================

    @restapi_endpoint(
        method="GET",
        path="/api/communication/settings",
    )
    def get_communication_settings(self) -> Response:
        """Gets communication settings

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/communication/settings"
        return self.polarion_connection.api_request_get(url)

    @restapi_endpoint(
        method="GET",
        path="/api/extension/info",
    )
    def get_extension_info(self) -> Response:
        """Gets extension information

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/extension/info"
        return self.polarion_connection.api_request_get(url)

    # =========================================================================
    # Search
    # =========================================================================

    @restapi_endpoint(
        method="GET",
        path="/api/projects/{projectId}/collections/search",
        path_params={
            "projectId": "project_id",
        },
        query_params={
            "query": "query",
            "page": "page",
            "recordsPerPage": "records_per_page",
        },
        required_params=["projectId"],
        response_type="json",
    )
    def search_collections(self, project_id: str, query: str | None = None, page: int | None = None, records_per_page: int | None = None) -> Response:
        """Search collections of a project.

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/projects/{project_id}/collections/search"
        params: dict[str, str] = {}
        if query:
            params["query"] = query
        if page is not None:
            params["page"] = str(page)
        if records_per_page is not None:
            params["recordsPerPage"] = str(records_per_page)
        return self.polarion_connection.api_request_get(url, params=params or None)

    @restapi_endpoint(
        method="GET",
        path="/api/projects/{projectId}/workitems/search",
        path_params={
            "projectId": "project_id",
        },
        query_params={
            "query": "query",
            "sortBy": "sort_by",
            "page": "page",
            "recordsPerPage": "records_per_page",
        },
        required_params=["projectId"],
        response_type="json",
    )
    def search_work_items(self, project_id: str, query: str | None = None, sort_by: str | None = None, page: int | None = None, records_per_page: int | None = None) -> Response:
        """Search work items of a project.

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/projects/{project_id}/workitems/search"
        params: dict[str, str] = {}
        if query:
            params["query"] = query
        if sort_by:
            params["sortBy"] = sort_by
        if page is not None:
            params["page"] = str(page)
        if records_per_page is not None:
            params["recordsPerPage"] = str(records_per_page)
        return self.polarion_connection.api_request_get(url, params=params or None)

    @restapi_endpoint(
        method="GET",
        path="/api/projects/{projectId}/documents/search",
        path_params={
            "projectId": "project_id",
        },
        query_params={
            "query": "query",
            "page": "page",
            "recordsPerPage": "records_per_page",
        },
        required_params=["projectId"],
        response_type="json",
    )
    def search_documents(self, project_id: str, query: str | None = None, page: int | None = None, records_per_page: int | None = None) -> Response:
        """Search documents of a project, ordered by space and name.

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/projects/{project_id}/documents/search"
        params: dict[str, str] = {}
        if query:
            params["query"] = query
        if page is not None:
            params["page"] = str(page)
        if records_per_page is not None:
            params["recordsPerPage"] = str(records_per_page)
        return self.polarion_connection.api_request_get(url, params=params or None)

    @restapi_endpoint(
        method="POST",
        path="/api/projects/{projectId}/documents/resolve",
        path_params={
            "projectId": "project_id",
        },
        body_param="data",
        required_params=["projectId", "__request_body__"],
        response_type="json",
    )
    def check_documents(self, project_id: str, data: JsonList) -> Response:
        """Tell for each given document (spaceId and name) if it exists in the project and is readable.

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/projects/{project_id}/documents/resolve"
        return self.polarion_connection.api_request_post(url, data=data)

    @restapi_endpoint(
        method="GET",
        path="/api/projects/{projectId}/link-roles",
        path_params={
            "projectId": "project_id",
        },
        required_params=["projectId"],
        response_type="json",
    )
    def get_link_roles(self, project_id: str) -> Response:
        """Get link roles of a project.

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/projects/{project_id}/link-roles"
        return self.polarion_connection.api_request_get(url)

    @restapi_endpoint(
        method="GET",
        path="/api/queue/configuration-meta",
        response_type="json",
    )
    def get_queue_configuration_meta(self) -> Response:
        """Get the queue configuration metadata.

        Returns:
            Response: Response object from the API call
        """
        url: str = f"{self.rest_api_url}/queue/configuration-meta"
        return self.polarion_connection.api_request_get(url)
