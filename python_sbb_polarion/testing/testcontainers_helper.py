from __future__ import annotations

import logging
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import tempfile
import time
import zoneinfo
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import TYPE_CHECKING

import docker
import docker.errors
import tzlocal
from testcontainers.core.container import DockerContainer

from python_sbb_polarion.core.base import PolarionRestApiConnection
from python_sbb_polarion.core.factory import ExtensionApiFactory
from python_sbb_polarion.types import Header, JsonValue, MediaType
from python_sbb_polarion.util.argparse import get_script_arguments


if TYPE_CHECKING:
    import argparse
    from collections.abc import Iterator

    from docker.models.networks import Network
    from requests import Response

    from python_sbb_polarion.extensions.admin_utility import PolarionAdminUtilityApi


logger = logging.getLogger(__name__)


TIMEOUT_IN_SEC = 300
DEFAULT_TIMEZONE = "Etc/UTC"
INITIAL_LOGIN = "admin"
# The installer of Polarion 2612 generates the initial password of the admin, keeps it in the Secrets Manager of
# Polarion under this entry and stores its hash in the database, which Polarion 2612 reads passwords from. An image
# without the Secrets Manager, as of Polarion 2606, still has the password of INITIAL_LOGIN.
SECRETS_CLI_PATH = "/opt/polarion/polarion/secrets-cli/secrets-cli.sh"
SECRETS_MANAGER_ADMIN_ENTRY = "polarion.admin.user.password.key"
# The exit code of the read when the image has no Secrets Manager CLI, the only case which falls back to INITIAL_LOGIN
SECRETS_CLI_ABSENT_EXIT_CODE = 127
# Polarion can be reading the Secrets Manager itself while it starts, so a failed read is tried again
ADMIN_LOOKUP_ATTEMPTS = 5
ADMIN_LOOKUP_INTERVAL_SEC = 3
POLARION_EXTENSIONS_PATH = "/opt/polarion/polarion/extensions/"
DEFAULT_ADMIN_UTILITY_VERSION = "5.0.3"
DEFAULT_TEST_DATA_VERSION = "5.1.0"
WEASYPRINT_NETWORK = "test-weasyprint-network"
POLARION_PROPERTIES_PATH = "/opt/polarion/etc/polarion.properties"
POLARION_TRUSTSTORE_PATH = "/opt/java/openjdk/lib/security/cacerts"
POLARION_TRUSTSTORE_PASSWORD = "changeit"  # noqa: S105 - the documented default of a JDK truststore
POLARION_START_SCRIPT = "/opt/polarion/start-all.sh"
POLARION_SECRETS_CLI = "/opt/polarion/polarion/secrets-cli/secrets-cli.sh"
POLARION_SECRETS_STORE = "/opt/polarion/etc/secrets-manager"
POLARION_SECRETS_OWNER = "polarion:psvnadm"
SECRETS_PATH = "/tmp/polarion-secrets"  # noqa: S108 - a path inside the container, removed as it is read
CA_CERTIFICATES_PATH = "/tmp/ca-certificates"  # noqa: S108 - a path inside the container, read only


class TestContainersHelper:
    """Helper for managing Polarion test containers"""

    polarion_container: DockerContainer | None = None
    # The initial password of the admin of the started Polarion container, which only the harness knows
    initial_password: str | None = None
    weasyprint_service_container: DockerContainer | None = None
    bulk_processing_service_container: DockerContainer | None = None
    network: Network | None = None
    systest_extensions_root: str | None = None
    ca_certificates_root: str | None = None
    bulk_processing_ca_root: str | None = None
    secrets_root: str | None = None

    def create_test_container_if_required(self, extension_name: str) -> None:
        args: argparse.Namespace = get_script_arguments()
        parameters: PolarionContainerParameters = TestContainersHelper.get_parameters(args)

        # Polarion: connect to an already-running SUT when its URL is given, otherwise start a
        # container. The SUT is expected to be provisioned (extensions installed) by the orchestrator;
        # here we only activate the trial license and issue a security token against it.
        if parameters.polarion_sut_url:
            # The SUT manages its own WeasyPrint and bulk processing service, so we neither start nor wire them here.
            if parameters.weasyprint_service_url or parameters.weasyprint_service_image_name:
                logger.info("Polarion SUT URL is set; ignoring WeasyPrint configuration (the SUT manages its own service)")
            if parameters.bulk_processing_service_url or parameters.bulk_processing_service_image_name:
                logger.info("Polarion SUT URL is set; ignoring bulk processing configuration (the SUT manages its own service)")
            logger.info("Using pre-started Polarion SUT at: %s", parameters.polarion_sut_url)
            token: str = self.setup_polarion_container(parameters.polarion_sut_url)
            os.environ["APP_URL"] = parameters.polarion_sut_url
            os.environ["APP_TOKEN"] = token
        elif parameters.polarion_image_name:
            # Resolve the WeasyPrint endpoint only when we start Polarion ourselves: prefer an
            # already-running service (e.g. a GitHub Actions service container) over starting one.
            weasyprint_service_endpoint: str | None
            if parameters.weasyprint_service_url:
                logger.info("Using pre-started Weasyprint service at: %s", parameters.weasyprint_service_url)
                weasyprint_service_endpoint = parameters.weasyprint_service_url
            elif parameters.weasyprint_service_image_name:
                self.create_network(WEASYPRINT_NETWORK)
                weasyprint_service_endpoint = self.create_weasyprint_service_container(parameters)
            else:
                weasyprint_service_endpoint = None

            # The bulk processing service converts each document through WeasyPrint, so it only makes
            # sense alongside one. Prefer an already-running service over starting one, like WeasyPrint.
            bulk_processing_service_endpoint: str | None
            if parameters.bulk_processing_service_url:
                logger.info("Using pre-started bulk processing service at: %s", parameters.bulk_processing_service_url)
                bulk_processing_service_endpoint = parameters.bulk_processing_service_url
            elif parameters.bulk_processing_service_image_name:
                if not weasyprint_service_endpoint:
                    self.tear_down()
                    raise ContainerSetupError("The bulk processing service needs a WeasyPrint service; set its image or URL too")
                if self.network is None and not parameters.polarion_network:
                    # Polarion reaches the bulk service by container name, which resolves only over a
                    # shared user-defined network. A pre-started WeasyPrint URL leaves none (no local
                    # WeasyPrint image created it), so create one here for the two to share.
                    self.create_network(WEASYPRINT_NETWORK)
                bulk_processing_service_endpoint = self.create_bulk_processing_service_container(parameters, weasyprint_service_endpoint)
            else:
                bulk_processing_service_endpoint = None

            app_url: str
            app_token: str
            app_url, app_token = self.create_polarion_container(extension_name, parameters, weasyprint_service_endpoint, bulk_processing_service_endpoint)
            os.environ["APP_URL"] = app_url
            os.environ["APP_TOKEN"] = app_token
            self.export_ui_login()

    def export_ui_login(self) -> None:
        """Hand the login of the admin of the started container to the browser of the UI tests.

        The admin has the initial password the harness read from the container, which no credentials given from
        outside can know, so they are replaced. Without a read password nothing changes.
        """
        if self.initial_password:
            os.environ["APP_USERNAME"] = INITIAL_LOGIN
            os.environ["APP_PASSWORD"] = self.initial_password

    @staticmethod
    def get_parameters(args: argparse.Namespace) -> PolarionContainerParameters:
        polarion_image_name: str | None = TestContainersHelper.get_parameter("TC_POLARION_IMAGE_NAME", args.tc_polarion_image_name)
        weasyprint_service_image_name: str | None = TestContainersHelper.get_parameter("TC_WEASYPRINT_SERVICE_IMAGE_NAME", args.tc_weasyprint_service_image_name)
        extension_version: str | None = TestContainersHelper.get_parameter("TC_EXTENSION_VERSION", args.tc_extension_version)
        additional_bundles_artifacts: str | None = TestContainersHelper.get_parameter("TC_ADDITIONAL_BUNDLES", args.tc_additional_bundles)
        admin_utility_version: str | None = TestContainersHelper.get_parameter("TC_ADMIN_UTILITY_VERSION", args.tc_admin_utility_version)
        test_data_version: str | None = TestContainersHelper.get_parameter("TC_TEST_DATA_VERSION", args.tc_test_data_version)
        polarion_sut_url: str | None = TestContainersHelper.get_parameter("TC_POLARION_SUT_URL", args.tc_polarion_sut_url)
        weasyprint_service_url: str | None = TestContainersHelper.get_parameter("TC_WEASYPRINT_SERVICE_URL", args.tc_weasyprint_service_url)
        weasyprint_api_key: str | None = TestContainersHelper.get_parameter("TC_WEASYPRINT_API_KEY", args.tc_weasyprint_api_key)
        bulk_processing_service_image_name: str | None = TestContainersHelper.get_parameter("TC_BULK_PROCESSING_SERVICE_IMAGE_NAME", args.tc_bulk_processing_service_image_name)
        bulk_processing_service_url: str | None = TestContainersHelper.get_parameter("TC_BULK_PROCESSING_SERVICE_URL", args.tc_bulk_processing_service_url)
        polarion_network: str | None = TestContainersHelper.get_parameter("TC_POLARION_NETWORK", args.tc_polarion_network)
        extra_properties: str | None = TestContainersHelper.get_parameter("TC_POLARION_EXTRA_PROPERTIES", args.tc_polarion_extra_properties)
        ca_certificates: str | None = TestContainersHelper.get_parameter("TC_POLARION_CA_CERTIFICATES", args.tc_polarion_ca_certificates)
        polarion_secrets: str | None = TestContainersHelper.get_parameter("TC_POLARION_SECRETS", args.tc_polarion_secrets)
        additional_bundles_list: list[ArtifactInfo] | None = TestContainersHelper.parse_additional_bundles(additional_bundles_artifacts)
        return PolarionContainerParameters(
            polarion_image_name=polarion_image_name or "",
            weasyprint_service_image_name=weasyprint_service_image_name or "",
            extension_version=extension_version or "",
            additional_bundles=additional_bundles_list,
            admin_utility_version=admin_utility_version or "",
            test_data_version=test_data_version or "",
            polarion_sut_url=polarion_sut_url or "",
            weasyprint_service_url=weasyprint_service_url or "",
            weasyprint_api_key=weasyprint_api_key or "",
            bulk_processing_service_image_name=bulk_processing_service_image_name or "",
            bulk_processing_service_url=bulk_processing_service_url or "",
            polarion_network=polarion_network or "",
            extra_properties=TestContainersHelper.parse_properties(extra_properties),
            ca_certificate_files=[path.strip() for path in (ca_certificates or "").split(",") if path.strip()],
            polarion_secrets=TestContainersHelper.parse_secrets(polarion_secrets),
        )

    @staticmethod
    def get_parameter(env_param_name: str, script_argument_value: str | None) -> str | None:
        param: str | None = os.environ.get(env_param_name)
        if not param:
            param = script_argument_value
        return param

    @staticmethod
    def parse_properties(properties: str | None) -> dict[str, str]:
        """Read 'name=value' pairs separated by ';' into a mapping.

        Args:
            properties: The configured string, empty or None where nothing is added.

        Returns:
            The properties to append to polarion.properties, in the order they were given.
        """
        parsed: dict[str, str] = {}
        for entry in (properties or "").split(";"):
            pair: tuple[str, str, str] = entry.partition("=")
            if pair[1] and pair[0].strip():
                parsed[pair[0].strip()] = pair[2].strip()
        return parsed

    @staticmethod
    def parse_secrets(secrets: str | None) -> dict[str, str]:
        """Read 'key=value' pairs separated by ';', refusing anything this format cannot carry.

        A value therefore cannot hold a ';': that character separates the pairs, and a value holding
        one would arrive truncated.

        Args:
            secrets: The configured string, empty or None where nothing is seeded.

        Returns:
            The secrets to write into the store of Polarion.

        Raises:
            ContainerSetupError: If a key is named with no value, or a fragment carries no '='. A
                wrong or empty secret is the state this seeding exists to avoid, and both should be
                said here rather than reached as an authentication error much later. Neither message
                quotes what it read: a fragment of a malformed entry is a piece of a secret.
        """
        fragments: list[str] = [fragment for fragment in (part.strip() for part in (secrets or "").split(";")) if fragment]
        # no '=' is a value which held the separator; nothing before it is a key which expanded to
        # nothing, and parse_properties drops that one without a word
        if any("=" not in fragment or not fragment.partition("=")[0].strip() for fragment in fragments):
            raise ContainerSetupError("A Polarion secret is not a 'key=value' pair with both halves. A value cannot hold a ';', which separates the pairs.")

        parsed: dict[str, str] = TestContainersHelper.parse_properties(secrets)
        empty: list[str] = [key for key, value in parsed.items() if not value]
        if empty:
            raise ContainerSetupError(f"No value is given for the Polarion secret(s): {', '.join(empty)}")
        return parsed

    @staticmethod
    def parse_additional_bundles(bundles: str | None) -> list[ArtifactInfo] | None:
        if bundles is None:
            return None
        bundles_list: list[str] = bundles.split(",")
        artifacts_info_list: list[ArtifactInfo] = []
        for bundle in bundles_list:
            artifact_details: list[str] = bundle.split(":")
            artifacts_info_list.append(ArtifactInfo(group_id=artifact_details[0], artifact_id=artifact_details[1], version=artifact_details[2]))
        return artifacts_info_list

    def create_network(self, network_name: str) -> None:
        client: docker.DockerClient = docker.from_env()
        self.network = client.networks.create(network_name, driver="bridge")

    def attach_to_networks(self, container: DockerContainer, polarion_network: str) -> None:
        """Attach a started container to the networks this run reaches, so the names resolve both ways.

        The container joins the run's own bridge network when there is one, and any existing named
        network the run was pointed at (e.g. one an already-running service sits on).

        Args:
            container: The started container to connect.
            polarion_network: An existing named network to also join, empty where there is none.
        """
        short_id: str = container.get_wrapped_container().short_id
        if self.network:
            self.network.connect(short_id)
        if polarion_network:
            self.join_network(short_id, polarion_network)

    def create_weasyprint_service_container(self, parameters: PolarionContainerParameters) -> str:
        container_name: str = "test-weasyprint-service-container"
        port: int = 9080
        try:
            logger.info("Starting %s ...", container_name)
            container: DockerContainer = DockerContainer(image=parameters.weasyprint_service_image_name).with_bind_ports(port).with_name(container_name)
            container.start()
            if self.network:
                self.network.connect(container.get_wrapped_container().short_id)

            base_url: str = f"http://{container_name}:{port}"
            logger.info("Weasyprint service in bridge network is accessible through: %s", base_url)
            self.weasyprint_service_container = container
        except Exception as ex:
            self.tear_down()
            raise ContainerSetupError("Cannot setup Weasyprint Service container: " + str(ex)) from ex
        else:
            return base_url

    def create_bulk_processing_service_container(self, parameters: PolarionContainerParameters, weasyprint_service_endpoint: str) -> str:
        """Start the bulk processing service, wired to reach WeasyPrint over the shared network.

        The service converts each document through WeasyPrint, so it is given that endpoint. Where the
        endpoint is https, it is also given the authority which signed WeasyPrint's certificate (the
        same certificates the Polarion JVM is told to trust) and the API key to send, since the service
        refuses to send a key over plain http.

        Args:
            parameters: The run configuration, for the image, the WeasyPrint key and the CA files.
            weasyprint_service_endpoint: The address the service reaches WeasyPrint under.

        Returns:
            The address the bulk processing service answers under on the shared network.

        Raises:
            ContainerSetupError: If the container cannot be started.
        """
        container_name: str = "test-bulk-processing-service-container"
        port: int = 9070
        try:
            logger.info("Starting %s ...", container_name)
            container: DockerContainer = DockerContainer(image=parameters.bulk_processing_service_image_name).with_bind_ports(port).with_name(container_name).with_env("WEASYPRINT_SERVICE_URL", weasyprint_service_endpoint)
            if weasyprint_service_endpoint.lower().startswith("https://"):
                # a key travels only over https, and a private certificate is trusted only where its
                # authority is named; over plain http the service needs neither
                if parameters.weasyprint_api_key:
                    container = container.with_env("WEASYPRINT_API_KEY", parameters.weasyprint_api_key)
                ca_bundle: str | None = self.stage_bulk_processing_ca(parameters.ca_certificate_files)
                if ca_bundle:
                    container = container.with_volume_mapping(ca_bundle, CA_CERTIFICATES_PATH, "ro").with_env("SSL_CERT_FILE", f"{CA_CERTIFICATES_PATH}/ca-bundle.pem")
            container.start()
            # Record the container before wiring networks: a failure below must still find it here so
            # tear_down stops it, or the named container leaks and later runs clash on its name.
            self.bulk_processing_service_container = container
            # Where WeasyPrint was started outside this run (an already-running service on a named
            # network), the bulk service joins that same network, so it reaches WeasyPrint and Polarion
            # reaches it, both under the names the network answers.
            self.attach_to_networks(container, parameters.polarion_network)

            base_url: str = f"http://{container_name}:{port}"
            logger.info("Bulk processing service in bridge network is accessible through: %s", base_url)
        except Exception as ex:
            self.tear_down()
            raise ContainerSetupError("Cannot setup Bulk Processing Service container: " + str(ex)) from ex
        else:
            return base_url

    def stage_bulk_processing_ca(self, certificate_files: list[str] | None) -> str | None:
        """Bundle the CA files into one directory the bulk processing container trusts, or None.

        The service reads a single ``SSL_CERT_FILE``, so the authorities are concatenated into one
        bundle. The directory is returned, so the container mounts a path rather than a host file.

        Args:
            certificate_files: PEM files on the host, empty or None where nothing is to be trusted.

        Returns:
            The directory holding ``ca-bundle.pem`` to mount, or None where there is nothing to trust.

        Raises:
            ContainerSetupError: If a named file is not there to be trusted.
        """
        sources: list[pathlib.Path] = self.resolve_certificate_files(certificate_files)
        if not sources:
            return None

        staged: str = tempfile.mkdtemp(prefix="bulk-processing-ca-")
        self.bulk_processing_ca_root = staged
        # mkdtemp makes the directory 0700 owned by the host user, but the bulk container reads the
        # mount as UID 1000; a public CA bundle is world-readable so any container UID can trust it.
        pathlib.Path(staged).chmod(0o755)
        bundle: pathlib.Path = pathlib.Path(staged) / "ca-bundle.pem"
        with bundle.open("wb") as handle:
            for source in sources:
                handle.write(source.read_bytes())
                handle.write(b"\n")
        bundle.chmod(0o644)
        return staged

    @staticmethod
    def resolve_host_timezone() -> str:
        tz: str | None = os.environ.get("TZ")
        if tz:
            return tz
        try:
            return tzlocal.get_localzone_name()
        except zoneinfo.ZoneInfoNotFoundError:
            return DEFAULT_TIMEZONE

    def create_polarion_container(self, extension_name: str, parameters: PolarionContainerParameters, weasyprint_service_endpoint: str | None, bulk_processing_service_endpoint: str | None = None) -> tuple[str, str]:
        container_name: str = "test-polarion-container"
        port: int = 80
        try:
            logger.info("Starting %s ...", container_name)
            systest_extensions_root: str = self.prepare_systest_extensions(extension_name, parameters)
            # Define the custom Docker container using your image
            container: DockerContainer = DockerContainer(image=parameters.polarion_image_name).with_bind_ports(port).with_name(container_name).with_volume_mapping(systest_extensions_root, POLARION_EXTENSIONS_PATH)
            if weasyprint_service_endpoint:
                container = container.with_env("WEASYPRINT_SERVICE_ENDPOINT", weasyprint_service_endpoint)
            if bulk_processing_service_endpoint:
                container = container.with_env("BULK_PROCESSING_SERVICE_ENDPOINT", bulk_processing_service_endpoint)

            # Properties are read once, at start, and the truststore decides whether a service reached
            # over TLS is trusted at all. Both are prepared before Polarion runs, by a command which
            # ends in the start script of the image.
            certificates_directory: str | None = self.stage_ca_certificates(parameters.ca_certificate_files)
            if certificates_directory:
                container = container.with_volume_mapping(certificates_directory, CA_CERTIFICATES_PATH)
            # A secret is read out of the store when Polarion starts and kept, so one written into a
            # running Polarion is never seen.
            secret_files: dict[str, str] = self.stage_secrets(parameters.polarion_secrets)
            if secret_files:
                container = container.with_volume_mapping(str(self.secrets_root), SECRETS_PATH, "rw")
            preparation: str = self.build_preparation_command(parameters.extra_properties, bool(certificates_directory), secret_files)
            if preparation:
                # The entrypoint of the Polarion image is the start script and nothing else
                # (`docker inspect` on polarion:2606-0 reports ["/opt/polarion/start-all.sh"] with no
                # command), and the templating of polarion.properties runs inside that script. The
                # preparation ends by executing it, so nothing of the image is skipped.
                container = container.with_kwargs(entrypoint=["/bin/sh", "-c", preparation])

            # Forward the host timezone so the Polarion JVM matches it (defaults to Etc/UTC when it cannot be resolved).
            tz: str = self.resolve_host_timezone()
            container = container.with_env("TZ", tz)

            container.start()
            self.attach_to_networks(container, parameters.polarion_network)

            exposed_port: int = container.get_exposed_port(port)
            base_url: str = f"http://localhost:{exposed_port}"
            logger.info("Polarion is accessible through: %s", base_url)
            self.polarion_container = container

            logger.debug("Waiting for Polarion http connection ...")
            time.sleep(10)

            # Setup container: activate license and create token
            self.initial_password = self.read_initial_password(container)
            token: str = self.setup_polarion_container(base_url, self.initial_password)
        except Exception as ex:
            self.tear_down()
            raise ContainerSetupError("Cannot setup Polarion container: " + str(ex)) from ex
        else:
            return base_url, token

    @staticmethod
    def join_network(container_id: str, network_name: str) -> None:
        """Join a network someone else created, holding the services this run reaches.

        Args:
            container_id: The container to connect.
            network_name: The existing network.

        Raises:
            ContainerSetupError: If there is no such network, which is otherwise a bare docker 404.
        """
        try:
            network: Network = docker.from_env().networks.get(network_name)
        except docker.errors.NotFound as e:
            raise ContainerSetupError(f"Network '{network_name}' does not exist") from e
        network.connect(container_id)

    @staticmethod
    def resolve_certificate_files(certificate_files: list[str] | None) -> list[pathlib.Path]:
        """Check the named PEM files exist and return them as paths, so nothing is staged for a wrong path.

        Every file is checked before any caller creates a directory, so a wrong path leaves nothing behind.

        Args:
            certificate_files: PEM files on the host, empty or None where nothing is to be trusted.

        Returns:
            The existing files as paths, empty where there is nothing to trust.

        Raises:
            ContainerSetupError: If a named file is not there to be trusted.
        """
        sources: list[pathlib.Path] = []
        for path in certificate_files or []:
            if not path:
                continue
            source: pathlib.Path = pathlib.Path(path)
            if not source.is_file():
                raise ContainerSetupError(f"Certificate '{path}' is not a file")
            sources.append(source)
        return sources

    def stage_ca_certificates(self, certificate_files: list[str] | None) -> str | None:
        """Copy the certificates into one directory, so the container mounts a single path.

        Args:
            certificate_files: PEM files on the host, empty or None where nothing is to be trusted.

        Returns:
            The directory to mount, or None where there is nothing to trust.

        Raises:
            ContainerSetupError: If a named file is not there to be trusted.
        """
        sources: list[pathlib.Path] = self.resolve_certificate_files(certificate_files)
        if not sources:
            return None

        staged: str = tempfile.mkdtemp(prefix="polarion-ca-")
        self.ca_certificates_root = staged
        for position, source in enumerate(sources):
            # numbered, so two authorities named ca.pem in different directories both arrive
            shutil.copyfile(source, pathlib.Path(staged) / f"{position}-{source.name}")
        return staged

    def stage_secrets(self, secrets: dict[str, str] | None) -> dict[str, str]:
        """Write the values to one directory, so the container mounts a path rather than a value.

        The names of the files are decided here and returned with the keys they belong to, so nothing
        outside this method has to derive them a second time and agree by luck.

        Args:
            secrets: Secret key mapped to its value, empty or None where nothing is seeded.

        Returns:
            Secret key mapped to the file inside the container which holds its value, empty where
            there is nothing to seed. The directory to mount is `secrets_root`.
        """
        if not secrets:
            return {}

        staged: str = tempfile.mkdtemp(prefix="polarion-secrets-")
        self.secrets_root = staged
        files: dict[str, str] = {}
        for index, (key, value) in enumerate(secrets.items()):
            path: pathlib.Path = pathlib.Path(staged) / str(index)
            # opened with the mode rather than chmod-ed after: the value is never on disk under a
            # wider mode, and the mode of the directory mkdtemp made governs the rest
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as handle:
                handle.write(value)
            files[key] = f"{SECRETS_PATH}/{index}"
        return files

    @staticmethod
    def build_preparation_command(extra_properties: dict[str, str] | None, with_certificates: bool, secret_files: dict[str, str] | None = None) -> str:
        """Build what runs before Polarion, or an empty string where nothing has to be prepared.

        Args:
            extra_properties: Properties appended to polarion.properties, which Polarion reads once.
            with_certificates: Whether certificates were mounted for the JVM to trust.
            secret_files: Secret key mapped to the file inside the container holding its value.

        Returns:
            A shell command ending in the start script of the image.
        """
        steps: list[str] = []
        if secret_files:
            # a directory the container cannot read would make every file below look already read,
            # and Polarion would start without the secrets rather than say so
            # -x, not -d: the directory exists for anyone who can read /tmp, while traversing it is
            # the permission reading the files below actually needs, and -x is false for both
            steps.append(f'[ -x {SECRETS_PATH} ] || {{ echo "the directory holding the secrets cannot be read"; exit 1; }}')
        for secret_key, path in (secret_files or {}).items():
            # The value is read out of a mounted file and the file is removed as it is read, so it is
            # in neither the command nor the environment of the container, both of which docker
            # inspect prints in full and Polarion would inherit. A file which is gone was already
            # read: the store keeps what it was given, and a restarted container seeds nothing twice.
            quoted_path: str = shlex.quote(path)
            quoted_key: str = shlex.quote(secret_key)
            # The value is read into a variable first. Inside a pipeline the status belongs to the
            # cli, so a file which can be seen but not read would expand to nothing and seed an
            # empty secret, the state this seeding exists to avoid. The variable is not exported,
            # so it is gone once the start script replaces this shell.
            steps.append(
                f"if [ -f {quoted_path} ]; then "
                f"polarion_secret_value=$(cat {quoted_path}) || exit 1; "
                f'[ -n "$polarion_secret_value" ] || {{ echo "the value of a secret is empty or could not be read"; exit 1; }}; '
                f'printf "%s\\n%s\\n" "$polarion_secret_value" "$polarion_secret_value" | {POLARION_SECRETS_CLI} add --key {quoted_key} > /dev/null || exit 1; '
                f"rm -f {quoted_path}; fi"
            )
        if secret_files:
            # the cli runs as the user of the preparation, and Polarion runs as its own
            steps.append(f"chown -R {POLARION_SECRETS_OWNER} {POLARION_SECRETS_STORE} || exit 1")
        if with_certificates:
            steps.append(
                f'for certificate in {CA_CERTIFICATES_PATH}/*; do keytool -importcert -noprompt -alias "ca-$(basename "$certificate")" '
                f'-file "$certificate" -keystore {POLARION_TRUSTSTORE_PATH} -storepass {POLARION_TRUSTSTORE_PASSWORD} || exit 1; done'
            )
        # a value is quoted rather than wrapped in quotes: one apostrophe in it would otherwise end
        # the quoting and hand the rest of the value to the shell
        steps.extend(f"printf '%s\\n' {shlex.quote(f'{name}={value}')} >> {POLARION_PROPERTIES_PATH} || exit 1" for name, value in (extra_properties or {}).items())
        if not steps:
            return ""
        steps.append(f"exec {POLARION_START_SCRIPT}")
        return "; ".join(steps)

    def prepare_systest_extensions(self, extension_name: str, parameters: PolarionContainerParameters) -> str:
        systest_extensions_root: str = self.create_host_extensions_root()
        systest_extensions_jars_path: str = self.create_host_extensions_path(systest_extensions_root)
        systest_extensions: list[ArtifactInfo] = [
            ArtifactInfo("ch.sbb.polarion.extensions", f"ch.sbb.polarion.extension.{extension_name}", parameters.extension_version),
            ArtifactInfo("ch.sbb.polarion.extensions", "ch.sbb.polarion.extension.admin-utility", parameters.admin_utility_version or DEFAULT_ADMIN_UTILITY_VERSION),
            ArtifactInfo("ch.sbb.polarion.extensions", "ch.sbb.polarion.extension.test-data", parameters.test_data_version or DEFAULT_TEST_DATA_VERSION),
        ]
        if parameters.additional_bundles:
            systest_extensions.extend(parameters.additional_bundles)

        for systest_extension in systest_extensions:
            self.copy_dependency(systest_extensions_jars_path, systest_extension.group_id, systest_extension.artifact_id, systest_extension.version)

        return systest_extensions_root

    def tear_down(self) -> None:
        # Stop and remove the container after the tests
        if self.weasyprint_service_container is not None and self.weasyprint_service_container.get_wrapped_container() is not None:
            logger.info("Stopping Weasyprint Servce test container ...")
            self.weasyprint_service_container.stop()
        if self.bulk_processing_service_container is not None and self.bulk_processing_service_container.get_wrapped_container() is not None:
            logger.info("Stopping Bulk Processing Service test container ...")
            self.bulk_processing_service_container.stop()
        if self.polarion_container is not None and self.polarion_container.get_wrapped_container() is not None:
            logger.info("Stopping Polarion test container and cleaning temp directory ...")
            self.polarion_container.stop()
        if self.systest_extensions_root is not None and pathlib.Path(self.systest_extensions_root).exists():
            shutil.rmtree(self.systest_extensions_root)
        if self.ca_certificates_root is not None and pathlib.Path(self.ca_certificates_root).exists():
            shutil.rmtree(self.ca_certificates_root)
        if self.bulk_processing_ca_root is not None and pathlib.Path(self.bulk_processing_ca_root).exists():
            shutil.rmtree(self.bulk_processing_ca_root)
        if self.secrets_root is not None and pathlib.Path(self.secrets_root).exists():
            shutil.rmtree(self.secrets_root)
        if self.network:
            self.network.remove()

    @staticmethod
    def read_initial_password(container: DockerContainer) -> str:
        """Read the initial password of the admin from the Secrets Manager of a started container.

        Only an image without the Secrets Manager CLI, as of Polarion 2606, falls back to INITIAL_LOGIN. A CLI which
        fails or answers nothing is asked again, and raises at last: a silent fallback would end in a 401 on Polarion
        2612 whose cause nobody sees.

        Args:
            container: Started Polarion container

        Returns:
            str: The secret of the admin, or INITIAL_LOGIN for an image without the Secrets Manager CLI

        Raises:
            PolarionStartupError: If the CLI is there but gives no secret after all attempts
        """
        # stderr is dropped: the CLI writes its messages there, and only the secret must end up in the output
        command: list[str] = [
            "sh",
            "-c",
            f"[ -x {SECRETS_CLI_PATH} ] || exit {SECRETS_CLI_ABSENT_EXIT_CODE}; {SECRETS_CLI_PATH} get --key {SECRETS_MANAGER_ADMIN_ENTRY} 2>/dev/null",
        ]
        exit_code: int | None = None
        for attempt in range(1, ADMIN_LOOKUP_ATTEMPTS + 1):
            output: bytes | Iterator[bytes]
            exit_code, output = container.exec(command)
            if exit_code == SECRETS_CLI_ABSENT_EXIT_CODE:
                logger.info("The container has no Secrets Manager CLI, using the default initial password")
                return INITIAL_LOGIN
            if exit_code == 0 and isinstance(output, bytes):
                lines: list[str] = output.decode("utf-8").strip().splitlines()
                if lines and lines[-1].strip():
                    logger.info("Using the secret of the admin from the Secrets Manager of the container as the initial password")
                    return lines[-1].strip()
            # Nothing of the answer is logged: it comes from the same call as the secret
            logger.info("Reading the Secrets Manager of the container failed (attempt %d of %d)", attempt, ADMIN_LOOKUP_ATTEMPTS)
            if attempt < ADMIN_LOOKUP_ATTEMPTS:
                time.sleep(ADMIN_LOOKUP_INTERVAL_SEC)
        raise PolarionStartupError(f"Cannot read the secret of the admin from the Secrets Manager of the container after {ADMIN_LOOKUP_ATTEMPTS} attempts, last exit code: {exit_code}")

    @staticmethod
    def setup_polarion_container(base_url: str, initial_password: str = INITIAL_LOGIN) -> str:
        polarion_connection: PolarionRestApiConnection = PolarionRestApiConnection(url=base_url, username=INITIAL_LOGIN, password=initial_password)
        polarion_admin_utility_api: PolarionAdminUtilityApi = ExtensionApiFactory.get_extension_api_by_name(extension_name="admin-utility", polarion_connection=polarion_connection)
        TestContainersHelper.wait_for_start_and_activate(polarion_admin_utility_api)
        return TestContainersHelper.issue_security_token(polarion_admin_utility_api)

    @staticmethod
    def wait_for_start_and_activate(polarion_admin_utility_api: PolarionAdminUtilityApi) -> None:
        polarion_admin_utility_api.polarion_connection.set_print_error(False)
        ready: bool = False
        start: float = time.time()
        try:
            while time.time() - start < TIMEOUT_IN_SEC:
                activate_response: Response = polarion_admin_utility_api.activate_trial_license()
                logger.debug("Waiting for Polarion readiness, status: %s", activate_response.status_code)
                if activate_response.status_code == HTTPStatus.SERVICE_UNAVAILABLE:
                    time.sleep(1)
                    continue
                if activate_response.status_code == HTTPStatus.OK:
                    TestContainersHelper.check_default_activation_response(activate_response)
                    ready = True
                    break
                if activate_response.status_code == HTTPStatus.CONFLICT:
                    # Already licensed (e.g. a reused, pre-started SUT): nothing to activate, instance is ready.
                    logger.info("Polarion license already active (status 409); treating instance as ready")
                    ready = True
                    break
                error_message: str = ""
                if activate_response.content is not None:
                    error_message = activate_response.content.decode("utf-8")
                raise PolarionStartupError("Polarion license activation failure: status = " + str(activate_response.status_code) + "; message = " + error_message)

            if not ready:
                raise PolarionStartupError("Polarion start timeout")
        finally:
            polarion_admin_utility_api.polarion_connection.set_print_error(True)

    @staticmethod
    def check_default_activation_response(activate_response: Response) -> None:
        content_type: str | None = activate_response.headers.get(Header.CONTENT_TYPE)
        if content_type is not None and MediaType.PLAIN in content_type and activate_response.content is not None and '"activated":true' in activate_response.content.decode():
            raise PolarionStartupError("admin-utility extension is not available in Polarion")

    @staticmethod
    def issue_security_token(polarion_admin_utility_api: PolarionAdminUtilityApi) -> str:
        now: datetime = datetime.now(tz=UTC)
        expires_at: datetime = now + timedelta(hours=1)
        # Use a unique token name so repeated runs against a reused, pre-started SUT do not collide
        # with a token left over from an earlier run.
        token_name: str = "systest-" + now.strftime("%Y%m%d%H%M%S%f")
        response: Response = polarion_admin_utility_api.create_token(token_name, expires_at.strftime("%Y-%m-%dT%H:%M:%SZ"))
        token: JsonValue = None
        if response.status_code == HTTPStatus.OK:
            try:
                token = response.json().get("token")
            except ValueError:
                # 200 with a non-JSON body (e.g. a maintenance/redirect page): handled below as a failure.
                token = None
        if not isinstance(token, str):
            raise PolarionStartupError("Failed to issue security token: status = " + str(response.status_code) + "; message = " + response.text)
        return token

    @staticmethod
    def copy_dependency(systest_extensions_jars_path: str, group_id: str, artifact_id: str, version: str | None) -> None:
        mvn_path: str = TestContainersHelper.get_maven_location()
        if not version:
            version = TestContainersHelper.get_latest_artifact_version(group_id, artifact_id)
        command: str = f"{mvn_path} dependency:copy -Dartifact={group_id}:{artifact_id}:{version} -DoutputDirectory={systest_extensions_jars_path}"
        # S602: shell=True is required for Maven command execution
        result: subprocess.CompletedProcess[bytes] = subprocess.run(command, check=False, shell=True)  # noqa: S602
        if result.returncode != 0:
            raise MavenError(f"Failed to copy artifact {group_id}:{artifact_id}:{version}, code: " + str(result.returncode))

    @staticmethod
    def get_latest_artifact_version(group_id: str, artifact_id: str) -> str:
        repo_location: str = TestContainersHelper.get_maven_repo_location()
        artifact_path: pathlib.Path = pathlib.Path(repo_location) / group_id.replace(".", "/") / artifact_id
        artifact_dir_content: list[str] = [item.name for item in artifact_path.iterdir()]
        regex: re.Pattern[str] = re.compile(r"^(?:\d+\.)?(?:\d+\.)?(?:\*|\d+)(?:-SNAPSHOT)?$")

        def is_version(dir_name: str) -> bool:
            return regex.match(dir_name) is not None

        versions: list[str] = list(filter(is_version, artifact_dir_content))
        versions.sort(reverse=True)
        return versions[0]

    @staticmethod
    def get_maven_repo_location() -> str:
        mvn_location: str = TestContainersHelper.get_maven_location()
        command: str = f"{mvn_location} -q help:evaluate -Dexpression=settings.localRepository -DforceStdout=true"
        # S602: shell=True is required for Maven command execution
        result: subprocess.CompletedProcess[str] = subprocess.run(command, check=False, shell=True, stdout=subprocess.PIPE, text=True)  # noqa: S602
        if result.returncode != 0:
            raise MavenError("Cannot determine local maven repository, code: " + str(result.returncode))
        return str(pathlib.Path(result.stdout.strip()).expanduser())

    @staticmethod
    def get_maven_location() -> str:
        mvn_path: str | None = shutil.which("mvn")
        if not mvn_path:
            raise MavenError("Maven is not available, please, install mvn and try again.")
        return mvn_path

    def create_host_extensions_root(self) -> str:
        systest_extensions_root: str = f"{tempfile.gettempdir()}/systest"
        self.systest_extensions_root = systest_extensions_root
        return systest_extensions_root

    def create_host_extensions_path(self, systest_extensions_root: str) -> str:
        systest_extensions_jars_path: str = f"{systest_extensions_root}/sbb-extensions/eclipse/plugins"
        if pathlib.Path(systest_extensions_jars_path).exists():
            shutil.rmtree(systest_extensions_jars_path)
        pathlib.Path(systest_extensions_jars_path).mkdir(parents=True)
        return systest_extensions_jars_path


@dataclass
class PolarionContainerParameters:
    """Class for keeping command line arguments."""

    polarion_image_name: str
    weasyprint_service_image_name: str
    extension_version: str
    additional_bundles: list[ArtifactInfo] | None
    admin_utility_version: str | None = None
    test_data_version: str | None = None
    polarion_sut_url: str = ""
    weasyprint_service_url: str = ""
    weasyprint_api_key: str = ""
    bulk_processing_service_image_name: str = ""
    bulk_processing_service_url: str = ""
    polarion_network: str = ""
    extra_properties: dict[str, str] | None = None
    ca_certificate_files: list[str] | None = None
    polarion_secrets: dict[str, str] | None = None


@dataclass
class ArtifactInfo:
    """Class for keeping extension information."""

    group_id: str
    artifact_id: str
    version: str


class ContainerSetupError(Exception):
    """Error during container setup"""


class PolarionStartupError(Exception):
    """Error during Polarion startup"""


class MavenError(Exception):
    """Error during Maven operations"""
