import pytest
from multimodal import normalize_vision_messages


def test_normalize_openai_image_url_and_base64_payloads() -> None:
    data_uri = "data:image/png;base64,ZmFrZQ=="
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "Describe these."},
                {
                    "type": "image_url",
                    "image_url": {"url": "https://example.test/image.png"},
                },
                {"type": "image_url", "image_url": {"url": data_uri}},
            ],
        }
    ]

    normalized = normalize_vision_messages(messages)

    assert normalized[0]["content"] == [
        {"type": "text", "text": "Describe these."},
        {"type": "image", "image": "https://example.test/image.png"},
        {"type": "image", "image": data_uri},
    ]
    assert messages[0]["content"][1]["type"] == "image_url"


def test_normalize_rejects_malformed_image_url() -> None:
    with pytest.raises(ValueError, match="non-empty url"):
        normalize_vision_messages(
            [
                {
                    "role": "user",
                    "content": [{"type": "image_url", "image_url": {}}],
                }
            ]
        )


def test_normalize_rejects_non_object_content_items() -> None:
    with pytest.raises(TypeError, match="content items must be objects"):
        normalize_vision_messages(
            [{"role": "user", "content": ["not-an-object"]}]
        )
