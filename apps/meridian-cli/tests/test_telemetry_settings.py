"""The telemetry settings from the environment. The names are the products' own, so no key is in
`meridian.toml`."""

import base64

import pytest

from meridian.adapters.cli.telemetry_settings import Address, TelemetrySettings

OTEL = {
    "OTEL_EXPORTER_OTLP_ENDPOINT": "https://otlp.example/otlp",
    "OTEL_EXPORTER_OTLP_HEADERS": "Authorization=Basic%20Z3JhZg==,X-Scope-OrgID=k3y",
}
LANGFUSE = {
    "LANGFUSE_BASE_URL": "https://lf.example",
    "LANGFUSE_PUBLIC_KEY": "pk-lf-1",
    "LANGFUSE_SECRET_KEY": "sk-lf-s3cret",
}
SYSTEM = Address(
    name="system traces",
    url="https://otlp.example/otlp/v1/traces",
    headers={"Authorization": "Basic Z3JhZg==", "X-Scope-OrgID": "k3y"},
    text=False,
    agents_only=False,
)
AGENTS = Address(
    name="agent traces",
    url="https://lf.example/api/public/otel/v1/traces",
    headers={
        "Authorization": "Basic " + base64.b64encode(b"pk-lf-1:sk-lf-s3cret").decode(),
        "x-langfuse-ingestion-version": "4",
    },
    text=False,
    agents_only=True,
)


@pytest.mark.parametrize(
    ("env", "addresses"),
    [
        ({}, ()),
        (OTEL, (SYSTEM,)),
        (LANGFUSE, (AGENTS,)),
        (OTEL | LANGFUSE, (SYSTEM, AGENTS)),
        ({k: v for k, v in LANGFUSE.items() if k != "LANGFUSE_BASE_URL"}, ()),
        (dict.fromkeys(OTEL | LANGFUSE, " "), ()),
    ],
)
def test_each_address_is_on_only_when_it_is_set(
    env: dict[str, str], addresses: tuple[Address, ...]
) -> None:
    assert TelemetrySettings.from_env(env) == TelemetrySettings(addresses, logs=None)


@pytest.mark.parametrize(
    ("url", "sent_to"),
    [
        ("http://127.0.0.1:4318", "http://127.0.0.1:4318/v1/traces"),
        ("http://127.0.0.1:4318/", "http://127.0.0.1:4318/v1/traces"),
        ("https://g.example/otlp/", "https://g.example/otlp/v1/traces"),
        ("https://g.example/otlp?key=k3y", "https://g.example/otlp/v1/traces?key=k3y"),
    ],
)
def test_the_path_of_traces_follows_the_otel_address(url: str, sent_to: str) -> None:
    [address] = TelemetrySettings.from_env({"OTEL_EXPORTER_OTLP_ENDPOINT": url}).addresses
    assert (address.url, dict(address.headers)) == (sent_to, {})


def test_a_slash_at_the_end_of_the_langfuse_address_changes_nothing() -> None:
    env = LANGFUSE | {"LANGFUSE_BASE_URL": "https://lf.example/"}
    assert TelemetrySettings.from_env(env).addresses == (AGENTS,)


@pytest.mark.parametrize("value", ["", "0", "true", "yes"])
def test_only_1_turns_a_text_switch_on(value: str) -> None:
    env = OTEL | LANGFUSE | {"MERIDIAN_OTEL_TEXT": value, "MERIDIAN_LANGFUSE_TEXT": "1"}
    settings = TelemetrySettings.from_env(env)
    assert [a.text for a in settings.addresses] == [False, True]
    assert settings.text


def test_no_address_gets_text_by_default() -> None:
    assert not TelemetrySettings.from_env(OTEL | LANGFUSE).text
    assert not TelemetrySettings.from_env({"MERIDIAN_OTEL_TEXT": "1"}).text


@pytest.mark.parametrize("value", ["none", ""])
def test_the_logs_are_off_with_another_value_than_otlp(value: str) -> None:
    assert TelemetrySettings.from_env(OTEL | {"OTEL_LOGS_EXPORTER": value}).logs is None


def test_the_logs_go_to_the_otel_address_only() -> None:
    settings = TelemetrySettings.from_env(OTEL | LANGFUSE | {"OTEL_LOGS_EXPORTER": "otlp"})
    assert settings.logs == Address(
        name="logs",
        url="https://otlp.example/otlp/v1/logs",
        headers=SYSTEM.headers,
        text=False,
        agents_only=False,
    )
    assert settings.addresses == (SYSTEM, AGENTS)


@pytest.mark.parametrize(
    ("env", "variable"),
    [
        (LANGFUSE | {"LANGFUSE_PUBLIC_KEY": ""}, "LANGFUSE_PUBLIC_KEY"),
        (LANGFUSE | {"LANGFUSE_SECRET_KEY": ""}, "LANGFUSE_SECRET_KEY"),
        (LANGFUSE | {"OTEL_LOGS_EXPORTER": "otlp"}, "OTEL_LOGS_EXPORTER"),
        (LANGFUSE | {"LANGFUSE_BASE_URL": "lf.example/s3cret"}, "LANGFUSE_BASE_URL"),
        (LANGFUSE | {"LANGFUSE_BASE_URL": "https://u:s3cret@lf.example"}, "LANGFUSE_BASE_URL"),
        ({"OTEL_EXPORTER_OTLP_ENDPOINT": "https://u:s3cret"}, "OTEL_EXPORTER_OTLP_ENDPOINT"),
        ({"OTEL_EXPORTER_OTLP_ENDPOINT": "https://[s3cret"}, "OTEL_EXPORTER_OTLP_ENDPOINT"),
        (
            OTEL | {"OTEL_EXPORTER_OTLP_HEADERS": "Authorization: Basic s3cret=="},
            "OTEL_EXPORTER_OTLP_HEADERS",
        ),
        (OTEL | {"OTEL_EXPORTER_OTLP_HEADERS": "s3cret"}, "OTEL_EXPORTER_OTLP_HEADERS"),
    ],
)
def test_a_wrong_setting_is_named_with_no_value(env: dict[str, str], variable: str) -> None:
    with pytest.raises(ValueError, match=variable) as raised:
        TelemetrySettings.from_env(env)
    assert "s3cret" not in str(raised.value) and "sk-lf" not in str(raised.value)
    assert raised.value.__context__ is None  # a traceback would show its message


def test_no_key_and_no_password_is_in_the_repr_or_the_place() -> None:
    env = OTEL | LANGFUSE | {"OTEL_EXPORTER_OTLP_ENDPOINT": "https://u:s3cret@g.example/o?key=k3y"}
    settings = TelemetrySettings.from_env(env)
    shown = repr(settings) + "".join(a.place for a in settings.addresses)
    assert not any(key in shown for key in ("s3cret", "k3y", "Z3JhZg", "Basic", "u:"))
    assert settings.addresses[0].place == "https://g.example/o/v1/traces"
