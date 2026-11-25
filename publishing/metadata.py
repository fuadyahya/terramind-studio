"""Platform-specific editable metadata generation grounded strictly in episode script & research."""
from __future__ import annotations

import re
from typing import Any


def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _extract_hashtags(topic: str, pillar: str, limit: int = 5) -> list[str]:
    base_map = {
        "science": ["#Science", "#HowItWorks", "#Curiosity"],
        "history": ["#History", "#AncientEngineering", "#DidYouKnow"],
        "technology": ["#Technology", "#Engineering", "#HowItWorks"],
        "psychology": ["#Psychology", "#BrainScience", "#Mind"],
        "phenomena": ["#NaturePhenomena", "#Physics", "#EarthScience"],
    }
    tags = list(base_map.get(pillar.lower().strip(), ["#Educational", "#Explainer"]))
    words = [
        w for w in re.findall(r"[A-Za-z][A-Za-z0-9]+", topic)
        if len(w) >= 4 and w.lower() not in {"does", "what", "when", "where", "with", "from", "that", "this", "actually", "into", "their", "about"}
    ]
    for w in words:
        tag = f"#{w.capitalize()}"
        if tag.lower() not in {t.lower() for t in tags}:
            tags.append(tag)
        if len(tags) >= limit:
            break
    return tags[:limit]


def _trim(text: str, max_chars: int) -> str:
    text = text.strip()
    if len(text) <= max_chars:
        return text
    return text[: max(1, max_chars - 1)].rstrip() + "…"


def generate_platform_metadata(
    *,
    topic: str,
    pillar: str,
    episode: dict[str, Any] | None = None,
    script: dict[str, Any] | None = None,
    research: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Generate editable, policy-compliant metadata drafts for all 5 target platforms."""
    ep = episode or {}
    sc = script or {}
    res = research or {}

    title_raw = _clean_text(topic or ep.get("topic") or sc.get("title") or "TerraMind Explainer")
    scenes = ep.get("scenes") if isinstance(ep.get("scenes"), list) else []
    first_narration = ""
    if scenes and isinstance(scenes[0], dict):
        first_narration = _clean_text(scenes[0].get("narration") or "")
    if not first_narration:
        first_narration = _clean_text(sc.get("hook") or sc.get("narration") or "")

    # Extract concise 1-2 sentence factual synopsis strictly from existing episode narration
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", first_narration) if s.strip()]
    hook_line = sentences[0] if sentences else title_raw
    source_line = _clean_text(ep.get("source") or "")
    if not source_line and isinstance(res.get("sources"), list) and res["sources"]:
        first_src = res["sources"][0]
        if isinstance(first_src, dict):
            source_line = _clean_text(first_src.get("title") or first_src.get("source") or "")

    tags_5 = _extract_hashtags(title_raw, pillar, limit=5)
    yt_tags = ["#Shorts", *tags_5[:4]]
    yt_tag_str = " ".join(yt_tags)
    tag_str_4 = " ".join(tags_5[:4])

    yt_desc_parts = [hook_line]
    if source_line:
        yt_desc_parts.append(f"Research reference: {source_line}")
    yt_desc_parts.append(yt_tag_str)

    x_base = f"{title_raw} — {hook_line}"
    x_tags = " ".join(tags_5[:2])
    x_caption = _trim(f"{x_base} {x_tags}".strip(), 280)

    return {
        "youtube_shorts": {
            "platform": "youtube_shorts",
            "title": _trim(title_raw, 100),
            "description": _trim("\n\n".join(yt_desc_parts), 5000),
            "caption": _trim("\n\n".join(yt_desc_parts), 5000),
            "hashtags": yt_tags,
            "visibility": "private",
            "allowed_visibilities": ["private", "unlisted", "public"],
            "platform_options": {
                "category_id": "27",  # Education
                "made_for_kids": False,
                "contains_synthetic_media": False,
            },
            "policy_notice": (
                "Unverified Google OAuth apps are locked to 'private' visibility until Google API audit approval. "
                "Default quota allows ~6 uploads/day (1,600 units per videos.insert)."
            ),
        },
        "tiktok": {
            "platform": "tiktok",
            "title": _trim(title_raw, 150),
            "caption": _trim(f"{hook_line}\n\n{tag_str_4}", 2200),
            "description": _trim(f"{hook_line}\n\n{tag_str_4}", 2200),
            "hashtags": tags_5[:5],
            # TikTok UX Guidelines strictly prohibit pre-selecting privacy_level!
            "visibility": "",
            "allowed_visibilities": ["PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR", "SELF_ONLY"],
            "platform_options": {
                "post_mode": "inbox_draft",  # inbox_draft (video.upload) | direct_post (video.publish)
                "allow_comment": False,
                "allow_duet": False,
                "allow_stitch": False,
                "commercial_content": False,
                "brand_organic": False,
                "branded_content": False,
                "ai_generated_disclosure": True,
                "creator_consent_confirmed": False,
            },
            "policy_notice": (
                "TikTok Content Posting API prohibits watermarks (clean watermark-free copy prepared automatically), "
                "forbids pre-selecting privacy level, and restricts Direct Post audit approval for internal/personal "
                "utility tools (use Inbox Draft or Manual Fallback)."
            ),
        },
        "facebook_reels": {
            "platform": "facebook_reels",
            "title": _trim(title_raw, 255),
            "description": _trim(f"{title_raw}\n\n{hook_line}\n\n{tag_str_4}", 2200),
            "caption": _trim(f"{title_raw}\n\n{hook_line}\n\n{tag_str_4}", 2200),
            "hashtags": tags_5[:4],
            "visibility": "PUBLISHED",
            "allowed_visibilities": ["PUBLISHED", "DRAFT"],
            "platform_options": {
                "page_id": "",
            },
            "policy_notice": (
                "Meta Graph API Page Reels supports Facebook Pages ONLY (not personal profiles), requires Meta App "
                "Review (pages_manage_posts, pages_read_engagement), and targets 3–90 second Reels."
            ),
        },
        "instagram_reels": {
            "platform": "instagram_reels",
            "title": "",
            "caption": _trim(f"{title_raw}\n\n{hook_line}\n\n{tag_str_4}", 2200),
            "description": _trim(f"{title_raw}\n\n{hook_line}\n\n{tag_str_4}", 2200),
            "hashtags": tags_5[:5],
            "visibility": "PUBLISHED",
            "allowed_visibilities": ["PUBLISHED"],
            "platform_options": {
                "share_to_feed": True,
                "ig_user_id": "",
                "staged_video_url": "",
            },
            "policy_notice": (
                "Instagram Content Publishing API requires an Instagram Professional (Business/Creator) account "
                "linked to a Facebook Page AND a public HTTPS video_url (TERRAMIND_MEDIA_STAGING_URL is opt-in and "
                "disabled by default — otherwise uses guided Manual Fallback)."
            ),
        },
        "x": {
            "platform": "x",
            "title": "",
            "caption": x_caption,
            "description": x_caption,
            "hashtags": tags_5[:2],
            "visibility": "public",
            "allowed_visibilities": ["public"],
            "platform_options": {
                "reply_settings": "everyone",
            },
            "cost_warning": (
                "X API v2 uses pay-per-use prepaid credits (approx. $0.015/post; media upload credits apply). "
                "Explicit user acknowledgment is required before API posting, or use Manual Fallback at zero API cost."
            ),
            "policy_notice": (
                "X API v2 requires OAuth 2.0 PKCE with media.write + tweet.write + offline.access and prepaid API credits."
            ),
        },
    }
