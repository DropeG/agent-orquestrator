from agent_orchestrator.observability.sanitization import (
    REDACTED,
    TRUNCATION_MARKER,
    bound_text,
    redact,
    sanitize_for_storage,
)


def test_redacts_representative_provider_credentials() -> None:
    text = " ".join(
        (
            "sk-proj-abcdefghijklmnopqrstuv",
            "github_pat_abcdefghijklmnopqrstuvwxyz123456",
            "ghp_abcdefghijklmnopqrstuvwxyz123456",
            "sh" + "pat_" + "abcdef0123456789abcdef0123456789",
            "APP_USR-abcdefghijklmnopqrstuvwxyz123456",
            "Bearer header.payload.signature",
            "access_token=visible-no-more",
        )
    )

    result = redact(text)

    assert result.count(REDACTED) == 7
    assert "visible-no-more" not in result


def test_sensitive_mapping_keys_are_replaced_before_nested_values_are_stored() -> None:
    result = sanitize_for_storage(
        {"authorization": "not-pattern-shaped", "safe": {"password": "also-short"}}
    )

    assert result == {"authorization": REDACTED, "safe": {"password": REDACTED}}


def test_bounds_utf8_output_without_splitting_a_character() -> None:
    result = bound_text("á" * 100, limit_bytes=40)

    assert result.endswith(TRUNCATION_MARKER)
    assert len(result.encode("utf-8")) <= 40
