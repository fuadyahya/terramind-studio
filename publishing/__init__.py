"""TerraMind Water 4.0 Evolution — Multi-Platform Publishing Manager & Honest Analytics."""
from publishing.base import (
    ALL_PLATFORMS,
    PLATFORM_LABELS,
    PUB_STATUSES,
    PlatformConnector,
    PublishResult,
    AnalyticsResult,
    HttpClient,
    default_http_request,
)
from publishing.credentials import CredentialVault, OAuthPKCE, create_pkce_pair
from publishing.export_profiles import validate_media_for_platform, prepare_export_for_platform
from publishing.metadata import generate_platform_metadata
from publishing.manager import PublishingManager, ApprovalRequiredError, PublishingError
from publishing.scheduler import PublicationScheduler
from publishing.analytics import AnalyticsManager

__all__ = [
    "ALL_PLATFORMS",
    "PLATFORM_LABELS",
    "PUB_STATUSES",
    "PlatformConnector",
    "PublishResult",
    "AnalyticsResult",
    "HttpClient",
    "default_http_request",
    "CredentialVault",
    "OAuthPKCE",
    "create_pkce_pair",
    "validate_media_for_platform",
    "prepare_export_for_platform",
    "generate_platform_metadata",
    "PublishingManager",
    "ApprovalRequiredError",
    "PublishingError",
    "PublicationScheduler",
    "AnalyticsManager",
]
