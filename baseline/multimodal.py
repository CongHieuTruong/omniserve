from typing import Any


def normalize_vision_messages(
    messages: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    normalized = []
    for message in messages:
        content = message.get("content")
        if not isinstance(content, list):
            normalized.append(message)
            continue

        parts = []
        for part in content:
            if not isinstance(part, dict):
                raise TypeError("multimodal message content items must be objects")
            if part.get("type") == "image_url":
                image_url = part.get("image_url")
                url = image_url.get("url") if isinstance(image_url, dict) else None
                if not isinstance(url, str) or not url:
                    raise ValueError("image_url items must include a non-empty url")
                parts.append({"type": "image", "image": url})
            elif part.get("type") == "text":
                text = part.get("text")
                if not isinstance(text, str):
                    raise ValueError("text items must include a string text value")
                parts.append(part)
            elif part.get("type") in {"image", "video"}:
                parts.append(part)
            else:
                raise ValueError(f"unsupported multimodal content type: {part.get('type')}")

        normalized.append({**message, "content": parts})
    return normalized
