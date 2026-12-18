"""``insureco-dev-app``'s app target, context and memory functions, the Gateway's
Lambda targets, and the empty OpenAI key secret."""

import pytest

from tests.infra.dev_app import actions_of, function_with, role_statements, template

APP_TARGET = "app_target.lambda_handler.handler"
CONTEXT = "context_layer.lambda_handler.handler"
MEMORY = "memory_store.lambda_handler.handler"
PYTHONPATH = "/var/task/src:/var/runtime"


@pytest.mark.parametrize(
    ("handler", "memory_mb", "timeout", "reserved"),
    [(APP_TARGET, 256, 70, 10), (CONTEXT, 512, 30, 5), (MEMORY, 1024, 60, 5)],
)
def test_each_function_has_its_settings(handler, memory_mb, timeout, reserved):
    props = function_with(template(), handler)

    assert props["Runtime"] == "python3.12"
    assert props["Architectures"] == ["arm64"]
    assert props["MemorySize"] == memory_mb
    assert props["Timeout"] == timeout
    assert props["ReservedConcurrentExecutions"] == reserved
    assert props["TracingConfig"] == {"Mode": "Active"}


@pytest.mark.parametrize("handler", [APP_TARGET, CONTEXT, MEMORY])
def test_reserved_concurrency_can_be_switched_off(handler):
    props = function_with(template(reserve_concurrency=False), handler)

    assert "ReservedConcurrentExecutions" not in props


def test_the_context_function_has_no_settings_and_no_secrets():
    found = template()
    props = function_with(found, CONTEXT)

    assert props["Environment"]["Variables"] == {"PYTHONPATH": PYTHONPATH}
    for statement in role_statements(found, props["Role"]):
        assert not any(a.startswith("secretsmanager:") for a in actions_of(statement))


def test_the_memory_function_reads_only_its_database_url_and_the_openai_key():
    found = template()
    props = function_with(found, MEMORY)
    openai_key = next(
        iter(
            found.find_resources(
                "AWS::SecretsManager::Secret",
                {"Properties": {"Name": "insureco-dev/openai-key"}},
            )
        )
    )
    secrets = [
        str(statement["Resource"])
        for statement in role_statements(found, props["Role"])
        if any(a.startswith("secretsmanager:") for a in actions_of(statement))
    ]

    assert props["Environment"]["Variables"] == {
        "INSURECO_ENV": "dev",
        "PYTHONPATH": PYTHONPATH,
    }
    assert len(secrets) == 2
    assert str({"Ref": openai_key}) in secrets
    assert any(
        "secret:insureco-dev/database/insureco_memory-??????" in s for s in secrets
    )


def test_the_openai_key_secret_is_made_empty():
    secrets = template().find_resources(
        "AWS::SecretsManager::Secret",
        {"Properties": {"Name": "insureco-dev/openai-key"}},
    )

    assert len(secrets) == 1
    props = next(iter(secrets.values()))["Properties"]
    assert "SecretString" not in props
    assert "GenerateSecretString" not in props


def test_each_function_keeps_its_logs_7_days():
    found = template()
    log_groups = found.find_resources("AWS::Logs::LogGroup")

    for handler in (CONTEXT, MEMORY):
        group = function_with(found, handler)["LoggingConfig"]["LogGroup"]["Ref"]
        assert log_groups[group]["Properties"]["RetentionInDays"] == 7
