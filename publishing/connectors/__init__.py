"""Official platform connectors for TerraMind Multi-Platform Publishing Manager."""
from publishing.connectors.youtube import YouTubeShortsConnector
from publishing.connectors.tiktok import TikTokConnector
from publishing.connectors.facebook import FacebookReelsConnector
from publishing.connectors.instagram import InstagramReelsConnector
from publishing.connectors.x import XConnector

CONNECTOR_CLASSES = {
    "youtube_shorts": YouTubeShortsConnector,
    "tiktok": TikTokConnector,
    "facebook_reels": FacebookReelsConnector,
    "instagram_reels": InstagramReelsConnector,
    "x": XConnector,
}

__all__ = [
    "CONNECTOR_CLASSES",
    "YouTubeShortsConnector",
    "TikTokConnector",
    "FacebookReelsConnector",
    "InstagramReelsConnector",
    "XConnector",
]
