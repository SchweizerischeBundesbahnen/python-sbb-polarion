"""Unit tests for TestContainersHelper."""

from __future__ import annotations

import os
import pathlib
import shutil
import tempfile
import unittest
import zoneinfo
from http import HTTPStatus
from typing import TYPE_CHECKING
from unittest.mock import Mock, patch

import docker
import docker.errors

from python_sbb_polarion.extensions.admin_utility import PolarionAdminUtilityApi
from python_sbb_polarion.testing.testcontainers_helper import (
    INITIAL_LOGIN,
    WEASYPRINT_NETWORK,
    ArtifactInfo,
    ContainerSetupError,
    MavenError,
    PolarionContainerParameters,
    PolarionStartupError,
    TestContainersHelper,
)
from python_sbb_polarion.types import MediaType


if TYPE_CHECKING:
    from unittest.mock import _patch


# The initial value the Secrets Manager of a started container holds, and one given from outside the run
GENERATED_VALUE: str = "generated-initial-value"
OUTSIDE_VALUE: str = "given-from-outside"


class TestExceptionClasses(unittest.TestCase):
    """Test custom exception classes."""

    def test_container_setup_error(self) -> None:
        """Test ContainerSetupError can be raised and caught."""
        # Act & Assert
        with self.assertRaises(ContainerSetupError) as context:
            raise ContainerSetupError("Container setup failed")

        self.assertEqual(str(context.exception), "Container setup failed")
        self.assertIsInstance(context.exception, Exception)

    def test_polarion_startup_error(self) -> None:
        """Test PolarionStartupError can be raised and caught."""
        # Act & Assert
        with self.assertRaises(PolarionStartupError) as context:
            raise PolarionStartupError("Polarion failed to start")

        self.assertEqual(str(context.exception), "Polarion failed to start")
        self.assertIsInstance(context.exception, Exception)

    def test_maven_error(self) -> None:
        """Test MavenError can be raised and caught."""
        # Act & Assert
        with self.assertRaises(MavenError) as context:
            raise MavenError("Maven command failed")

        self.assertEqual(str(context.exception), "Maven command failed")
        self.assertIsInstance(context.exception, Exception)


class TestArtifactInfo(unittest.TestCase):
    """Test ArtifactInfo dataclass."""

    def test_artifact_info_creation(self) -> None:
        """Test ArtifactInfo dataclass creation."""
        # Act
        artifact = ArtifactInfo(group_id="com.example", artifact_id="my-artifact", version="1.0.0")

        # Assert
        self.assertEqual(artifact.group_id, "com.example")
        self.assertEqual(artifact.artifact_id, "my-artifact")
        self.assertEqual(artifact.version, "1.0.0")


class TestPolarionContainerParameters(unittest.TestCase):
    """Test PolarionContainerParameters dataclass."""

    def test_polarion_container_parameters_creation(self) -> None:
        """Test PolarionContainerParameters dataclass creation."""
        # Arrange
        artifacts: list[ArtifactInfo] = [ArtifactInfo("group", "artifact", "1.0")]

        # Act
        params: PolarionContainerParameters = PolarionContainerParameters(
            polarion_image_name="polarion:latest",
            weasyprint_service_image_name="weasyprint:latest",
            extension_version="2.0.0",
            additional_bundles=artifacts,
            admin_utility_version="4.0.1",
            test_data_version="4.1.0",
        )

        # Assert
        self.assertEqual(params.polarion_image_name, "polarion:latest")
        self.assertEqual(params.weasyprint_service_image_name, "weasyprint:latest")
        self.assertEqual(params.extension_version, "2.0.0")
        self.assertEqual(params.additional_bundles, artifacts)
        self.assertEqual(params.admin_utility_version, "4.0.1")
        self.assertEqual(params.test_data_version, "4.1.0")


class TestTestContainersHelperGetParameter(unittest.TestCase):
    """Test TestContainersHelper.get_parameter method."""

    @patch.dict("os.environ", {"TEST_VAR": "env_value"})
    def test_get_parameter_from_env(self) -> None:
        """Test get_parameter returns environment variable when available."""
        # Act
        result: str | None = TestContainersHelper.get_parameter("TEST_VAR", "arg_value")

        # Assert
        self.assertEqual(result, "env_value")

    @patch.dict("os.environ", {}, clear=True)
    def test_get_parameter_from_arg(self) -> None:
        """Test get_parameter returns argument when env variable not available."""
        # Act
        result: str | None = TestContainersHelper.get_parameter("TEST_VAR", "arg_value")

        # Assert
        self.assertEqual(result, "arg_value")

    @patch.dict("os.environ", {}, clear=True)
    def test_get_parameter_returns_none(self) -> None:
        """Test get_parameter returns None when both env and arg are None."""
        # Act
        result: str | None = TestContainersHelper.get_parameter("TEST_VAR", None)

        # Assert
        self.assertIsNone(result)


class TestTestContainersHelperParseAdditionalBundles(unittest.TestCase):
    """Test TestContainersHelper.parse_additional_bundles method."""

    def test_parse_additional_bundles_single(self) -> None:
        """Test parse_additional_bundles with single bundle."""
        # Act
        result: list[ArtifactInfo] | None = TestContainersHelper.parse_additional_bundles("com.example:artifact:1.0.0")

        # Assert
        self.assertIsNotNone(result)
        assert result is not None  # Type narrowing
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].group_id, "com.example")
        self.assertEqual(result[0].artifact_id, "artifact")
        self.assertEqual(result[0].version, "1.0.0")

    def test_parse_additional_bundles_multiple(self) -> None:
        """Test parse_additional_bundles with multiple bundles."""
        # Act
        result: list[ArtifactInfo] | None = TestContainersHelper.parse_additional_bundles("com.example:artifact1:1.0.0,org.test:artifact2:2.0.0")

        # Assert
        self.assertIsNotNone(result)
        assert result is not None  # Type narrowing
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0].group_id, "com.example")
        self.assertEqual(result[0].artifact_id, "artifact1")
        self.assertEqual(result[0].version, "1.0.0")
        self.assertEqual(result[1].group_id, "org.test")
        self.assertEqual(result[1].artifact_id, "artifact2")
        self.assertEqual(result[1].version, "2.0.0")

    def test_parse_additional_bundles_none(self) -> None:
        """Test parse_additional_bundles with None input."""
        # Act
        result: list[ArtifactInfo] | None = TestContainersHelper.parse_additional_bundles(None)

        # Assert
        self.assertIsNone(result)


class TestTestContainersHelperGetMavenLocation(unittest.TestCase):
    """Test TestContainersHelper.get_maven_location method."""

    @patch("python_sbb_polarion.testing.testcontainers_helper.shutil.which")
    def test_get_maven_location_found(self, mock_which: Mock) -> None:
        """Test get_maven_location returns Maven path when found."""
        # Arrange
        mock_which.return_value = "/usr/local/bin/mvn"

        # Act
        result: str = TestContainersHelper.get_maven_location()

        # Assert
        self.assertEqual(result, "/usr/local/bin/mvn")
        mock_which.assert_called_once_with("mvn")

    @patch("python_sbb_polarion.testing.testcontainers_helper.shutil.which")
    def test_get_maven_location_not_found(self, mock_which: Mock) -> None:
        """Test get_maven_location raises MavenError when Maven not found."""
        # Arrange
        mock_which.return_value = None

        # Act & Assert
        with self.assertRaises(MavenError) as context:
            TestContainersHelper.get_maven_location()

        self.assertIn("Maven is not available", str(context.exception))


class TestTestContainersHelperGetLatestArtifactVersion(unittest.TestCase):
    """Test TestContainersHelper.get_latest_artifact_version method."""

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_maven_repo_location")
    @patch("python_sbb_polarion.testing.testcontainers_helper.pathlib.Path")
    def test_get_latest_artifact_version_sorts_correctly(self, mock_path_class: Mock, mock_get_repo: Mock) -> None:
        """Test get_latest_artifact_version returns highest version."""
        # Arrange
        mock_get_repo.return_value = "/home/user/.m2/repository"

        # Mock directory structure with items that have .name attribute
        mock_artifact_path = Mock()
        mock_item1: Mock
        mock_item2: Mock
        mock_item3: Mock
        mock_item4: Mock
        mock_item1, mock_item2, mock_item3, mock_item4 = Mock(), Mock(), Mock(), Mock()
        mock_item1.name, mock_item2.name, mock_item3.name, mock_item4.name = "1.0.0", "1.2.0", "2.0.0", "1.10.0"
        mock_artifact_path.iterdir.return_value = [mock_item1, mock_item2, mock_item3, mock_item4]

        # Mock Path to support chained / operations: Path(repo) / group / artifact
        mock_group_path = Mock()
        mock_group_path.__truediv__ = Mock(return_value=mock_artifact_path)

        mock_repo_path = Mock()
        mock_repo_path.__truediv__ = Mock(return_value=mock_group_path)
        mock_path_class.return_value = mock_repo_path

        # Act
        result: str = TestContainersHelper.get_latest_artifact_version("com.example", "artifact")

        # Assert
        self.assertEqual(result, "2.0.0")

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_maven_repo_location")
    @patch("python_sbb_polarion.testing.testcontainers_helper.pathlib.Path")
    def test_get_latest_artifact_version_handles_snapshot(self, mock_path_class: Mock, mock_get_repo: Mock) -> None:
        """Test get_latest_artifact_version handles SNAPSHOT versions."""
        # Arrange
        mock_get_repo.return_value = "/home/user/.m2/repository"

        # Mock directory structure with items that have .name attribute
        mock_artifact_path = Mock()
        mock_item1: Mock
        mock_item2: Mock
        mock_item3: Mock
        mock_item1, mock_item2, mock_item3 = Mock(), Mock(), Mock()
        mock_item1.name, mock_item2.name, mock_item3.name = "1.0.0", "2.0.0-SNAPSHOT", "1.5.0"
        mock_artifact_path.iterdir.return_value = [mock_item1, mock_item2, mock_item3]

        # Mock Path to support chained / operations: Path(repo) / group / artifact
        mock_group_path = Mock()
        mock_group_path.__truediv__ = Mock(return_value=mock_artifact_path)

        mock_repo_path = Mock()
        mock_repo_path.__truediv__ = Mock(return_value=mock_group_path)
        mock_path_class.return_value = mock_repo_path

        # Act
        result: str = TestContainersHelper.get_latest_artifact_version("com.example", "artifact")

        # Assert
        # "2.0.0-SNAPSHOT" should be first when sorted in reverse
        self.assertEqual(result, "2.0.0-SNAPSHOT")

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_maven_repo_location")
    @patch("python_sbb_polarion.testing.testcontainers_helper.pathlib.Path")
    def test_get_latest_artifact_version_filters_non_versions(self, mock_path_class: Mock, mock_get_repo: Mock) -> None:
        """Test get_latest_artifact_version filters out non-version directories."""
        # Arrange
        mock_get_repo.return_value = "/home/user/.m2/repository"

        # Mock directory structure with items that have .name attribute (including non-version items)
        mock_artifact_path = Mock()
        mock_item1: Mock
        mock_item2: Mock
        mock_item3: Mock
        mock_item4: Mock
        mock_item1, mock_item2, mock_item3, mock_item4 = Mock(), Mock(), Mock(), Mock()
        mock_item1.name, mock_item2.name, mock_item3.name, mock_item4.name = "1.0.0", "2.0.0", "maven-metadata.xml", "README"
        mock_artifact_path.iterdir.return_value = [mock_item1, mock_item2, mock_item3, mock_item4]

        # Mock Path to support chained / operations: Path(repo) / group / artifact
        mock_group_path = Mock()
        mock_group_path.__truediv__ = Mock(return_value=mock_artifact_path)

        mock_repo_path = Mock()
        mock_repo_path.__truediv__ = Mock(return_value=mock_group_path)
        mock_path_class.return_value = mock_repo_path

        # Act
        result: str = TestContainersHelper.get_latest_artifact_version("com.example", "artifact")

        # Assert
        self.assertEqual(result, "2.0.0")


class TestTestContainersHelperGetMavenRepoLocation(unittest.TestCase):
    """Test TestContainersHelper.get_maven_repo_location method."""

    @patch("python_sbb_polarion.testing.testcontainers_helper.subprocess.run")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_maven_location")
    @patch("python_sbb_polarion.testing.testcontainers_helper.pathlib.Path")
    def test_get_maven_repo_location_success(self, mock_path_class: Mock, mock_get_mvn: Mock, mock_run: Mock) -> None:
        """Test get_maven_repo_location returns repository path."""
        # Arrange
        mock_get_mvn.return_value = "/usr/local/bin/mvn"
        mock_result = Mock()
        mock_result.returncode = 0
        mock_result.stdout = "/home/user/.m2/repository\n"
        mock_run.return_value = mock_result

        mock_path = Mock()
        mock_path.expanduser.return_value = "/home/user/.m2/repository"
        mock_path_class.return_value = mock_path

        # Act
        result: str = TestContainersHelper.get_maven_repo_location()

        # Assert
        self.assertEqual(result, "/home/user/.m2/repository")
        mock_run.assert_called_once()
        # Verify the command contains the Maven executable
        call_args: tuple[tuple[object, ...], dict[str, object]] = mock_run.call_args
        self.assertIn("/usr/local/bin/mvn", call_args[0][0])  # ty: ignore[invalid-argument-type]

    @patch("python_sbb_polarion.testing.testcontainers_helper.subprocess.run")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_maven_location")
    def test_get_maven_repo_location_failure(self, mock_get_mvn: Mock, mock_run: Mock) -> None:
        """Test get_maven_repo_location raises MavenError on failure."""
        # Arrange
        mock_get_mvn.return_value = "/usr/local/bin/mvn"
        mock_result = Mock()
        mock_result.returncode = 1
        mock_run.return_value = mock_result

        # Act & Assert
        with self.assertRaises(MavenError) as context:
            TestContainersHelper.get_maven_repo_location()

        self.assertIn("Cannot determine local maven repository", str(context.exception))
        self.assertIn("code: 1", str(context.exception))


class TestTestContainersHelperCopyDependency(unittest.TestCase):
    """Test TestContainersHelper.copy_dependency method."""

    @patch("python_sbb_polarion.testing.testcontainers_helper.subprocess.run")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_maven_location")
    def test_copy_dependency_success_with_version(self, mock_get_mvn: Mock, mock_run: Mock) -> None:
        """Test copy_dependency successfully copies artifact with version."""
        # Arrange
        mock_get_mvn.return_value = "/usr/bin/mvn"
        mock_result = Mock()
        mock_result.returncode = 0
        mock_run.return_value = mock_result

        # Act
        TestContainersHelper.copy_dependency("/tmp/extensions", "com.example", "artifact", "1.0.0")

        # Assert
        mock_run.assert_called_once()
        call_args: list[str] = mock_run.call_args[0][0]
        self.assertIn("/usr/bin/mvn", call_args)
        self.assertIn("dependency:copy", call_args)
        self.assertIn("-Dartifact=com.example:artifact:1.0.0", call_args)
        self.assertIn("-DoutputDirectory=/tmp/extensions", call_args)

    @patch("python_sbb_polarion.testing.testcontainers_helper.subprocess.run")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_latest_artifact_version")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_maven_location")
    def test_copy_dependency_success_without_version(self, mock_get_mvn: Mock, mock_get_latest: Mock, mock_run: Mock) -> None:
        """Test copy_dependency gets latest version when version is None."""
        # Arrange
        mock_get_mvn.return_value = "/usr/bin/mvn"
        mock_get_latest.return_value = "2.0.0"
        mock_result = Mock()
        mock_result.returncode = 0
        mock_run.return_value = mock_result

        # Act
        TestContainersHelper.copy_dependency("/tmp/extensions", "com.example", "artifact", None)

        # Assert
        mock_get_latest.assert_called_once_with("com.example", "artifact")
        mock_run.assert_called_once()
        call_args: list[str] = mock_run.call_args[0][0]
        self.assertIn("-Dartifact=com.example:artifact:2.0.0", call_args)

    @patch("python_sbb_polarion.testing.testcontainers_helper.subprocess.run")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_maven_location")
    def test_copy_dependency_failure(self, mock_get_mvn: Mock, mock_run: Mock) -> None:
        """Test copy_dependency raises MavenError on failure."""
        # Arrange
        mock_get_mvn.return_value = "/usr/bin/mvn"
        mock_result = Mock()
        mock_result.returncode = 1
        mock_run.return_value = mock_result

        # Act & Assert
        with self.assertRaises(MavenError) as context:
            TestContainersHelper.copy_dependency("/tmp/extensions", "com.example", "artifact", "1.0.0")

        self.assertIn("Failed to copy artifact", str(context.exception))
        self.assertIn("com.example:artifact:1.0.0", str(context.exception))
        self.assertIn("code: 1", str(context.exception))


class TestTestContainersHelperGetParameters(unittest.TestCase):
    """Test TestContainersHelper.get_parameters method."""

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_parameter")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.parse_additional_bundles")
    def test_get_parameters_all_set(self, mock_parse: Mock, mock_get_param: Mock) -> None:
        """Test get_parameters with all parameters set."""
        # Arrange
        mock_get_param.side_effect = [
            "polarion:latest",
            "weasyprint:latest",
            "1.0.0",
            "com.example:artifact:1.0",
            "3.0.0",
            "3.1.1",
            "http://polarion-sut:80",
            "http://weasyprint:9080",
            "weasyprint-key",
            "bulk-processing:latest",
            "http://bulk-processing:9070",
            "a-network",
            "a.property=a value",
            "/tmp/ca.pem",
            "a.secret=a value",
        ]
        mock_parse.return_value = [ArtifactInfo("com.example", "artifact", "1.0")]

        args = Mock()
        args.tc_polarion_image_name = "polarion:latest"
        args.tc_weasyprint_service_image_name = "weasyprint:latest"
        args.tc_extension_version = "1.0.0"
        args.tc_additional_bundles = "com.example:artifact:1.0"
        args.tc_admin_utility_version = "3.0.0"
        args.tc_test_data_version = "3.1.1"
        args.tc_polarion_sut_url = "http://polarion-sut:80"
        args.tc_weasyprint_service_url = "http://weasyprint:9080"
        args.tc_weasyprint_api_key = "weasyprint-key"
        args.tc_bulk_processing_service_image_name = "bulk-processing:latest"
        args.tc_bulk_processing_service_url = "http://bulk-processing:9070"
        args.tc_polarion_network = "a-network"
        args.tc_polarion_extra_properties = "a.property=a value"
        args.tc_polarion_ca_certificates = "/tmp/ca.pem"
        args.tc_polarion_secrets = "a.secret=a value"

        # Act
        result: PolarionContainerParameters = TestContainersHelper.get_parameters(args)

        # Assert
        self.assertIsInstance(result, PolarionContainerParameters)
        self.assertEqual(result.polarion_image_name, "polarion:latest")
        self.assertEqual(result.weasyprint_service_image_name, "weasyprint:latest")
        self.assertEqual(result.extension_version, "1.0.0")
        self.assertEqual(result.admin_utility_version, "3.0.0")
        self.assertEqual(result.test_data_version, "3.1.1")
        self.assertEqual(result.polarion_sut_url, "http://polarion-sut:80")
        self.assertEqual(result.weasyprint_service_url, "http://weasyprint:9080")
        self.assertEqual(result.weasyprint_api_key, "weasyprint-key")
        self.assertEqual(result.bulk_processing_service_image_name, "bulk-processing:latest")
        self.assertEqual(result.bulk_processing_service_url, "http://bulk-processing:9070")
        self.assertEqual(result.polarion_network, "a-network")
        self.assertEqual(result.extra_properties, {"a.property": "a value"})
        self.assertEqual(result.ca_certificate_files, ["/tmp/ca.pem"])
        self.assertEqual(result.polarion_secrets, {"a.secret": "a value"})
        self.assertIsNotNone(result.additional_bundles)

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_parameter")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.parse_additional_bundles")
    def test_get_parameters_none_values(self, mock_parse: Mock, mock_get_param: Mock) -> None:
        """Test get_parameters with None values."""
        # Arrange
        mock_get_param.return_value = None
        mock_parse.return_value = None

        args = Mock()
        args.tc_polarion_image_name = None
        args.tc_weasyprint_service_image_name = None
        args.tc_extension_version = None
        args.tc_additional_bundles = None
        args.tc_admin_utility_version = None
        args.tc_test_data_version = None
        args.tc_polarion_sut_url = None
        args.tc_weasyprint_service_url = None

        # Act
        result: PolarionContainerParameters = TestContainersHelper.get_parameters(args)

        # Assert
        self.assertEqual(result.polarion_image_name, "")
        self.assertEqual(result.weasyprint_service_image_name, "")
        self.assertEqual(result.extension_version, "")
        self.assertEqual(result.admin_utility_version, "")
        self.assertEqual(result.test_data_version, "")
        self.assertEqual(result.polarion_sut_url, "")
        self.assertEqual(result.weasyprint_service_url, "")
        self.assertIsNone(result.additional_bundles)


class TestTestContainersHelperCheckDefaultActivationResponse(unittest.TestCase):
    """Test TestContainersHelper.check_default_activation_response method."""

    def test_check_default_activation_response_normal(self) -> None:
        """Test check_default_activation_response with normal JSON response."""
        # Arrange
        mock_response = Mock()
        mock_response.headers.get.return_value = MediaType.JSON
        mock_response.content = b'{"status": "ok"}'

        # Act - should not raise
        TestContainersHelper.check_default_activation_response(mock_response)

        # Assert - no exception raised

    def test_check_default_activation_response_plain_text_without_activated(self) -> None:
        """Test check_default_activation_response with plain text without 'activated'."""
        # Arrange
        mock_response = Mock()
        mock_response.headers.get.return_value = MediaType.PLAIN
        mock_response.content = b"Some plain text response"

        # Act - should not raise
        TestContainersHelper.check_default_activation_response(mock_response)

        # Assert - no exception raised

    def test_check_default_activation_response_raises_error(self) -> None:
        """Test check_default_activation_response raises PolarionStartupError."""
        # Arrange
        mock_response = Mock()
        mock_response.headers.get.return_value = "text/plain; charset=utf-8"
        mock_response.content = b'{"activated":true}'

        # Act & Assert
        with self.assertRaises(PolarionStartupError) as context:
            TestContainersHelper.check_default_activation_response(mock_response)

        self.assertIn("admin-utility extension is not available", str(context.exception))

    def test_check_default_activation_response_none_content_type(self) -> None:
        """Test check_default_activation_response with None content type."""
        # Arrange
        mock_response = Mock()
        mock_response.headers.get.return_value = None
        mock_response.content = b'{"activated":true}'

        # Act - should not raise
        TestContainersHelper.check_default_activation_response(mock_response)

        # Assert - no exception raised

    def test_check_default_activation_response_none_content(self) -> None:
        """Test check_default_activation_response with None content."""
        # Arrange
        mock_response = Mock()
        mock_response.headers.get.return_value = MediaType.PLAIN
        mock_response.content = None

        # Act - should not raise
        TestContainersHelper.check_default_activation_response(mock_response)

        # Assert - no exception raised


class TestTestContainersHelperCreateTestContainerIfRequired(unittest.TestCase):
    """Test TestContainersHelper.create_test_container_if_required method."""

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_polarion_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_weasyprint_service_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_network")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_parameters")
    @patch("python_sbb_polarion.testing.testcontainers_helper.get_script_arguments")
    @patch.dict("os.environ", {}, clear=True)
    def test_create_test_container_with_both_images(self, mock_get_args: Mock, mock_get_params: Mock, mock_create_network: Mock, mock_create_weasyprint: Mock, mock_create_polarion: Mock) -> None:
        """Test create_test_container_if_required with both weasyprint and polarion images."""
        # Arrange
        mock_args = Mock()
        mock_get_args.return_value = mock_args

        params = PolarionContainerParameters(
            polarion_image_name="polarion:latest", weasyprint_service_image_name="weasyprint:latest", extension_version="1.0.0", additional_bundles=None, admin_utility_version="2.0.0", test_data_version="3.1.1"
        )
        mock_get_params.return_value = params

        mock_create_weasyprint.return_value = "http://weasyprint:9080"
        mock_create_polarion.return_value = ("http://localhost:8080", "test-token")

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        helper.create_test_container_if_required("pdf-exporter")

        # Assert
        mock_create_network.assert_called_once_with("test-weasyprint-network")
        mock_create_weasyprint.assert_called_once_with(params)
        mock_create_polarion.assert_called_once_with("pdf-exporter", params, "http://weasyprint:9080", None)
        self.assertEqual(os.environ.get("APP_URL"), "http://localhost:8080")
        self.assertEqual(os.environ.get("APP_TOKEN"), "test-token")

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_polarion_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_parameters")
    @patch("python_sbb_polarion.testing.testcontainers_helper.get_script_arguments")
    @patch.dict("os.environ", {}, clear=True)
    def test_create_test_container_only_polarion(self, mock_get_args: Mock, mock_get_params: Mock, mock_create_polarion: Mock) -> None:
        """Test create_test_container_if_required with only polarion image."""
        # Arrange
        mock_args = Mock()
        mock_get_args.return_value = mock_args

        params = PolarionContainerParameters(polarion_image_name="polarion:latest", weasyprint_service_image_name="", extension_version="1.0.0", additional_bundles=None, admin_utility_version="2.0.0", test_data_version="3.1.1")
        mock_get_params.return_value = params

        mock_create_polarion.return_value = ("http://localhost:8080", "test-token")

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        helper.create_test_container_if_required("pdf-exporter")

        # Assert
        mock_create_polarion.assert_called_once_with("pdf-exporter", params, None, None)

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_polarion_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_parameters")
    @patch("python_sbb_polarion.testing.testcontainers_helper.get_script_arguments")
    @patch.dict("os.environ", {"APP_USERNAME": "someone", "APP_PASSWORD": OUTSIDE_VALUE}, clear=True)
    def test_create_test_container_gives_the_ui_login_of_the_started_container(self, mock_get_args: Mock, mock_get_params: Mock, mock_create_polarion: Mock) -> None:
        """The UI tests log in to the started container with its admin, whatever credentials were given from outside."""
        mock_get_args.return_value = Mock()
        mock_get_params.return_value = PolarionContainerParameters(
            polarion_image_name="polarion:2612-0",
            weasyprint_service_image_name="",
            extension_version="1.0.0",
            additional_bundles=None,
            admin_utility_version="2.0.0",
            test_data_version="3.1.1",
        )
        helper: TestContainersHelper = TestContainersHelper()

        def create_polarion_container(*_: object) -> tuple[str, str]:
            helper.initial_password = GENERATED_VALUE
            return "http://localhost:8080", "test-token"

        mock_create_polarion.side_effect = create_polarion_container

        helper.create_test_container_if_required("pdf-exporter")

        self.assertEqual("admin", os.environ.get("APP_USERNAME"))
        self.assertEqual(GENERATED_VALUE, os.environ.get("APP_PASSWORD"))

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_polarion_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_parameters")
    @patch("python_sbb_polarion.testing.testcontainers_helper.get_script_arguments")
    @patch.dict("os.environ", {"APP_USERNAME": "someone", "APP_PASSWORD": OUTSIDE_VALUE}, clear=True)
    def test_create_test_container_keeps_the_ui_login_without_a_read_password(self, mock_get_args: Mock, mock_get_params: Mock, mock_create_polarion: Mock) -> None:
        """Without a password read from the container, the credentials given from outside stay."""
        mock_get_args.return_value = Mock()
        mock_get_params.return_value = PolarionContainerParameters(
            polarion_image_name="polarion:2612-0",
            weasyprint_service_image_name="",
            extension_version="1.0.0",
            additional_bundles=None,
            admin_utility_version="2.0.0",
            test_data_version="3.1.1",
        )
        mock_create_polarion.return_value = ("http://localhost:8080", "test-token")

        TestContainersHelper().create_test_container_if_required("pdf-exporter")

        self.assertEqual("someone", os.environ.get("APP_USERNAME"))
        self.assertEqual(OUTSIDE_VALUE, os.environ.get("APP_PASSWORD"))

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_parameters")
    @patch("python_sbb_polarion.testing.testcontainers_helper.get_script_arguments")
    def test_create_test_container_no_images(self, mock_get_args: Mock, mock_get_params: Mock) -> None:
        """Test create_test_container_if_required with no images."""
        # Arrange
        mock_args = Mock()
        mock_get_args.return_value = mock_args

        params = PolarionContainerParameters(polarion_image_name="", weasyprint_service_image_name="", extension_version="1.0.0", additional_bundles=None, admin_utility_version="2.0.0", test_data_version="3.1.1")
        mock_get_params.return_value = params

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        helper.create_test_container_if_required("pdf-exporter")

        # Assert - method completes without creating containers

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.setup_polarion_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_polarion_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_weasyprint_service_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_network")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_parameters")
    @patch("python_sbb_polarion.testing.testcontainers_helper.get_script_arguments")
    @patch.dict("os.environ", {}, clear=True)
    def test_create_test_container_with_prestarted_services(self, mock_get_args: Mock, mock_get_params: Mock, mock_create_network: Mock, mock_create_weasyprint: Mock, mock_create_polarion: Mock, mock_setup: Mock) -> None:
        """Test create_test_container_if_required connects to pre-started services without starting containers."""
        # Arrange
        mock_get_args.return_value = Mock()

        params = PolarionContainerParameters(
            polarion_image_name="",
            weasyprint_service_image_name="",
            extension_version="1.0.0",
            additional_bundles=None,
            admin_utility_version="2.0.0",
            test_data_version="3.1.1",
            polarion_sut_url="http://localhost:80",
            weasyprint_service_url="http://localhost:9080",
        )
        mock_get_params.return_value = params
        mock_setup.return_value = "sut-token"

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        helper.create_test_container_if_required("pdf-exporter")

        # Assert - no container is started, only the SUT is provisioned with a token
        mock_create_network.assert_not_called()
        mock_create_weasyprint.assert_not_called()
        mock_create_polarion.assert_not_called()
        mock_setup.assert_called_once_with("http://localhost:80")
        self.assertEqual(os.environ.get("APP_URL"), "http://localhost:80")
        self.assertEqual(os.environ.get("APP_TOKEN"), "sut-token")

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.setup_polarion_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_weasyprint_service_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_network")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_parameters")
    @patch("python_sbb_polarion.testing.testcontainers_helper.get_script_arguments")
    @patch.dict("os.environ", {}, clear=True)
    def test_create_test_container_sut_url_ignores_weasyprint_image(self, mock_get_args: Mock, mock_get_params: Mock, mock_create_network: Mock, mock_create_weasyprint: Mock, mock_setup: Mock) -> None:
        """Test a WeasyPrint image is NOT started when connecting to a pre-started Polarion SUT."""
        # Arrange
        mock_get_args.return_value = Mock()

        params = PolarionContainerParameters(
            polarion_image_name="",
            weasyprint_service_image_name="weasyprint:latest",
            extension_version="1.0.0",
            additional_bundles=None,
            admin_utility_version="2.0.0",
            test_data_version="3.1.1",
            polarion_sut_url="http://localhost:80",
        )
        mock_get_params.return_value = params
        mock_setup.return_value = "sut-token"

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        helper.create_test_container_if_required("pdf-exporter")

        # Assert - SUT mode never starts a WeasyPrint container, even when an image is configured
        mock_create_network.assert_not_called()
        mock_create_weasyprint.assert_not_called()
        mock_setup.assert_called_once_with("http://localhost:80")
        self.assertEqual(os.environ.get("APP_TOKEN"), "sut-token")

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.setup_polarion_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_weasyprint_service_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_network")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_parameters")
    @patch("python_sbb_polarion.testing.testcontainers_helper.get_script_arguments")
    @patch.dict("os.environ", {}, clear=True)
    def test_create_test_container_sut_url_without_weasyprint(self, mock_get_args: Mock, mock_get_params: Mock, mock_create_network: Mock, mock_create_weasyprint: Mock, mock_setup: Mock) -> None:
        """Test connecting to a Polarion SUT with no WeasyPrint configuration at all."""
        # Arrange
        mock_get_args.return_value = Mock()

        params = PolarionContainerParameters(
            polarion_image_name="",
            weasyprint_service_image_name="",
            extension_version="1.0.0",
            additional_bundles=None,
            admin_utility_version="2.0.0",
            test_data_version="3.1.1",
            polarion_sut_url="http://localhost:80",
        )
        mock_get_params.return_value = params
        mock_setup.return_value = "sut-token"

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        helper.create_test_container_if_required("pdf-exporter")

        # Assert - only the SUT is provisioned; no WeasyPrint container/network either
        mock_create_network.assert_not_called()
        mock_create_weasyprint.assert_not_called()
        mock_setup.assert_called_once_with("http://localhost:80")
        self.assertEqual(os.environ.get("APP_URL"), "http://localhost:80")
        self.assertEqual(os.environ.get("APP_TOKEN"), "sut-token")

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_polarion_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_weasyprint_service_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_network")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_parameters")
    @patch("python_sbb_polarion.testing.testcontainers_helper.get_script_arguments")
    @patch.dict("os.environ", {}, clear=True)
    def test_create_test_container_weasyprint_url_with_polarion_image(self, mock_get_args: Mock, mock_get_params: Mock, mock_create_network: Mock, mock_create_weasyprint: Mock, mock_create_polarion: Mock) -> None:
        """Test a pre-started WeasyPrint URL is injected into a self-started Polarion container."""
        # Arrange
        mock_get_args.return_value = Mock()

        params = PolarionContainerParameters(
            polarion_image_name="polarion:latest",
            weasyprint_service_image_name="",
            extension_version="1.0.0",
            additional_bundles=None,
            admin_utility_version="2.0.0",
            test_data_version="3.1.1",
            weasyprint_service_url="http://localhost:9080",
        )
        mock_get_params.return_value = params
        mock_create_polarion.return_value = ("http://localhost:8080", "test-token")

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        helper.create_test_container_if_required("pdf-exporter")

        # Assert - no WeasyPrint container/network is started; the URL is passed to the Polarion container
        mock_create_network.assert_not_called()
        mock_create_weasyprint.assert_not_called()
        mock_create_polarion.assert_called_once_with("pdf-exporter", params, "http://localhost:9080", None)

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_polarion_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_bulk_processing_service_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.get_script_arguments")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_parameters")
    @patch.dict("os.environ", {}, clear=True)
    def test_create_test_container_bulk_url_passed_through(self, mock_get_params: Mock, mock_get_args: Mock, mock_create_bulk: Mock, mock_create_polarion: Mock) -> None:
        """Test a pre-started bulk processing URL is injected without starting a bulk container."""
        # Arrange
        mock_get_args.return_value = Mock()
        params = PolarionContainerParameters(
            polarion_image_name="polarion:latest",
            weasyprint_service_image_name="",
            extension_version="1.0.0",
            additional_bundles=None,
            admin_utility_version="2.0.0",
            test_data_version="3.1.1",
            bulk_processing_service_url="http://bulk:9070",
        )
        mock_get_params.return_value = params
        mock_create_polarion.return_value = ("http://localhost:8080", "test-token")

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        helper.create_test_container_if_required("pdf-exporter")

        # Assert - the URL is passed to Polarion; no bulk container is started
        mock_create_bulk.assert_not_called()
        mock_create_polarion.assert_called_once_with("pdf-exporter", params, None, "http://bulk:9070")

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_polarion_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_bulk_processing_service_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_weasyprint_service_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_network")
    @patch("python_sbb_polarion.testing.testcontainers_helper.get_script_arguments")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_parameters")
    @patch.dict("os.environ", {}, clear=True)
    def test_create_test_container_bulk_image_started_with_weasyprint(self, mock_get_params: Mock, mock_get_args: Mock, mock_create_network: Mock, mock_create_weasyprint: Mock, mock_create_bulk: Mock, mock_create_polarion: Mock) -> None:
        """Test a bulk image is started against the WeasyPrint endpoint and its result is passed on."""
        # Arrange
        mock_get_args.return_value = Mock()
        params = PolarionContainerParameters(
            polarion_image_name="polarion:latest",
            weasyprint_service_image_name="weasyprint:latest",
            extension_version="1.0.0",
            additional_bundles=None,
            admin_utility_version="2.0.0",
            test_data_version="3.1.1",
            bulk_processing_service_image_name="bulk:latest",
        )
        mock_get_params.return_value = params
        mock_create_weasyprint.return_value = "http://weasyprint:9080"
        mock_create_bulk.return_value = "http://bulk:9070"
        mock_create_polarion.return_value = ("http://localhost:8080", "test-token")

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        helper.create_test_container_if_required("pdf-exporter")

        # Assert
        mock_create_bulk.assert_called_once_with(params, "http://weasyprint:9080")
        mock_create_polarion.assert_called_once_with("pdf-exporter", params, "http://weasyprint:9080", "http://bulk:9070")

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_polarion_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_bulk_processing_service_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_weasyprint_service_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_network")
    @patch("python_sbb_polarion.testing.testcontainers_helper.get_script_arguments")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_parameters")
    @patch.dict("os.environ", {}, clear=True)
    def test_create_test_container_bulk_image_with_weasyprint_url_creates_shared_network(
        self,
        mock_get_params: Mock,
        mock_get_args: Mock,
        mock_create_network: Mock,
        mock_create_weasyprint: Mock,
        mock_create_bulk: Mock,
        mock_create_polarion: Mock,
    ) -> None:
        """Test a bulk image beside a pre-started WeasyPrint URL creates a shared network for name resolution."""
        # Arrange
        mock_get_args.return_value = Mock()
        params = PolarionContainerParameters(
            polarion_image_name="polarion:latest",
            weasyprint_service_image_name="",
            extension_version="1.0.0",
            additional_bundles=None,
            admin_utility_version="2.0.0",
            test_data_version="3.1.1",
            weasyprint_service_url="http://weasyprint:9080",
            bulk_processing_service_image_name="bulk:latest",
        )
        mock_get_params.return_value = params
        mock_create_bulk.return_value = "http://bulk:9070"
        mock_create_polarion.return_value = ("http://localhost:8080", "test-token")

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        helper.create_test_container_if_required("pdf-exporter")

        # Assert - no WeasyPrint container is started, but a shared network is created so Polarion resolves the bulk name
        mock_create_weasyprint.assert_not_called()
        mock_create_network.assert_called_once_with(WEASYPRINT_NETWORK)
        mock_create_bulk.assert_called_once_with(params, "http://weasyprint:9080")
        mock_create_polarion.assert_called_once_with("pdf-exporter", params, "http://weasyprint:9080", "http://bulk:9070")

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_polarion_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_bulk_processing_service_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_network")
    @patch("python_sbb_polarion.testing.testcontainers_helper.get_script_arguments")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_parameters")
    @patch.dict("os.environ", {}, clear=True)
    def test_create_test_container_bulk_image_with_polarion_network_skips_shared_network(self, mock_get_params: Mock, mock_get_args: Mock, mock_create_network: Mock, mock_create_bulk: Mock, mock_create_polarion: Mock) -> None:
        """Test a bulk image beside a pre-started WeasyPrint URL joins an existing named network instead of creating one."""
        # Arrange
        mock_get_args.return_value = Mock()
        params = PolarionContainerParameters(
            polarion_image_name="polarion:latest",
            weasyprint_service_image_name="",
            extension_version="1.0.0",
            additional_bundles=None,
            admin_utility_version="2.0.0",
            test_data_version="3.1.1",
            weasyprint_service_url="http://weasyprint:9080",
            bulk_processing_service_image_name="bulk:latest",
            polarion_network="a-network",
        )
        mock_get_params.return_value = params
        mock_create_bulk.return_value = "http://bulk:9070"
        mock_create_polarion.return_value = ("http://localhost:8080", "test-token")

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        helper.create_test_container_if_required("pdf-exporter")

        # Assert - the named network is relied upon, so no bridge network is created here
        mock_create_network.assert_not_called()
        mock_create_bulk.assert_called_once_with(params, "http://weasyprint:9080")

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.tear_down")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_polarion_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.get_script_arguments")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.get_parameters")
    @patch.dict("os.environ", {}, clear=True)
    def test_create_test_container_bulk_image_without_weasyprint_fails(self, mock_get_params: Mock, mock_get_args: Mock, mock_create_polarion: Mock, mock_tear_down: Mock) -> None:
        """Test starting a bulk image with no WeasyPrint service tears down and raises."""
        # Arrange
        mock_get_args.return_value = Mock()
        params = PolarionContainerParameters(
            polarion_image_name="polarion:latest",
            weasyprint_service_image_name="",
            extension_version="1.0.0",
            additional_bundles=None,
            admin_utility_version="2.0.0",
            test_data_version="3.1.1",
            bulk_processing_service_image_name="bulk:latest",
        )
        mock_get_params.return_value = params

        helper: TestContainersHelper = TestContainersHelper()

        # Act & Assert
        with self.assertRaises(ContainerSetupError) as context:
            helper.create_test_container_if_required("pdf-exporter")

        self.assertIn("needs a WeasyPrint service", str(context.exception))
        mock_tear_down.assert_called_once()
        mock_create_polarion.assert_not_called()


class TestTestContainersHelperCreateWeasyprintServiceContainer(unittest.TestCase):
    """Test TestContainersHelper.create_weasyprint_service_container method."""

    @patch("python_sbb_polarion.testing.testcontainers_helper.DockerContainer")
    def test_create_weasyprint_service_container_success(self, mock_docker_container_class: Mock) -> None:
        """Test create_weasyprint_service_container creates and starts container."""
        # Arrange
        params = PolarionContainerParameters(polarion_image_name="", weasyprint_service_image_name="weasyprint:latest", extension_version="", additional_bundles=None, admin_utility_version="", test_data_version="")

        mock_container = Mock()
        mock_wrapped = Mock()
        mock_wrapped.short_id = "abc123"
        mock_container.get_wrapped_container.return_value = mock_wrapped
        mock_container.with_bind_ports.return_value = mock_container
        mock_container.with_name.return_value = mock_container
        mock_docker_container_class.return_value = mock_container

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        result: str = helper.create_weasyprint_service_container(params)

        # Assert
        self.assertEqual(result, "http://test-weasyprint-service-container:9080")
        mock_container.start.assert_called_once()
        self.assertEqual(helper.weasyprint_service_container, mock_container)

    @patch("python_sbb_polarion.testing.testcontainers_helper.DockerContainer")
    def test_create_weasyprint_service_container_with_network(self, mock_docker_container_class: Mock) -> None:
        """Test create_weasyprint_service_container connects to network."""
        # Arrange
        params = PolarionContainerParameters(polarion_image_name="", weasyprint_service_image_name="weasyprint:latest", extension_version="", additional_bundles=None, admin_utility_version="", test_data_version="")

        mock_container = Mock()
        mock_wrapped = Mock()
        mock_wrapped.short_id = "abc123"
        mock_container.get_wrapped_container.return_value = mock_wrapped
        mock_container.with_bind_ports.return_value = mock_container
        mock_container.with_name.return_value = mock_container
        mock_docker_container_class.return_value = mock_container

        mock_network = Mock()
        helper: TestContainersHelper = TestContainersHelper()
        helper.network = mock_network

        # Act
        helper.create_weasyprint_service_container(params)

        # Assert
        mock_network.connect.assert_called_once_with("abc123")

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.tear_down")
    @patch("python_sbb_polarion.testing.testcontainers_helper.DockerContainer")
    def test_create_weasyprint_service_container_error(self, mock_docker_container_class: Mock, mock_tear_down: Mock) -> None:
        """Test create_weasyprint_service_container raises ContainerSetupError on failure."""
        # Arrange
        params = PolarionContainerParameters(polarion_image_name="", weasyprint_service_image_name="weasyprint:latest", extension_version="", additional_bundles=None, admin_utility_version="", test_data_version="")

        mock_container = Mock()
        mock_container.with_bind_ports.return_value = mock_container
        mock_container.with_name.return_value = mock_container
        mock_container.start.side_effect = Exception("Docker error")
        mock_docker_container_class.return_value = mock_container

        helper: TestContainersHelper = TestContainersHelper()

        # Act & Assert
        with self.assertRaises(ContainerSetupError) as context:
            helper.create_weasyprint_service_container(params)

        self.assertIn("Cannot setup Weasyprint Service container", str(context.exception))
        mock_tear_down.assert_called_once()


class TestTestContainersHelperCreateBulkProcessingServiceContainer(unittest.TestCase):
    """Test TestContainersHelper.create_bulk_processing_service_container method."""

    @patch("python_sbb_polarion.testing.testcontainers_helper.DockerContainer")
    def test_create_bulk_processing_service_container_http_success(self, mock_docker_container_class: Mock) -> None:
        """Test the container starts and is wired to WeasyPrint over plain http, without key or CA."""
        # Arrange
        params = PolarionContainerParameters(
            polarion_image_name="",
            weasyprint_service_image_name="",
            extension_version="",
            additional_bundles=None,
            admin_utility_version="",
            test_data_version="",
            bulk_processing_service_image_name="bulk:latest",
            weasyprint_api_key="a-key",
        )

        mock_container = Mock()
        mock_wrapped = Mock()
        mock_wrapped.short_id = "bulk123"
        mock_container.get_wrapped_container.return_value = mock_wrapped
        mock_container.with_bind_ports.return_value = mock_container
        mock_container.with_name.return_value = mock_container
        mock_container.with_env.return_value = mock_container
        mock_docker_container_class.return_value = mock_container

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        result: str = helper.create_bulk_processing_service_container(params, "http://weasyprint:9080")

        # Assert - over plain http neither the key nor a CA bundle is wired
        self.assertEqual(result, "http://test-bulk-processing-service-container:9070")
        mock_container.with_env.assert_called_once_with("WEASYPRINT_SERVICE_URL", "http://weasyprint:9080")
        mock_container.with_volume_mapping.assert_not_called()
        mock_container.start.assert_called_once()
        self.assertEqual(helper.bulk_processing_service_container, mock_container)

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.stage_bulk_processing_ca")
    @patch("python_sbb_polarion.testing.testcontainers_helper.DockerContainer")
    def test_create_bulk_processing_service_container_https_wires_key_and_ca(self, mock_docker_container_class: Mock, mock_stage: Mock) -> None:
        """Test that over https the API key is sent and the CA bundle is mounted."""
        # Arrange
        params = PolarionContainerParameters(
            polarion_image_name="",
            weasyprint_service_image_name="",
            extension_version="",
            additional_bundles=None,
            admin_utility_version="",
            test_data_version="",
            bulk_processing_service_image_name="bulk:latest",
            weasyprint_api_key="a-key",
            ca_certificate_files=["/tmp/ca.pem"],
        )

        mock_container = Mock()
        mock_wrapped = Mock()
        mock_wrapped.short_id = "bulk123"
        mock_container.get_wrapped_container.return_value = mock_wrapped
        mock_container.with_bind_ports.return_value = mock_container
        mock_container.with_name.return_value = mock_container
        mock_container.with_env.return_value = mock_container
        mock_container.with_volume_mapping.return_value = mock_container
        mock_docker_container_class.return_value = mock_container

        mock_stage.return_value = "/tmp/bulk-ca"

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        helper.create_bulk_processing_service_container(params, "https://weasyprint:9080")

        # Assert - the key is sent and the staged CA directory is mounted read-only
        mock_container.with_env.assert_any_call("WEASYPRINT_API_KEY", "a-key")
        mock_container.with_env.assert_any_call("SSL_CERT_FILE", "/tmp/ca-certificates/ca-bundle.pem")
        mock_container.with_volume_mapping.assert_called_once_with("/tmp/bulk-ca", "/tmp/ca-certificates", "ro")

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.join_network")
    @patch("python_sbb_polarion.testing.testcontainers_helper.DockerContainer")
    def test_create_bulk_processing_service_container_joins_network(self, mock_docker_container_class: Mock, mock_join: Mock) -> None:
        """Test the container connects to the bridge network and joins a named network."""
        # Arrange
        params = PolarionContainerParameters(
            polarion_image_name="",
            weasyprint_service_image_name="",
            extension_version="",
            additional_bundles=None,
            admin_utility_version="",
            test_data_version="",
            bulk_processing_service_image_name="bulk:latest",
            polarion_network="a-network",
        )

        mock_container = Mock()
        mock_wrapped = Mock()
        mock_wrapped.short_id = "bulk123"
        mock_container.get_wrapped_container.return_value = mock_wrapped
        mock_container.with_bind_ports.return_value = mock_container
        mock_container.with_name.return_value = mock_container
        mock_container.with_env.return_value = mock_container
        mock_docker_container_class.return_value = mock_container

        mock_network = Mock()
        helper: TestContainersHelper = TestContainersHelper()
        helper.network = mock_network

        # Act
        helper.create_bulk_processing_service_container(params, "http://weasyprint:9080")

        # Assert
        mock_network.connect.assert_called_once_with("bulk123")
        mock_join.assert_called_once_with("bulk123", "a-network")

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.tear_down")
    @patch("python_sbb_polarion.testing.testcontainers_helper.DockerContainer")
    def test_create_bulk_processing_service_container_error(self, mock_docker_container_class: Mock, mock_tear_down: Mock) -> None:
        """Test create_bulk_processing_service_container raises ContainerSetupError on failure."""
        # Arrange
        params = PolarionContainerParameters(
            polarion_image_name="", weasyprint_service_image_name="", extension_version="", additional_bundles=None, admin_utility_version="", test_data_version="", bulk_processing_service_image_name="bulk:latest"
        )

        mock_container = Mock()
        mock_container.with_bind_ports.return_value = mock_container
        mock_container.with_name.return_value = mock_container
        mock_container.with_env.return_value = mock_container
        mock_container.start.side_effect = Exception("Docker error")
        mock_docker_container_class.return_value = mock_container

        helper: TestContainersHelper = TestContainersHelper()

        # Act & Assert
        with self.assertRaises(ContainerSetupError) as context:
            helper.create_bulk_processing_service_container(params, "http://weasyprint:9080")

        self.assertIn("Cannot setup Bulk Processing Service container", str(context.exception))
        mock_tear_down.assert_called_once()

    @patch("python_sbb_polarion.testing.testcontainers_helper.DockerContainer")
    def test_create_bulk_processing_service_container_network_failure_stops_container(self, mock_docker_container_class: Mock) -> None:
        """Test a network attachment failure after start still tears the started container down."""
        # Arrange
        params = PolarionContainerParameters(
            polarion_image_name="", weasyprint_service_image_name="", extension_version="", additional_bundles=None, admin_utility_version="", test_data_version="", bulk_processing_service_image_name="bulk:latest"
        )

        mock_container = Mock()
        mock_wrapped = Mock()
        mock_wrapped.short_id = "bulk123"
        mock_container.get_wrapped_container.return_value = mock_wrapped
        mock_container.with_bind_ports.return_value = mock_container
        mock_container.with_name.return_value = mock_container
        mock_container.with_env.return_value = mock_container
        mock_docker_container_class.return_value = mock_container

        mock_network = Mock()
        mock_network.connect.side_effect = Exception("network attach failed")

        helper: TestContainersHelper = TestContainersHelper()
        helper.network = mock_network

        # Act & Assert
        with self.assertRaises(ContainerSetupError):
            helper.create_bulk_processing_service_container(params, "http://weasyprint:9080")

        # The container was registered before the failing network step, so tear_down stops it rather than leaking it
        mock_container.stop.assert_called_once()


class TestTestContainersHelperStageBulkProcessingCa(unittest.TestCase):
    """Test TestContainersHelper.stage_bulk_processing_ca method."""

    def test_stage_bulk_processing_ca_none_returns_none(self) -> None:
        """Test that no certificate files yields nothing to mount."""
        helper: TestContainersHelper = TestContainersHelper()
        self.assertIsNone(helper.stage_bulk_processing_ca(None))
        self.assertIsNone(helper.stage_bulk_processing_ca([]))
        self.assertIsNone(helper.stage_bulk_processing_ca([""]))

    def test_stage_bulk_processing_ca_missing_file(self) -> None:
        """Test a named file that is not there raises ContainerSetupError."""
        helper: TestContainersHelper = TestContainersHelper()
        with self.assertRaises(ContainerSetupError) as context:
            helper.stage_bulk_processing_ca(["/does/not/exist.pem"])
        self.assertIn("is not a file", str(context.exception))

    def test_stage_bulk_processing_ca_bundles_files(self) -> None:
        """Test the certificate files are concatenated into a single mounted bundle."""
        # Arrange
        with tempfile.TemporaryDirectory() as directory:
            first: pathlib.Path = pathlib.Path(directory) / "a.pem"
            second: pathlib.Path = pathlib.Path(directory) / "b.pem"
            first.write_bytes(b"AAA")
            second.write_bytes(b"BBB")

            helper: TestContainersHelper = TestContainersHelper()

            # Act
            staged: str | None = helper.stage_bulk_processing_ca([str(first), str(second)])

            # Assert
            try:
                self.assertIsNotNone(staged)
                assert staged is not None
                self.assertEqual(helper.bulk_processing_ca_root, staged)
                bundle: pathlib.Path = pathlib.Path(staged) / "ca-bundle.pem"
                self.assertEqual(bundle.read_bytes(), b"AAA\nBBB\n")
                # the container reads the mount as a non-host UID, so the public bundle is world-readable
                self.assertEqual(pathlib.Path(staged).stat().st_mode & 0o777, 0o755)
                self.assertEqual(bundle.stat().st_mode & 0o777, 0o644)
            finally:
                if staged is not None:
                    shutil.rmtree(staged, ignore_errors=True)


class TestTestContainersHelperCreatePolarionContainer(unittest.TestCase):
    """Test TestContainersHelper.create_polarion_container method."""

    def setUp(self) -> None:
        # A mock container answers no command of the Secrets Manager; the read has tests of its own
        patcher: _patch[Mock] = patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.read_initial_password", return_value=INITIAL_LOGIN)
        self.mock_read_initial_password: Mock = patcher.start()
        self.addCleanup(patcher.stop)

    @patch("python_sbb_polarion.testing.testcontainers_helper.time.sleep")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.setup_polarion_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.prepare_systest_extensions")
    @patch("python_sbb_polarion.testing.testcontainers_helper.DockerContainer")
    def test_create_polarion_container_success(self, mock_docker_container_class: Mock, mock_prepare: Mock, mock_setup: Mock, mock_sleep: Mock) -> None:
        """Test create_polarion_container creates and starts container."""
        # Arrange
        params = PolarionContainerParameters(polarion_image_name="polarion:latest", weasyprint_service_image_name="", extension_version="1.0.0", additional_bundles=None, admin_utility_version="2.0.0", test_data_version="3.1.1")

        mock_container = Mock()
        mock_wrapped = Mock()
        mock_wrapped.short_id = "pol123"
        mock_container.get_wrapped_container.return_value = mock_wrapped
        mock_container.get_exposed_port.return_value = "8080"
        mock_container.with_bind_ports.return_value = mock_container
        mock_container.with_name.return_value = mock_container
        mock_container.with_volume_mapping.return_value = mock_container
        mock_container.with_env.return_value = mock_container
        mock_docker_container_class.return_value = mock_container
        self.mock_read_initial_password.return_value = GENERATED_VALUE

        mock_setup.return_value = "test-token-abc"

        mock_prepare.return_value = "/tmp/systest"

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        app_url: str
        token: str
        app_url, token = helper.create_polarion_container("pdf-exporter", params, None)

        # Assert
        self.assertEqual(app_url, "http://localhost:8080")
        self.assertEqual(token, "test-token-abc")
        mock_prepare.assert_called_once_with("pdf-exporter", params)
        mock_container.with_volume_mapping.assert_called_once_with("/tmp/systest", "/opt/polarion/polarion/extensions/")
        mock_container.start.assert_called_once()
        self.mock_read_initial_password.assert_called_once_with(mock_container)
        mock_setup.assert_called_once_with("http://localhost:8080", GENERATED_VALUE)
        self.assertEqual(GENERATED_VALUE, helper.initial_password)
        self.assertEqual(helper.polarion_container, mock_container)

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.join_network")
    @patch("python_sbb_polarion.testing.testcontainers_helper.time.sleep")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.setup_polarion_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.prepare_systest_extensions")
    @patch("python_sbb_polarion.testing.testcontainers_helper.DockerContainer")
    def test_create_polarion_container_prepares_properties_trust_and_network(self, mock_docker_container_class: Mock, mock_prepare: Mock, mock_setup: Mock, mock_sleep: Mock, mock_join: Mock) -> None:
        """Test that a configured run mounts the certificates, replaces the entrypoint and joins the network."""
        # Arrange
        with tempfile.TemporaryDirectory() as directory:
            certificate: pathlib.Path = pathlib.Path(directory) / "ca.pem"
            certificate.write_text("an authority")
            params: PolarionContainerParameters = PolarionContainerParameters(
                polarion_image_name="polarion:latest",
                weasyprint_service_image_name="",
                extension_version="1.0.0",
                additional_bundles=None,
                polarion_network="a-network",
                extra_properties={"a.property": "a value"},
                ca_certificate_files=[str(certificate)],
            )

            mock_container: Mock = Mock()
            mock_wrapped: Mock = Mock()
            mock_wrapped.short_id = "pol123"
            mock_container.get_wrapped_container.return_value = mock_wrapped
            mock_container.get_exposed_port.return_value = "8080"
            for method in ("with_bind_ports", "with_name", "with_volume_mapping", "with_env", "with_kwargs"):
                getattr(mock_container, method).return_value = mock_container
            mock_docker_container_class.return_value = mock_container
            mock_setup.return_value = "test-token-abc"
            mock_prepare.return_value = "/tmp/systest"

            helper: TestContainersHelper = TestContainersHelper()

            # Act
            helper.create_polarion_container("pdf-exporter", params, None)
            self.addCleanup(shutil.rmtree, str(helper.ca_certificates_root), True)

            # Assert
            staged: str = str(helper.ca_certificates_root)
            mock_container.with_volume_mapping.assert_any_call(staged, "/tmp/ca-certificates")
            entrypoint: list[str] = mock_container.with_kwargs.call_args.kwargs["entrypoint"]
            self.assertEqual(["/bin/sh", "-c"], entrypoint[:2])
            self.assertIn("keytool -importcert", entrypoint[2])
            self.assertIn("'a.property=a value'", entrypoint[2])
            self.assertTrue(entrypoint[2].endswith("exec /opt/polarion/start-all.sh"), entrypoint[2])
            mock_join.assert_called_once_with("pol123", "a-network")

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.join_network")
    @patch("python_sbb_polarion.testing.testcontainers_helper.time.sleep")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.setup_polarion_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.prepare_systest_extensions")
    @patch("python_sbb_polarion.testing.testcontainers_helper.DockerContainer")
    def test_create_polarion_container_leaves_an_unconfigured_run_alone(self, mock_docker_container_class: Mock, mock_prepare: Mock, mock_setup: Mock, mock_sleep: Mock, mock_join: Mock) -> None:
        """Test that a run configuring none of the three keeps the entrypoint and the networks of the image."""
        # Arrange
        params: PolarionContainerParameters = PolarionContainerParameters(polarion_image_name="polarion:latest", weasyprint_service_image_name="", extension_version="1.0.0", additional_bundles=None)

        mock_container: Mock = Mock()
        mock_container.get_wrapped_container.return_value = Mock(short_id="pol123")
        mock_container.get_exposed_port.return_value = "8080"
        for method in ("with_bind_ports", "with_name", "with_volume_mapping", "with_env", "with_kwargs"):
            getattr(mock_container, method).return_value = mock_container
        mock_docker_container_class.return_value = mock_container
        mock_setup.return_value = "test-token-abc"
        mock_prepare.return_value = "/tmp/systest"

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        helper.create_polarion_container("pdf-exporter", params, None)

        # Assert
        mock_container.with_kwargs.assert_not_called()
        mock_join.assert_not_called()
        self.assertIsNone(helper.ca_certificates_root)

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.resolve_host_timezone")
    @patch("python_sbb_polarion.testing.testcontainers_helper.time.sleep")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.setup_polarion_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.prepare_systest_extensions")
    @patch("python_sbb_polarion.testing.testcontainers_helper.DockerContainer")
    def test_create_polarion_container_with_weasyprint(self, mock_docker_container_class: Mock, mock_prepare: Mock, mock_setup: Mock, mock_sleep: Mock, mock_resolve_tz: Mock) -> None:
        """Test create_polarion_container with weasyprint endpoint."""
        # Arrange
        params = PolarionContainerParameters(
            polarion_image_name="polarion:latest", weasyprint_service_image_name="weasyprint:latest", extension_version="1.0.0", additional_bundles=None, admin_utility_version="2.0.0", test_data_version="3.1.1"
        )

        mock_container = Mock()
        mock_wrapped = Mock()
        mock_wrapped.short_id = "pol123"
        mock_container.get_wrapped_container.return_value = mock_wrapped
        mock_container.get_exposed_port.return_value = "8080"
        mock_container.with_bind_ports.return_value = mock_container
        mock_container.with_name.return_value = mock_container
        mock_container.with_volume_mapping.return_value = mock_container
        mock_container.with_env.return_value = mock_container
        mock_docker_container_class.return_value = mock_container

        mock_setup.return_value = "test-token"
        mock_resolve_tz.return_value = "Etc/UTC"

        mock_prepare.return_value = "/tmp/systest"

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        helper.create_polarion_container("pdf-exporter", params, "http://weasyprint:9080")

        # Assert
        mock_container.with_env.assert_any_call("WEASYPRINT_SERVICE_ENDPOINT", "http://weasyprint:9080")
        mock_container.with_env.assert_any_call("TZ", "Etc/UTC")

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.resolve_host_timezone")
    @patch("python_sbb_polarion.testing.testcontainers_helper.time.sleep")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.setup_polarion_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.prepare_systest_extensions")
    @patch("python_sbb_polarion.testing.testcontainers_helper.DockerContainer")
    def test_create_polarion_container_forwards_tz(self, mock_docker_container_class: Mock, mock_prepare: Mock, mock_setup: Mock, mock_sleep: Mock, mock_resolve_tz: Mock) -> None:
        """Test create_polarion_container forwards the resolved host timezone to the container."""
        # Arrange
        params = PolarionContainerParameters(polarion_image_name="polarion:latest", weasyprint_service_image_name="", extension_version="1.0.0", additional_bundles=None, admin_utility_version="2.0.0", test_data_version="3.1.1")

        mock_container = Mock()
        mock_wrapped = Mock()
        mock_wrapped.short_id = "pol789"
        mock_container.get_wrapped_container.return_value = mock_wrapped
        mock_container.get_exposed_port.return_value = "8080"
        mock_container.with_bind_ports.return_value = mock_container
        mock_container.with_name.return_value = mock_container
        mock_container.with_volume_mapping.return_value = mock_container
        mock_container.with_env.return_value = mock_container
        mock_docker_container_class.return_value = mock_container

        mock_setup.return_value = "test-token-tz"
        mock_resolve_tz.return_value = "Europe/Zurich"

        mock_prepare.return_value = "/tmp/systest"

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        helper.create_polarion_container("pdf-exporter", params, None)

        # Assert
        mock_container.with_env.assert_called_once_with("TZ", "Europe/Zurich")

    @patch("python_sbb_polarion.testing.testcontainers_helper.time.sleep")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.setup_polarion_container")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.prepare_systest_extensions")
    @patch("python_sbb_polarion.testing.testcontainers_helper.DockerContainer")
    def test_create_polarion_container_with_network(self, mock_docker_container_class: Mock, mock_prepare: Mock, mock_setup: Mock, mock_sleep: Mock) -> None:
        """Test create_polarion_container connects to network when network is set."""
        # Arrange
        params = PolarionContainerParameters(polarion_image_name="polarion:latest", weasyprint_service_image_name="", extension_version="1.0.0", additional_bundles=None, admin_utility_version="2.0.0", test_data_version="3.1.1")

        mock_container = Mock()
        mock_wrapped = Mock()
        mock_wrapped.short_id = "pol456"
        mock_container.get_wrapped_container.return_value = mock_wrapped
        mock_container.get_exposed_port.return_value = "8080"
        mock_container.with_bind_ports.return_value = mock_container
        mock_container.with_name.return_value = mock_container
        mock_container.with_volume_mapping.return_value = mock_container
        mock_container.with_env.return_value = mock_container
        mock_docker_container_class.return_value = mock_container

        mock_setup.return_value = "test-token-net"

        mock_network = Mock()

        mock_prepare.return_value = "/tmp/systest"

        helper: TestContainersHelper = TestContainersHelper()
        helper.network = mock_network

        # Act
        app_url: str
        token: str
        app_url, token = helper.create_polarion_container("pdf-exporter", params, None)

        # Assert
        self.assertEqual(app_url, "http://localhost:8080")
        self.assertEqual(token, "test-token-net")
        mock_container.start.assert_called_once()
        mock_network.connect.assert_called_once_with("pol456")

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.tear_down")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.prepare_systest_extensions")
    @patch("python_sbb_polarion.testing.testcontainers_helper.DockerContainer")
    def test_create_polarion_container_error(self, mock_docker_container_class: Mock, mock_prepare: Mock, mock_tear_down: Mock) -> None:
        """Test create_polarion_container raises ContainerSetupError on failure."""
        # Arrange
        params = PolarionContainerParameters(polarion_image_name="polarion:latest", weasyprint_service_image_name="", extension_version="1.0.0", additional_bundles=None, admin_utility_version="2.0.0", test_data_version="3.1.1")

        mock_container = Mock()
        mock_container.with_bind_ports.return_value = mock_container
        mock_container.with_name.return_value = mock_container
        mock_container.with_volume_mapping.return_value = mock_container
        mock_container.start.side_effect = Exception("Docker error")
        mock_docker_container_class.return_value = mock_container

        mock_prepare.return_value = "/tmp/systest"

        helper: TestContainersHelper = TestContainersHelper()

        # Act & Assert
        with self.assertRaises(ContainerSetupError) as context:
            helper.create_polarion_container("pdf-exporter", params, None)

        self.assertIn("Cannot setup Polarion container", str(context.exception))
        mock_tear_down.assert_called_once()


class TestTestContainersHelperResolveHostTimezone(unittest.TestCase):
    """Test TestContainersHelper.resolve_host_timezone method."""

    @patch.dict("os.environ", {"TZ": "Europe/Zurich"})
    @patch("python_sbb_polarion.testing.testcontainers_helper.tzlocal.get_localzone_name")
    def test_resolve_host_timezone_from_env(self, mock_get_localzone: Mock) -> None:
        """Test resolve_host_timezone prefers the TZ environment variable."""
        result: str = TestContainersHelper.resolve_host_timezone()

        self.assertEqual(result, "Europe/Zurich")
        mock_get_localzone.assert_not_called()

    @patch.dict("os.environ", {}, clear=True)
    @patch("python_sbb_polarion.testing.testcontainers_helper.tzlocal.get_localzone_name")
    def test_resolve_host_timezone_from_system(self, mock_get_localzone: Mock) -> None:
        """Test resolve_host_timezone falls back to the system timezone when TZ is absent."""
        mock_get_localzone.return_value = "Europe/Berlin"

        result: str = TestContainersHelper.resolve_host_timezone()

        self.assertEqual(result, "Europe/Berlin")

    @patch.dict("os.environ", {}, clear=True)
    @patch("python_sbb_polarion.testing.testcontainers_helper.tzlocal.get_localzone_name")
    def test_resolve_host_timezone_defaults_to_utc(self, mock_get_localzone: Mock) -> None:
        """Test resolve_host_timezone falls back to Etc/UTC when the timezone cannot be resolved."""
        mock_get_localzone.side_effect = zoneinfo.ZoneInfoNotFoundError("cannot resolve timezone")

        result: str = TestContainersHelper.resolve_host_timezone()

        self.assertEqual(result, "Etc/UTC")


class TestTestContainersHelperSetupPolarionContainer(unittest.TestCase):
    """Test TestContainersHelper.setup_polarion_container method."""

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.issue_security_token")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.wait_for_start_and_activate")
    @patch("python_sbb_polarion.testing.testcontainers_helper.ExtensionApiFactory.get_extension_api_by_name")
    @patch("python_sbb_polarion.testing.testcontainers_helper.PolarionRestApiConnection")
    def test_setup_polarion_container_success(self, mock_connection_class: Mock, mock_factory: Mock, mock_wait: Mock, mock_issue_token: Mock) -> None:
        """Test setup_polarion_container returns security token."""
        # Arrange
        mock_connection = Mock()
        mock_connection_class.return_value = mock_connection

        mock_admin_api = Mock(spec=PolarionAdminUtilityApi)
        mock_factory.return_value = mock_admin_api

        mock_issue_token.return_value = "security-token-123"

        # Act
        result: str = TestContainersHelper.setup_polarion_container("http://localhost:8080")

        # Assert
        self.assertEqual(result, "security-token-123")
        mock_connection_class.assert_called_once_with(url="http://localhost:8080", username="admin", password="admin")
        mock_factory.assert_called_once_with(extension_name="admin-utility", polarion_connection=mock_connection)
        mock_wait.assert_called_once_with(mock_admin_api)
        mock_issue_token.assert_called_once_with(mock_admin_api)


class TestTestContainersHelperReadInitialPassword(unittest.TestCase):
    """Test TestContainersHelper.read_initial_password method."""

    def test_reads_the_generated_value_of_polarion_2612(self) -> None:
        """An image of Polarion 2612 keeps the generated initial password of the admin in its Secrets Manager."""
        container = Mock()
        container.exec.return_value = (0, f"{GENERATED_VALUE}\n".encode())

        self.assertEqual(GENERATED_VALUE, TestContainersHelper.read_initial_password(container))
        container.exec.assert_called_once_with(
            [
                "sh",
                "-c",
                "[ -x /opt/polarion/polarion/secrets-cli/secrets-cli.sh ] || exit 127; /opt/polarion/polarion/secrets-cli/secrets-cli.sh get --key polarion.admin.user.password.key 2>/dev/null",
            ]
        )

    def test_falls_back_to_the_initial_login_without_the_secrets_manager(self) -> None:
        """An image of Polarion 2606 has no Secrets Manager CLI: the admin still logs in with the initial login."""
        container = Mock()
        container.exec.return_value = (127, b"")

        self.assertEqual(INITIAL_LOGIN, TestContainersHelper.read_initial_password(container))
        container.exec.assert_called_once()

    @patch("python_sbb_polarion.testing.testcontainers_helper.time.sleep")
    def test_tries_again_when_the_read_fails(self, mock_sleep: Mock) -> None:
        """Polarion can be reading the Secrets Manager itself while it starts, so a failed or empty read is tried again."""
        container = Mock()
        container.exec.side_effect = [(1, b""), (0, b""), (0, f"{GENERATED_VALUE}\n".encode())]

        self.assertEqual(GENERATED_VALUE, TestContainersHelper.read_initial_password(container))
        self.assertEqual(3, container.exec.call_count)
        self.assertEqual(2, mock_sleep.call_count)
        mock_sleep.assert_called_with(3)

    @patch("python_sbb_polarion.testing.testcontainers_helper.time.sleep")
    def test_raises_when_the_secrets_manager_gives_nothing(self, mock_sleep: Mock) -> None:
        """A CLI which never gives the secret raises, rather than falling back to a login Polarion 2612 rejects with 401."""
        container = Mock()
        container.exec.return_value = (1, b"")

        with self.assertRaises(PolarionStartupError) as context:
            TestContainersHelper.read_initial_password(container)

        self.assertIn("after 5 attempts, last exit code: 1", str(context.exception))
        self.assertEqual(5, container.exec.call_count)
        self.assertEqual(4, mock_sleep.call_count)

    def test_does_not_hide_an_error_of_docker(self) -> None:
        """An error of the Docker API is not taken for an image without the Secrets Manager."""
        container = Mock()
        container.exec.side_effect = docker.errors.APIError("exec failed")

        with self.assertRaises(docker.errors.APIError):
            TestContainersHelper.read_initial_password(container)

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.issue_security_token")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.wait_for_start_and_activate")
    @patch("python_sbb_polarion.testing.testcontainers_helper.ExtensionApiFactory.get_extension_api_by_name")
    @patch("python_sbb_polarion.testing.testcontainers_helper.PolarionRestApiConnection")
    def test_setup_logs_in_with_the_given_value(self, mock_connection_class: Mock, mock_factory: Mock, mock_wait: Mock, mock_issue_token: Mock) -> None:
        """setup_polarion_container logs in as the admin with the initial password it is given."""
        mock_issue_token.return_value = "token"

        TestContainersHelper.setup_polarion_container("http://localhost:8080", GENERATED_VALUE)

        mock_connection_class.assert_called_once_with(url="http://localhost:8080", username="admin", password=GENERATED_VALUE)


class TestTestContainersHelperWaitForStartAndActivate(unittest.TestCase):
    """Test TestContainersHelper.wait_for_start_and_activate method."""

    @patch("python_sbb_polarion.testing.testcontainers_helper.time.sleep")
    @patch("python_sbb_polarion.testing.testcontainers_helper.time.time")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.check_default_activation_response")
    def test_wait_for_start_and_activate_success(self, mock_check: Mock, mock_time: Mock, mock_sleep: Mock) -> None:
        """Test wait_for_start_and_activate succeeds on first try."""
        # Arrange
        mock_time.side_effect = [0, 1]  # Start time, then 1 second later

        mock_admin_api = Mock()
        mock_connection = Mock()
        mock_admin_api.polarion_connection = mock_connection

        mock_response = Mock()
        mock_response.status_code = HTTPStatus.OK
        mock_admin_api.activate_trial_license.return_value = mock_response

        # Act
        TestContainersHelper.wait_for_start_and_activate(mock_admin_api)

        # Assert
        mock_check.assert_called_once_with(mock_response)
        mock_connection.set_print_error.assert_any_call(False)
        mock_connection.set_print_error.assert_any_call(True)

    @patch("python_sbb_polarion.testing.testcontainers_helper.time.sleep")
    @patch("python_sbb_polarion.testing.testcontainers_helper.time.time")
    def test_wait_for_start_and_activate_already_active(self, mock_time: Mock, mock_sleep: Mock) -> None:
        """Test wait_for_start_and_activate treats 409 (already licensed) as ready."""
        # Arrange
        mock_time.side_effect = [0, 1]

        mock_admin_api = Mock()
        mock_connection = Mock()
        mock_admin_api.polarion_connection = mock_connection

        mock_response = Mock()
        mock_response.status_code = HTTPStatus.CONFLICT
        mock_admin_api.activate_trial_license.return_value = mock_response

        # Act - should not raise
        TestContainersHelper.wait_for_start_and_activate(mock_admin_api)

        # Assert - readiness reached without error
        mock_connection.set_print_error.assert_any_call(False)
        mock_connection.set_print_error.assert_any_call(True)

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.check_default_activation_response")
    @patch("python_sbb_polarion.testing.testcontainers_helper.time.sleep")
    @patch("python_sbb_polarion.testing.testcontainers_helper.time.time")
    def test_wait_for_start_and_activate_retries_on_503(self, mock_time: Mock, mock_sleep: Mock, mock_check: Mock) -> None:
        """Test wait_for_start_and_activate retries on 503."""
        # Arrange
        mock_time.side_effect = [0, 1, 2, 3]  # Simulating time progression

        mock_admin_api = Mock()
        mock_connection = Mock()
        mock_admin_api.polarion_connection = mock_connection

        mock_response_503 = Mock()
        mock_response_503.status_code = HTTPStatus.SERVICE_UNAVAILABLE

        mock_response_200 = Mock()
        mock_response_200.status_code = HTTPStatus.OK

        mock_admin_api.activate_trial_license.side_effect = [mock_response_503, mock_response_503, mock_response_200]

        # Act
        TestContainersHelper.wait_for_start_and_activate(mock_admin_api)

        # Assert
        self.assertEqual(mock_admin_api.activate_trial_license.call_count, 3)
        self.assertEqual(mock_sleep.call_count, 2)
        mock_check.assert_called_once_with(mock_response_200)

    @patch("python_sbb_polarion.testing.testcontainers_helper.time.sleep")
    @patch("python_sbb_polarion.testing.testcontainers_helper.time.time")
    def test_wait_for_start_and_activate_raises_on_error_status(self, mock_time: Mock, mock_sleep: Mock) -> None:
        """Test wait_for_start_and_activate raises PolarionStartupError on non-200/503 status."""
        # Arrange
        mock_time.side_effect = [0, 1]

        mock_admin_api = Mock()
        mock_connection = Mock()
        mock_admin_api.polarion_connection = mock_connection

        mock_response = Mock()
        mock_response.status_code = HTTPStatus.INTERNAL_SERVER_ERROR
        mock_response.content = b"Internal server error"
        mock_admin_api.activate_trial_license.return_value = mock_response

        # Act & Assert
        with self.assertRaises(PolarionStartupError) as context:
            TestContainersHelper.wait_for_start_and_activate(mock_admin_api)

        self.assertIn("Polarion license activation failure", str(context.exception))
        self.assertIn("status = 500", str(context.exception))
        mock_connection.set_print_error.assert_any_call(True)  # Should be called in finally block

    @patch("python_sbb_polarion.testing.testcontainers_helper.time.sleep")
    @patch("python_sbb_polarion.testing.testcontainers_helper.time.time")
    def test_wait_for_start_and_activate_error_status_no_content(self, mock_time: Mock, mock_sleep: Mock) -> None:
        """Test wait_for_start_and_activate raises with empty message when the response has no content."""
        # Arrange
        mock_time.side_effect = [0, 1]

        mock_admin_api = Mock()
        mock_connection = Mock()
        mock_admin_api.polarion_connection = mock_connection

        mock_response = Mock()
        mock_response.status_code = HTTPStatus.INTERNAL_SERVER_ERROR
        mock_response.content = None
        mock_admin_api.activate_trial_license.return_value = mock_response

        # Act & Assert
        with self.assertRaises(PolarionStartupError) as context:
            TestContainersHelper.wait_for_start_and_activate(mock_admin_api)

        self.assertIn("Polarion license activation failure", str(context.exception))
        self.assertIn("message = ", str(context.exception))

    @patch("python_sbb_polarion.testing.testcontainers_helper.time.sleep")
    @patch("python_sbb_polarion.testing.testcontainers_helper.time.time")
    def test_wait_for_start_and_activate_timeout(self, mock_time: Mock, mock_sleep: Mock) -> None:
        """Test wait_for_start_and_activate raises PolarionStartupError on timeout."""
        # Arrange - need multiple time values for while loop condition checking
        mock_time.side_effect = [0, 1, 2, 601]  # Final check shows timeout

        mock_admin_api = Mock()
        mock_connection = Mock()
        mock_admin_api.polarion_connection = mock_connection

        mock_response = Mock()
        mock_response.status_code = HTTPStatus.SERVICE_UNAVAILABLE
        mock_admin_api.activate_trial_license.return_value = mock_response

        # Act & Assert
        with self.assertRaises(PolarionStartupError) as context:
            TestContainersHelper.wait_for_start_and_activate(mock_admin_api)

        self.assertIn("Polarion start timeout", str(context.exception))
        mock_connection.set_print_error.assert_any_call(True)


class TestTestContainersHelperCreateHostExtensionsRoot(unittest.TestCase):
    """Test TestContainersHelper.create_host_extensions_root method."""

    @patch("python_sbb_polarion.testing.testcontainers_helper.tempfile.gettempdir")
    def test_create_host_extensions_root_returns_and_stores_root(self, mock_gettempdir: Mock) -> None:
        """Test create_host_extensions_root returns the root and keeps it for tear down."""
        # Arrange
        mock_gettempdir.return_value = "/tmp"

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        result: str = helper.create_host_extensions_root()

        # Assert
        self.assertEqual(result, "/tmp/systest")
        self.assertEqual(helper.systest_extensions_root, "/tmp/systest")


class TestTestContainersHelperCreateHostExtensionsPath(unittest.TestCase):
    """Test TestContainersHelper.create_host_extensions_path method."""

    @patch("python_sbb_polarion.testing.testcontainers_helper.pathlib.Path")
    @patch("python_sbb_polarion.testing.testcontainers_helper.shutil.rmtree")
    def test_create_host_extensions_path_creates_new_path(self, mock_rmtree: Mock, mock_path_class: Mock) -> None:
        """Test create_host_extensions_path creates new directory."""
        # Arrange
        mock_path_instance = Mock()
        mock_path_instance.exists.return_value = False
        mock_path_class.return_value = mock_path_instance

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        result: str = helper.create_host_extensions_path("/tmp/systest")

        # Assert
        self.assertEqual(result, "/tmp/systest/sbb-extensions/eclipse/plugins")
        mock_rmtree.assert_not_called()
        mock_path_instance.mkdir.assert_called_once_with(parents=True)

    @patch("python_sbb_polarion.testing.testcontainers_helper.pathlib.Path")
    @patch("python_sbb_polarion.testing.testcontainers_helper.shutil.rmtree")
    def test_create_host_extensions_path_removes_existing(self, mock_rmtree: Mock, mock_path_class: Mock) -> None:
        """Test create_host_extensions_path removes existing directory first."""
        # Arrange
        mock_path_instance = Mock()
        mock_path_instance.exists.return_value = True
        mock_path_class.return_value = mock_path_instance

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        result: str = helper.create_host_extensions_path("/tmp/systest")

        # Assert
        self.assertEqual(result, "/tmp/systest/sbb-extensions/eclipse/plugins")
        mock_rmtree.assert_called_once_with("/tmp/systest/sbb-extensions/eclipse/plugins")
        mock_path_instance.mkdir.assert_called_once_with(parents=True)


class TestTestContainersHelperIssueSecurityToken(unittest.TestCase):
    """Test TestContainersHelper.issue_security_token method."""

    @patch("python_sbb_polarion.testing.testcontainers_helper.timedelta")
    @patch("python_sbb_polarion.testing.testcontainers_helper.datetime")
    def test_issue_security_token_success(self, mock_datetime_class: Mock, mock_timedelta_class: Mock) -> None:
        """Test issue_security_token creates a uniquely named security token."""
        # Arrange
        from datetime import timedelta as real_timedelta

        mock_now = Mock()
        mock_now.strftime.return_value = "20240101120000000000"
        mock_future = Mock()
        mock_future.strftime.return_value = "2024-01-01T12:05:00Z"
        mock_now.__add__ = Mock(return_value=mock_future)
        mock_datetime_class.now.return_value = mock_now
        mock_timedelta_class.return_value = real_timedelta(minutes=5)

        mock_admin_api = Mock()
        mock_response = Mock()
        mock_response.status_code = HTTPStatus.OK
        mock_response.json.return_value = {"token": "test-token-123"}
        mock_admin_api.create_token.return_value = mock_response

        # Act
        result: str = TestContainersHelper.issue_security_token(mock_admin_api)

        # Assert
        self.assertEqual(result, "test-token-123")
        mock_admin_api.create_token.assert_called_once()
        # Token name is unique (timestamped), not a fixed string that could collide on a reused SUT
        token_name: str = mock_admin_api.create_token.call_args[0][0]
        self.assertTrue(token_name.startswith("systest-"))

    def test_issue_security_token_failure_raises(self) -> None:
        """Test issue_security_token raises PolarionStartupError when no token is returned."""
        # Arrange
        mock_admin_api = Mock()
        mock_response = Mock()
        mock_response.status_code = HTTPStatus.INTERNAL_SERVER_ERROR
        mock_response.text = "Illegal base64 character"
        mock_admin_api.create_token.return_value = mock_response

        # Act & Assert
        with self.assertRaises(PolarionStartupError) as context:
            TestContainersHelper.issue_security_token(mock_admin_api)

        self.assertIn("Failed to issue security token", str(context.exception))
        self.assertIn("status = 500", str(context.exception))

    def test_issue_security_token_non_json_body_raises(self) -> None:
        """Test issue_security_token raises PolarionStartupError on a non-JSON 200 body."""
        # Arrange
        mock_admin_api = Mock()
        mock_response = Mock()
        mock_response.status_code = HTTPStatus.OK
        mock_response.json.side_effect = ValueError("No JSON object could be decoded")
        mock_response.text = "<html>maintenance</html>"
        mock_admin_api.create_token.return_value = mock_response

        # Act & Assert
        with self.assertRaises(PolarionStartupError) as context:
            TestContainersHelper.issue_security_token(mock_admin_api)

        self.assertIn("Failed to issue security token", str(context.exception))
        self.assertIn("status = 200", str(context.exception))


class TestTestContainersHelperCreateNetwork(unittest.TestCase):
    """Test TestContainersHelper.create_network method."""

    @patch("python_sbb_polarion.testing.testcontainers_helper.docker.from_env")
    def test_create_network_success(self, mock_docker: Mock) -> None:
        """Test create_network creates Docker network."""
        # Arrange
        mock_client = Mock()
        mock_network = Mock()
        mock_client.networks.create.return_value = mock_network
        mock_docker.return_value = mock_client

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        helper.create_network("test-network")

        # Assert
        self.assertEqual(helper.network, mock_network)
        mock_client.networks.create.assert_called_once_with("test-network", driver="bridge")


class TestTestContainersHelperTearDown(unittest.TestCase):
    """Test TestContainersHelper.tear_down method."""

    @patch("python_sbb_polarion.testing.testcontainers_helper.shutil.rmtree")
    @patch("python_sbb_polarion.testing.testcontainers_helper.pathlib.Path")
    def test_tear_down_cleans_all_resources(self, mock_path_class: Mock, mock_rmtree: Mock) -> None:
        """Test tear_down stops containers and removes resources."""
        # Arrange
        helper: TestContainersHelper = TestContainersHelper()

        mock_weasyprint_container = Mock()
        mock_weasyprint_wrapped = Mock()
        mock_weasyprint_container.get_wrapped_container.return_value = mock_weasyprint_wrapped
        helper.weasyprint_service_container = mock_weasyprint_container

        mock_polarion_container = Mock()
        mock_polarion_wrapped = Mock()
        mock_polarion_container.get_wrapped_container.return_value = mock_polarion_wrapped
        helper.polarion_container = mock_polarion_container

        mock_network = Mock()
        helper.network = mock_network

        helper.systest_extensions_root = "/tmp/systest"
        mock_path_instance = Mock()
        mock_path_instance.exists.return_value = True
        mock_path_class.return_value = mock_path_instance

        # Act
        helper.tear_down()

        # Assert
        mock_weasyprint_container.stop.assert_called_once()
        mock_polarion_container.stop.assert_called_once()
        mock_rmtree.assert_called_once_with("/tmp/systest")
        mock_network.remove.assert_called_once()

    def test_tear_down_handles_none_containers(self) -> None:
        """Test tear_down handles None containers gracefully."""
        # Arrange
        helper: TestContainersHelper = TestContainersHelper()
        helper.weasyprint_service_container = None
        helper.polarion_container = None
        helper.network = None
        helper.systest_extensions_root = None

        # Act - should not raise
        helper.tear_down()

        # Assert - no exception raised


class TestTestContainersHelperPrepareSystemTestExtensions(unittest.TestCase):
    """Test TestContainersHelper.prepare_systest_extensions method."""

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.copy_dependency")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_host_extensions_path")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_host_extensions_root")
    def test_prepare_systest_extensions_without_additional_bundles(self, mock_create_root: Mock, mock_create_path: Mock, mock_copy: Mock) -> None:
        """Test prepare_systest_extensions copies required extensions and returns the root."""
        # Arrange
        mock_create_root.return_value = "/tmp/systest"
        mock_create_path.return_value = "/tmp/systest/plugins"

        params = PolarionContainerParameters(
            polarion_image_name="polarion:latest",
            weasyprint_service_image_name="",
            extension_version="1.0.0",
            additional_bundles=None,
            admin_utility_version="2.0.0",
            test_data_version="3.1.1",
        )

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        systest_extensions_root: str = helper.prepare_systest_extensions("pdf-exporter", params)

        # Assert
        self.assertEqual(systest_extensions_root, "/tmp/systest")
        mock_create_path.assert_called_once_with("/tmp/systest")
        self.assertEqual(mock_copy.call_count, 3)
        mock_copy.assert_any_call("/tmp/systest/plugins", "ch.sbb.polarion.extensions", "ch.sbb.polarion.extension.pdf-exporter", "1.0.0")
        mock_copy.assert_any_call("/tmp/systest/plugins", "ch.sbb.polarion.extensions", "ch.sbb.polarion.extension.admin-utility", "2.0.0")
        mock_copy.assert_any_call("/tmp/systest/plugins", "ch.sbb.polarion.extensions", "ch.sbb.polarion.extension.test-data", "3.1.1")

    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.copy_dependency")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_host_extensions_path")
    @patch("python_sbb_polarion.testing.testcontainers_helper.TestContainersHelper.create_host_extensions_root")
    def test_prepare_systest_extensions_with_additional_bundles(self, mock_create_root: Mock, mock_create_path: Mock, mock_copy: Mock) -> None:
        """Test prepare_systest_extensions includes additional bundles."""
        # Arrange
        mock_create_root.return_value = "/tmp/systest"
        mock_create_path.return_value = "/tmp/systest/plugins"

        additional: list[ArtifactInfo] = [ArtifactInfo("com.example", "extra-bundle", "3.0.0")]
        params: PolarionContainerParameters = PolarionContainerParameters(
            polarion_image_name="polarion:latest",
            weasyprint_service_image_name="",
            extension_version="1.0.0",
            additional_bundles=additional,
            admin_utility_version="2.0.0",
            test_data_version="3.1.1",
        )

        helper: TestContainersHelper = TestContainersHelper()

        # Act
        helper.prepare_systest_extensions("pdf-exporter", params)

        # Assert
        self.assertEqual(mock_copy.call_count, 4)
        mock_copy.assert_any_call("/tmp/systest/plugins", "ch.sbb.polarion.extensions", "ch.sbb.polarion.extension.pdf-exporter", "1.0.0")
        mock_copy.assert_any_call("/tmp/systest/plugins", "ch.sbb.polarion.extensions", "ch.sbb.polarion.extension.admin-utility", "2.0.0")
        mock_copy.assert_any_call("/tmp/systest/plugins", "ch.sbb.polarion.extensions", "ch.sbb.polarion.extension.test-data", "3.1.1")
        mock_copy.assert_any_call("/tmp/systest/plugins", "com.example", "extra-bundle", "3.0.0")


class TestPolarionPreparation(unittest.TestCase):
    """Test the properties and certificates prepared before Polarion starts."""

    def test_parse_properties_reads_pairs(self) -> None:
        """Test that pairs separated by ';' become a mapping."""
        parsed: dict[str, str] = TestContainersHelper.parse_properties("first.name=first value; second.name=second")

        self.assertEqual({"first.name": "first value", "second.name": "second"}, parsed)

    def test_parse_properties_ignores_entries_without_a_value(self) -> None:
        """Test that an entry without '=' is dropped rather than guessed at."""
        parsed: dict[str, str] = TestContainersHelper.parse_properties("kept=value;dropped;=also dropped")

        self.assertEqual({"kept": "value"}, parsed)

    def test_parse_properties_of_nothing_is_empty(self) -> None:
        """Test that an unset value produces no properties."""
        self.assertEqual({}, TestContainersHelper.parse_properties(None))
        self.assertEqual({}, TestContainersHelper.parse_properties(""))

    def test_no_preparation_where_nothing_was_configured(self) -> None:
        """Test that the image keeps its own entrypoint when there is nothing to prepare."""
        self.assertEqual("", TestContainersHelper.build_preparation_command(None, with_certificates=False))
        self.assertEqual("", TestContainersHelper.build_preparation_command({}, with_certificates=False))

    def test_preparation_appends_properties_and_starts_polarion(self) -> None:
        """Test that a property is appended and the start script still runs."""
        command: str = TestContainersHelper.build_preparation_command({"a.property": "a value"}, with_certificates=False)

        self.assertIn("'a.property=a value' >> /opt/polarion/etc/polarion.properties", command)
        self.assertTrue(command.endswith("exec /opt/polarion/start-all.sh"), command)

    def test_preparation_imports_certificates(self) -> None:
        """Test that mounted certificates are imported into the truststore of the JVM."""
        command: str = TestContainersHelper.build_preparation_command(None, with_certificates=True)

        self.assertIn("keytool -importcert", command)
        self.assertIn("/opt/java/openjdk/lib/security/cacerts", command)
        self.assertTrue(command.endswith("exec /opt/polarion/start-all.sh"), command)

    def test_certificates_are_staged_into_one_directory(self) -> None:
        """Test that the named files are copied to a single directory to mount."""
        helper: TestContainersHelper = TestContainersHelper()
        with tempfile.TemporaryDirectory() as source:
            first: pathlib.Path = pathlib.Path(source) / "first.pem"
            first.write_text("first")
            second: pathlib.Path = pathlib.Path(source) / "second.pem"
            second.write_text("second")

            staged: str | None = helper.stage_ca_certificates([str(first), str(second)])
            self.addCleanup(shutil.rmtree, str(staged), True)

            self.assertIsNotNone(staged)
            self.assertEqual({"0-first.pem", "1-second.pem"}, {path.name for path in pathlib.Path(str(staged)).iterdir()})

    def test_nothing_is_staged_without_certificates(self) -> None:
        """Test that no directory is made where nothing is to be trusted."""
        helper: TestContainersHelper = TestContainersHelper()

        self.assertIsNone(helper.stage_ca_certificates(None))
        self.assertIsNone(helper.stage_ca_certificates([]))
        self.assertIsNone(helper.stage_ca_certificates([""]))

    def test_a_value_with_an_apostrophe_survives_the_shell(self) -> None:
        """Test that a property value is quoted rather than wrapped in quotes."""
        command: str = TestContainersHelper.build_preparation_command({"a.property": "it's set"}, with_certificates=False)

        self.assertIn("'a.property=it'\"'\"'s set'", command)

    def test_a_failing_import_stops_the_start(self) -> None:
        """Test that Polarion does not start with an authority which could not be imported."""
        command: str = TestContainersHelper.build_preparation_command(None, with_certificates=True)

        self.assertIn("|| exit 1", command)

    def test_nothing_is_staged_when_a_certificate_is_missing(self) -> None:
        """Test that a wrong path leaves no directory behind."""
        helper: TestContainersHelper = TestContainersHelper()

        with self.assertRaises(ContainerSetupError):
            helper.stage_ca_certificates(["/no/such/certificate.pem"])

        self.assertIsNone(helper.ca_certificates_root)

    def test_a_secret_is_written_before_the_start(self) -> None:
        """Test that a secret is seeded through the cli of the image, out of a mounted file."""
        command: str = TestContainersHelper.build_preparation_command(None, with_certificates=False, secret_files={"a.secret": "/tmp/polarion-secrets/0"})

        self.assertIn("secrets-cli.sh add --key a.secret", command)
        self.assertIn('"$polarion_secret_value" "$polarion_secret_value"', command)
        self.assertIn("chown -R polarion:psvnadm /opt/polarion/etc/secrets-manager", command)
        self.assertTrue(command.endswith("exec /opt/polarion/start-all.sh"), command)

    def test_the_value_of_a_secret_is_removed_as_it_is_read(self) -> None:
        """Test that nothing in the container holds the value once Polarion runs."""
        command: str = TestContainersHelper.build_preparation_command(None, with_certificates=False, secret_files={"a.secret": "/tmp/polarion-secrets/0"})

        self.assertIn("rm -f /tmp/polarion-secrets/0", command)
        self.assertNotIn("a-value", command)

    def test_a_secret_which_was_read_is_not_seeded_again(self) -> None:
        """Test that a container started a second time seeds nothing twice."""
        command: str = TestContainersHelper.build_preparation_command(None, with_certificates=False, secret_files={"a.secret": "/tmp/polarion-secrets/0"})

        self.assertIn("if [ -f /tmp/polarion-secrets/0 ]; then", command)

    def test_a_failing_seed_stops_the_start(self) -> None:
        """Test that every step of the seeding stops the start: the read, the write and the ownership."""
        command: str = TestContainersHelper.build_preparation_command(None, with_certificates=False, secret_files={"a.secret": "/tmp/polarion-secrets/0"})

        self.assertEqual(3, command.count("|| exit 1"), command)

    def test_no_secret_leaves_the_store_alone(self) -> None:
        """Test that a run seeding nothing neither calls the cli nor touches the store."""
        command: str = TestContainersHelper.build_preparation_command({"a.property": "a value"}, with_certificates=False, secret_files={})

        self.assertNotIn("secrets-cli", command)
        self.assertNotIn("chown", command)

    def test_secrets_are_staged_as_files(self) -> None:
        """Test that each value is written to its own file and returned under the key it belongs to."""
        helper: TestContainersHelper = TestContainersHelper()

        files: dict[str, str] = helper.stage_secrets({"first.secret": "first value", "second.secret": "second value"})
        self.addCleanup(shutil.rmtree, str(helper.secrets_root), True)

        self.assertEqual({"first.secret": "/tmp/polarion-secrets/0", "second.secret": "/tmp/polarion-secrets/1"}, files)
        staged: pathlib.Path = pathlib.Path(str(helper.secrets_root))
        self.assertEqual("first value", (staged / "0").read_text())
        self.assertEqual("second value", (staged / "1").read_text())

    def test_a_staged_value_is_readable_by_nobody_else(self) -> None:
        """Test that the value is on disk under a mode no umask can widen."""
        helper: TestContainersHelper = TestContainersHelper()

        helper.stage_secrets({"a.secret": "a value"})
        self.addCleanup(shutil.rmtree, str(helper.secrets_root), True)

        self.assertEqual(0o600, (pathlib.Path(str(helper.secrets_root)) / "0").stat().st_mode & 0o777)

    def test_nothing_is_staged_without_secrets(self) -> None:
        """Test that a run seeding nothing makes no directory."""
        helper: TestContainersHelper = TestContainersHelper()

        self.assertEqual({}, helper.stage_secrets(None))
        self.assertEqual({}, helper.stage_secrets({}))
        self.assertIsNone(helper.secrets_root)

    def test_a_directory_which_cannot_be_read_stops_the_start(self) -> None:
        """Test that traversal is what is tested, since existence is true for anyone who reads /tmp."""
        command: str = TestContainersHelper.build_preparation_command(None, with_certificates=False, secret_files={"a.secret": "/tmp/polarion-secrets/0"})

        self.assertIn("[ -x /tmp/polarion-secrets ] ||", command)
        self.assertNotIn("[ -d /tmp/polarion-secrets ]", command)

    def test_a_value_which_cannot_be_read_stops_the_start(self) -> None:
        """Test that a file seen but not read fails instead of seeding an empty secret.

        Inside the pipeline the status belongs to the cli, so the value is read into a variable first
        and the emptiness of that variable is what is tested.
        """
        command: str = TestContainersHelper.build_preparation_command(None, with_certificates=False, secret_files={"a.secret": "/tmp/polarion-secrets/0"})

        self.assertIn("polarion_secret_value=$(cat /tmp/polarion-secrets/0) || exit 1", command)
        self.assertIn('[ -n "$polarion_secret_value" ] ||', command)

    def test_a_secret_without_a_value_is_refused(self) -> None:
        """Test that a key with no value is named rather than seeded empty."""
        with self.assertRaises(ContainerSetupError) as context:
            TestContainersHelper.parse_secrets("a.secret=;other.secret=kept")

        self.assertIn("a.secret", str(context.exception))

    def test_a_value_holding_the_separator_is_refused(self) -> None:
        """Test that a value carrying ';' is refused rather than seeded truncated."""
        with self.assertRaises(ContainerSetupError) as context:
            TestContainersHelper.parse_secrets("a.secret=first;second")

        self.assertIn("key=value", str(context.exception))
        self.assertNotIn("second", str(context.exception))

    def test_a_key_which_expanded_to_nothing_is_refused(self) -> None:
        """Test that a nameless entry stops the run rather than seeding nothing at all.

        It carries an '=', so the separator check passes it, and the shared parser then drops it: the
        result is an empty mapping, which reads as "seed nothing" and fails once Polarion is up.
        """
        with self.assertRaises(ContainerSetupError) as context:
            TestContainersHelper.parse_secrets("=a value")

        self.assertIn("both halves", str(context.exception))
        self.assertNotIn("a value", str(context.exception))

    def test_secrets_are_read_like_properties(self) -> None:
        """Test that the pairs are read the same way the properties are."""
        self.assertEqual({"a.secret": "a value"}, TestContainersHelper.parse_secrets("a.secret=a value"))
        self.assertEqual({}, TestContainersHelper.parse_secrets(None))

    def test_a_failing_append_stops_the_start(self) -> None:
        """Test that Polarion does not start where a property could not be written."""
        command: str = TestContainersHelper.build_preparation_command({"a.property": "a value"}, with_certificates=False)

        self.assertIn(">> /opt/polarion/etc/polarion.properties || exit 1", command)

    def test_certificates_sharing_a_name_both_arrive(self) -> None:
        """Test that two authorities named alike do not overwrite each other."""
        helper: TestContainersHelper = TestContainersHelper()
        with tempfile.TemporaryDirectory() as first_directory, tempfile.TemporaryDirectory() as second_directory:
            first: pathlib.Path = pathlib.Path(first_directory) / "ca.pem"
            first.write_text("first")
            second: pathlib.Path = pathlib.Path(second_directory) / "ca.pem"
            second.write_text("second")

            staged: str | None = helper.stage_ca_certificates([str(first), str(second)])
            self.addCleanup(shutil.rmtree, str(staged), True)

            contents: set[str] = {path.read_text() for path in pathlib.Path(str(staged)).iterdir()}
            self.assertEqual({"first", "second"}, contents)

    def test_a_missing_certificate_is_reported(self) -> None:
        """Test that a file which is not there names itself, rather than failing at container start."""
        helper: TestContainersHelper = TestContainersHelper()

        with self.assertRaises(ContainerSetupError) as context:
            helper.stage_ca_certificates(["/no/such/certificate.pem"])

        self.assertIn("/no/such/certificate.pem", str(context.exception))


class TestJoinNetwork(unittest.TestCase):
    """Test joining a network created outside the run."""

    @patch("python_sbb_polarion.testing.testcontainers_helper.docker.from_env")
    def test_the_container_is_connected(self, mock_from_env: Mock) -> None:
        """Test that the container joins the named network."""
        network: Mock = Mock()
        mock_from_env.return_value.networks.get.return_value = network

        TestContainersHelper.join_network("abc123", "a-network")

        mock_from_env.return_value.networks.get.assert_called_once_with("a-network")
        network.connect.assert_called_once_with("abc123")

    @patch("python_sbb_polarion.testing.testcontainers_helper.docker.from_env")
    def test_a_network_which_is_not_there_names_itself(self, mock_from_env: Mock) -> None:
        """Test that a wrong network name is reported instead of a bare docker 404."""
        mock_from_env.return_value.networks.get.side_effect = docker.errors.NotFound("no such network")

        with self.assertRaises(ContainerSetupError) as context:
            TestContainersHelper.join_network("abc123", "no-such-network")

        self.assertIn("no-such-network", str(context.exception))


if __name__ == "__main__":
    unittest.main()
