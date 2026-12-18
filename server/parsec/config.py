# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

import enum
import logging
from dataclasses import dataclass, field, fields
from typing import TYPE_CHECKING, Literal
from urllib.parse import urlparse, urlunparse

from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey
from jinja2.environment import Environment

from parsec._parsec import (
    ActiveUsersLimit,
    AdvisoryDeviceFileProtection,
    DateTime,
    EmailAddress,
    ParsecAddr,
    RsaPrivateKey,
    SecretKey,
    X509TrustAnchor,
)
from parsec.editics_protocol import EditicsTimestampMs
from parsec.email_rate_limit import EmailRateLimit
from parsec.templates import get_environment

if TYPE_CHECKING:
    from parsec.components.memory.organization import MemoryOrganization, OrganizationID
    from parsec.types import TosLocale, TosUrl


def hide_password(url: str) -> str:
    parsed = urlparse(url)
    if parsed.password is None:
        return url
    args = list(parsed)
    args[1] = f"{parsed.username}:***@{parsed.hostname}:{parsed.port}"
    return urlunparse(args)


class BaseDatabaseConfig:
    # Overloaded by children
    type: Literal["POSTGRESQL", "MOCKED"]

    def set_min_max_connections(self, min_connections: int, max_connections: int) -> None:
        raise NotImplementedError

    def is_mocked(self) -> bool:
        raise NotImplementedError


@dataclass(slots=True)
class PostgreSQLDatabaseConfig(BaseDatabaseConfig):
    type = "POSTGRESQL"

    url: str
    min_connections: int
    max_connections: int

    def set_min_max_connections(self, min_connections: int, max_connections: int) -> None:
        self.min_connections = min_connections
        self.max_connections = max_connections

    def is_mocked(self) -> bool:
        return False

    def __str__(self) -> str:
        url = hide_password(self.url)
        return f"{self.__class__.__name__}(url={url}, min_connections={self.min_connections}, max_connections={self.max_connections})"

    __repr__ = __str__


@dataclass(slots=True)
class MockedDatabaseConfig(BaseDatabaseConfig):
    type = "MOCKED"

    def set_min_max_connections(self, min_connections: int, max_connections: int) -> None:
        pass

    def is_mocked(self) -> bool:
        return True


class BaseBlockStoreConfig:
    # Overloaded by children
    type: Literal["RAID0", "RAID1", "RAID5", "S3", "SWIFT", "POSTGRESQL", "MOCKED", "DISABLED"]


@dataclass(slots=True)
class RAID0BlockStoreConfig(BaseBlockStoreConfig):
    type = "RAID0"

    blockstores: list[BaseBlockStoreConfig]


@dataclass(slots=True)
class RAID1BlockStoreConfig(BaseBlockStoreConfig):
    type = "RAID1"

    blockstores: list[BaseBlockStoreConfig]
    partial_create_ok: bool = False


@dataclass(slots=True)
class RAID5BlockStoreConfig(BaseBlockStoreConfig):
    type = "RAID5"

    blockstores: list[BaseBlockStoreConfig]
    partial_create_ok: bool = False


@dataclass(slots=True)
class S3BlockStoreConfig(BaseBlockStoreConfig):
    type = "S3"

    s3_endpoint_url: str | None
    s3_region: str
    s3_bucket: str
    s3_key: str
    s3_secret: str

    def __str__(self) -> str:
        # Do not show the secret in the logs
        return f"{self.__class__.__name__}(s3_endpoint_url={self.s3_endpoint_url}, s3_region={self.s3_region}, s3_bucket={self.s3_bucket}, s3_key={self.s3_key})"

    __repr__ = __str__


@dataclass(slots=True)
class SWIFTBlockStoreConfig(BaseBlockStoreConfig):
    type = "SWIFT"

    swift_authurl: str
    swift_tenant: str
    swift_container: str
    swift_user: str
    swift_password: str

    def __str__(self) -> str:
        # Do not show the password in the logs
        return f"{self.__class__.__name__}(swift_authurl={self.swift_authurl}, swift_tenant={self.swift_tenant}, swift_container={self.swift_container}, swift_user={self.swift_user})"

    __repr__ = __str__


@dataclass(slots=True)
class PostgreSQLBlockStoreConfig(BaseBlockStoreConfig):
    type = "POSTGRESQL"


@dataclass(slots=True)
class MockedBlockStoreConfig(BaseBlockStoreConfig):
    type = "MOCKED"


@dataclass(slots=True)
class DisabledBlockStoreConfig(BaseBlockStoreConfig):
    type = "DISABLED"


@dataclass(slots=True)
class SmtpEmailConfig:
    type = "SMTP"

    host: str
    port: int
    host_user: str | None
    host_password: str | None
    use_ssl: bool
    use_tls: bool
    sender: EmailAddress

    def __str__(self) -> str:
        # Do not show the password in the logs
        return f"{self.__class__.__name__}(sender={self.sender}, host={self.host}, port={self.port}, use_ssl={self.use_ssl}, use_tls={self.use_tls})"

    __repr__ = __str__


@dataclass(slots=True)
class MockedSentEmail:
    sender: EmailAddress
    recipient: EmailAddress
    timestamp: DateTime
    body: str


@dataclass(slots=True)
class MockedEmailConfig:
    type = "MOCKED"

    sender: EmailAddress
    # Emails sent, ordered from oldest to newest.
    # Keeping the emails is needed for testbed server's `GET /testbed/mailbox/{email}` route.
    sent_emails: list[MockedSentEmail] = field(default_factory=list)


EmailConfig = SmtpEmailConfig | MockedEmailConfig


class LogLevel(enum.Enum):
    DEBUG = logging.DEBUG
    INFO = logging.INFO
    WARNING = logging.WARNING
    ERROR = logging.ERROR
    CRITICAL = logging.CRITICAL


class AllowedClientAgent(enum.Enum):
    """
    Client agent allowed to connect to an organization.

    - `NATIVE_ONLY`: Only desktop client is allowed
    - `NATIVE_OR_WEB`: Desktop and web clients are allowed
    """

    NATIVE_ONLY = enum.auto()
    NATIVE_OR_WEB = enum.auto()


class AccountConfig(enum.Enum):
    """
    Account in Parsec is a cross-organization hub typically used to
    list a user's pending invitations, allow him to connect to new machine
    without requiring device-to-device enrollment, or protect his local device on web
    with a just the account password.

    A key feature of the account is its vault allowing the user to store sensitive
    data (e.g. device keys) server-side, however it comes at the  cost of slightly
    less security (since the server can try to brute-force the user account's
    password to gain access to his vault).

    Note the with vs without vault configuration is purely advisory since only
    the client can decrypt his user's vault content, and hence it would be pointless
    to try to enforce it on the server side.
    """

    DISABLED = enum.auto()
    ENABLED_WITHOUT_VAULT = enum.auto()
    ENABLED_WITH_VAULT = enum.auto()


@dataclass(slots=True)
class OpenBaoAuthConfig:
    id: str
    mount_path: str
    name: str
    help_link: str | None
    icon: str | None


@dataclass(slots=True)
class OpenBaoConfig:
    server_url: str
    secret_mount_path: str
    transit_mount_path: str
    auths: list[OpenBaoAuthConfig]


@dataclass(slots=True)
class ScwsConfig:
    # Order of the keys in the file is meaningful as it correspond to the key ID.
    # For this reasons, we represent the revoked keys in the list as `None`.
    idopte_public_keys: list[RSAPublicKey | None]
    web_application_private_key: RsaPrivateKey

    @staticmethod
    def new(
        idopte_public_keys_pem: bytes,
        web_application_private_key_pem: str,
    ) -> ScwsConfig:
        from parsec.components.scws import parse_idopte_public_keys

        try:
            idopte_public_keys = parse_idopte_public_keys(idopte_public_keys_pem)
        except ValueError as exc:
            raise ValueError(f"Invalid Idopte public keys: {exc}") from exc

        try:
            private_key = RsaPrivateKey.load_pkcs8_pem(web_application_private_key_pem)
        except ValueError as exc:
            raise ValueError(f"Invalid web application private key: {exc}") from exc

        assert isinstance(private_key, RsaPrivateKey)
        return ScwsConfig(
            idopte_public_keys=idopte_public_keys,
            web_application_private_key=private_key,
        )


@dataclass(slots=True)
class CryptpadConfig:
    server_url: str


@dataclass(slots=True)
class WebhookConfig:
    url: str
    """
    URL to send webhook events (excluding sequester webhooks)
    """
    secret_hmac_key: bytes
    """
    HMAC Key shared between this server (producer) and client (consumer) used to sign and verify webhook payload.

    NB: This key is not used for sequester webhooks.
    """


@dataclass(slots=True, kw_only=True)
class BackendConfig:
    debug: bool
    jinja_env: Environment = field(default_factory=lambda: get_environment(None))
    db_config: BaseDatabaseConfig
    blockstore_config: BaseBlockStoreConfig
    email_config: SmtpEmailConfig | MockedEmailConfig

    # URL of the server to use when generating redirect URLs.
    # This is currently used for two things:
    # - For invitation URL in emails
    # - In the redirect API (e.g. `GET /redirect/FOO` -> `302 <server_addr>/FOO`)
    server_addr: ParsecAddr
    # URLs to reach all the editics server instances (i.e. the server instances
    # handling the editics document collaborative edition sessions).
    # This is used for:
    # - In web app for serving the editics pages in an isolated iframe.
    # - Run the sharding algorithm determining which editics server instance hosts
    #   a given document session.
    # Empty means editics is disabled for this server instance.
    editics_server_addrs: set[ParsecAddr] = field(default_factory=set)

    # Max allowed size for the whole document opened in editics.
    # This limit is used in initial content upload route.
    editics_max_document_size: int = 100 * 1024**2  # 100Mo
    # Max allowed size for a single part (e.g. embedded image) in a document
    # opened in editics.
    # This limit is used both in the initial content upload and in the send
    # event routes.
    editics_max_part_size: int = 25 * 1024**2  # 25Mo
    # In collaborative editics, the server drives the persist operations (i.e. when
    # and which participant should write the document back in the workspace and do
    # an outbound sync).
    #
    # Amount of time (in milliseconds) before the persist is triggered if no new
    # modification arrives in the meantime.
    editics_persist_min_wait: EditicsTimestampMs = 10_000
    # Hard limit (in milliseconds) before the persist is forced even though
    # modifications keep coming.
    editics_persist_max_wait: EditicsTimestampMs = 300_000
    # Amount of time (in milliseconds) before the server considers a pending persist
    # operation has failed and assign another participant on it.
    editics_persist_attempt_timeout: EditicsTimestampMs = 60_000
    # Amount of time (in milliseconds) after which a session whose participants
    # heartbeat hasn't been refreshed (e.g. disconnected without `close`, or server
    # crash) is considered to have no active participants by the durable purge monitor.
    editics_durable_purge_heartbeat_timeout: EditicsTimestampMs = 180_000  # 3mn
    # Amount of time (in milliseconds) after which an inactive session with
    # unpersisted changes is considered stalled and purged from durable storage.
    editics_durable_purge_stalled_session_timeout: EditicsTimestampMs = (
        7 * 24 * 3600 * 1_000
    )  # 7 days

    # Bearer token used to authenticate the administration API
    administration_token: str

    # Minimal wait time (in seconds) between two emails having the same recipient or initiator IP address
    email_rate_limit_cooldown_delay: int = 0
    # Maximum number of mails sent per hour for any given recipient or initiator IP address
    # Note setting it to `0` disables the check.
    email_rate_limit_max_per_hour: int = 0
    # Small hack here: since the rate limit system is purely in-memory and configured
    # only by fields from this class, we instantiate here to simplify passing it
    # to the different components needing it.
    email_rate_limit: EmailRateLimit = field(init=False, repr=False)

    # Random value used to make unpredictable (but still stable & realistic) the password
    # algorithm configuration returned for non-existing accounts, hence preventing an
    # attacker from using it as an oracle to determine if a given email has an account.
    fake_account_password_algorithm_seed: SecretKey

    # Amount of time (in seconds) before a keep alive message is sent to an SSE
    # connection. Set to `None` to disable keep alive messages.
    sse_keepalive: int | None = None

    x509_trust_anchor: list[X509TrustAnchor] = field(default_factory=list)

    # Comma separated list of IP Addresses, IP Networks, or literals (e.g. UNIX Socket path) to trust with proxy headers
    # Use "*" to trust all proxies. If not provided, the gunicorn/uvicorn `FORWARDED_ALLOW_IPS`
    # environment variable is used, defaulting to trusting only localhost if absent.
    proxy_trusted_addresses: str | None = None

    account_config: AccountConfig = AccountConfig.DISABLED

    cryptpad_config: CryptpadConfig | None = None

    openbao_config: OpenBaoConfig | None = None

    advisory_device_file_protection: tuple[AdvisoryDeviceFileProtection, ...] = ()

    webhook_config: WebhookConfig | None = None
    organization_spontaneous_bootstrap: bool = False
    organization_initial_active_users_limit: ActiveUsersLimit = field(
        default_factory=lambda: ActiveUsersLimit.NO_LIMIT
    )
    organization_initial_user_profile_outsider_allowed: bool = True
    # Note minimum archiving period must be a positive value !
    organization_initial_realm_deletion_min_archiving_period: int = 2592000  # seconds (i.e 30 days)
    organization_initial_tos: dict[TosLocale, TosUrl] | None = None

    # Number of SSE events kept in memory to allow client to catch up on reconnection
    sse_events_cache_size: int = 1024
    backend_mocked_data: dict[OrganizationID, MemoryOrganization] | None = None

    scws_config: ScwsConfig | None = None

    def logging_kwargs(self) -> dict[str, str]:
        """
        Provide a safe dictionary for logging the backend configuration.
        """
        kwargs = {
            field.name: repr(getattr(self, field.name)) for field in fields(self) if field.repr
        }
        kwargs["administration_token"] = "***"
        kwargs["fake_account_password_algorithm_seed"] = "***"
        return kwargs

    def __post_init__(self):
        # Sanity checks
        assert self.sse_keepalive is None or self.sse_keepalive >= 0, self.sse_keepalive
        assert self.organization_initial_realm_deletion_min_archiving_period >= 0, (
            self.organization_initial_realm_deletion_min_archiving_period
        )
        assert self.email_rate_limit_cooldown_delay >= 0, self.email_rate_limit_cooldown_delay
        assert self.email_rate_limit_max_per_hour >= 0, self.email_rate_limit_max_per_hour

        self.email_rate_limit = EmailRateLimit(
            cooldown_delay=self.email_rate_limit_cooldown_delay,
            max_per_hour=self.email_rate_limit_max_per_hour,
        )
