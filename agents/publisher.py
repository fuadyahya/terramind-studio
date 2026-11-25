from agents.base import BaseAgent


class Publisher(BaseAgent):
    role = "SEO & Publisher"
    system_prompt = """You prepare YouTube Shorts metadata in natural English. Return JSON with title,
description, hashtags, tags, pinned_comment, and publication_status. Do not claim to upload anything.
Keep metadata accurate and non-clickbait. The upload API is not configured."""

    def demo_response(self, payload):
        script = payload.get("script", {})
        if not isinstance(script, dict):
            script = {}

        title = str(
            script.get("title")
            or payload.get("topic")
            or "Untitled Educational Short"
        ).strip()

        narration = str(
            script.get("narration")
            or script.get("script")
            or script.get("body")
            or ""
        ).strip()

        topic = str(
            payload.get("topic")
            or script.get("topic")
            or title
        ).strip()

        # Derive lightweight metadata keywords from the actual topic.
        import re

        stop_words = {
            "about", "after", "again", "also", "because", "could",
            "does", "from", "have", "into", "just", "more", "most",
            "that", "their", "there", "these", "this", "those",
            "through", "what", "when", "where", "which", "while",
            "with", "would", "your", "why", "how", "the", "and",
            "for", "are", "was", "were", "you", "can", "its"
        }

        words = re.findall(r"[A-Za-z0-9]+", f"{topic} {title}")
        keywords = []
        for word in words:
            normalized = word.lower()
            if normalized not in stop_words and len(normalized) > 2:
                if normalized not in keywords:
                    keywords.append(normalized)

        hashtags = ["#Shorts"]
        for keyword in keywords[:3]:
            hashtags.append("#" + keyword.capitalize())

        tags = []
        for tag in [topic.lower(), *keywords[:4], "science explained", "educational shorts"]:
            if tag and tag not in tags:
                tags.append(tag)

        if narration:
            description_body = narration[:700].strip()
        else:
            description_body = (
                f"Explore {topic} in this short educational animation."
            )

        description = (
            f"{title}\n\n"
            f"{description_body}\n\n"
            "Educational animation. Research sources require verification."
        )

        pinned_comment = (
            f"What would you like to know next about {topic}?"
        )

        return {
            "title": title[:95],
            "description": description,
            "hashtags": hashtags,
            "tags": tags[:10],
            "pinned_comment": pinned_comment,
            "publication_status": "DRAFT_ONLY_UPLOAD_NOT_CONFIGURED"
        }
