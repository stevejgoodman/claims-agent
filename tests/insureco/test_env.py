"""`insureco env pull` and `env clear`, against stand-in AWS clients."""

import pytest
from botocore.exceptions import NoCredentialsError
from psycopg.conninfo import conninfo_to_dict

from insureco import cli
from insureco.connect import CA_BUNDLE
from insureco.env_file import remove_keys, set_values, value_of

URL = "https://abc123.lambda-url.us-east-1.on.aws/"
GATEWAY = "https://gw-1.gateway.bedrock-agentcore.us-east-1.amazonaws.com/mcp"
TOKEN_URL = "https://insureco-dev-ab12.auth.us-east-1.amazoncognito.com/oauth2/token"
OUTPUTS = {
    "AppUrl": URL,
    "GatewayUrl": GATEWAY,
    "CognitoUserPoolId": "us-east-1_pool",
    "CognitoClientId": "the-client",
    "CognitoTokenUrl": TOKEN_URL,
}
PULLED = {
    "CLAIMS_AGENT_API",
    "CLAIMS_AGENT_API_KEY",
    "AGENT_DATABASE_URL",
    "GATEWAY_URL",
    "COGNITO_CLIENT_ID",
    "COGNITO_CLIENT_SECRET",
    "COGNITO_TOKEN_URL",
}
AGENT_URL = (
    "postgresql://insureco_agent:pw@db.example.com:5432/insureco"
    "?sslmode=verify-full&sslrootcert=/someone/else/global-bundle.pem"
)
EXISTING = """# my settings
OPENROUTER_API_KEY='or-key'
CLAIMS_AGENT_API=http://localhost:8000

SECURITY_CHECK_MODEL=some/model
"""


class FakeSecrets:
    def __init__(self, values: dict[str, str | None]) -> None:
        self.values = values

    def read(self, name: str) -> str | None:
        return self.values[name]


class FakeDeployed:
    def __init__(self, outputs: dict[tuple[str, str], str]) -> None:
        self.outputs = outputs
        self.secrets = {("us-east-1_pool", "the-client"): "the-client-secret"}

    def output(self, stack: str, name: str) -> str | None:
        return self.outputs.get((stack, name))

    def client_secret(self, pool_id: str, client_id: str) -> str | None:
        return self.secrets.get((pool_id, client_id))


def deployed_secrets() -> dict[str, str | None]:
    return {
        "insureco-dev/agent-key/direct": "the-direct-key",
        "insureco-dev/database/insureco_agent": AGENT_URL,
    }


@pytest.fixture
def env_file(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    monkeypatch.setattr(cli, "ENV_FILE", path)
    return path


@pytest.fixture
def aws(monkeypatch):
    """Stand-ins for Secrets Manager and CloudFormation, holding a deployed dev."""
    secrets = FakeSecrets(deployed_secrets())
    deployed = FakeDeployed(
        {("insureco-dev-app", name): value for name, value in OUTPUTS.items()}
    )
    monkeypatch.setattr(cli, "SecretsManager", lambda: secrets)
    monkeypatch.setattr(cli, "CloudFormation", lambda: deployed)
    return secrets, deployed


def values_in(text: str) -> dict[str, str]:
    pairs = (line.split("=", 1) for line in text.splitlines() if "=" in line)
    return {key: value.strip("'") for key, value in pairs if not key.startswith("#")}


def test_pull_writes_the_seven_settings_and_keeps_the_rest(env_file, aws):
    env_file.write_text(EXISTING)

    cli.main(["env", "pull", "--env", "dev"])

    text = env_file.read_text()
    values = values_in(text)
    assert values["CLAIMS_AGENT_API"] == URL.rstrip("/")
    assert env_file.stat().st_mode & 0o777 == 0o600
    assert values["CLAIMS_AGENT_API_KEY"] == "the-direct-key"
    database = conninfo_to_dict(values["AGENT_DATABASE_URL"])
    assert database["sslrootcert"] == str(CA_BUNDLE)
    assert database["user"] == "insureco_agent"
    assert values["GATEWAY_URL"] == GATEWAY
    assert values["COGNITO_CLIENT_ID"] == "the-client"
    assert values["COGNITO_CLIENT_SECRET"] == "the-client-secret"
    assert values["COGNITO_TOKEN_URL"] == TOKEN_URL
    lines = text.splitlines()
    assert lines[:2] == ["# my settings", "OPENROUTER_API_KEY='or-key'"]
    assert lines[2].startswith("CLAIMS_AGENT_API='https://")
    assert lines[3:5] == ["", "SECURITY_CHECK_MODEL=some/model"]
    assert text.count("CLAIMS_AGENT_API=") == 1


def test_pull_twice_changes_nothing_more(env_file, aws):
    cli.main(["env", "pull", "--env", "dev"])
    once = env_file.read_text()

    cli.main(["env", "pull", "--env", "dev"])

    assert env_file.read_text() == once


def test_pull_makes_a_env_file_when_there_is_none(env_file, aws):
    cli.main(["env", "pull", "--env", "dev"])

    assert set(values_in(env_file.read_text())) == PULLED


def test_pull_without_the_app_stack_names_it_and_touches_nothing(env_file, aws):
    env_file.write_text(EXISTING)
    aws[1].outputs.clear()

    with pytest.raises(SystemExit, match="insureco-dev-app has no AppUrl output"):
        cli.main(["env", "pull", "--env", "dev"])

    assert env_file.read_text() == EXISTING


@pytest.mark.parametrize(
    "missing", ["GatewayUrl", "CognitoClientId", "CognitoTokenUrl", "CognitoUserPoolId"]
)
def test_pull_without_a_gateway_output_names_it_and_touches_nothing(
    env_file, aws, missing
):
    env_file.write_text(EXISTING)
    del aws[1].outputs[("insureco-dev-app", missing)]

    with pytest.raises(SystemExit, match=f"insureco-dev-app has no {missing} output"):
        cli.main(["env", "pull", "--env", "dev"])

    assert env_file.read_text() == EXISTING


def test_pull_with_a_client_without_a_secret_names_it_and_touches_nothing(
    env_file, aws
):
    env_file.write_text(EXISTING)
    aws[1].secrets.clear()

    with pytest.raises(SystemExit, match="the-client has no secret"):
        cli.main(["env", "pull", "--env", "dev"])

    assert env_file.read_text() == EXISTING


def test_pull_with_an_empty_secret_names_it_and_touches_nothing(env_file, aws):
    env_file.write_text(EXISTING)
    aws[0].values["insureco-dev/database/insureco_agent"] = None

    with pytest.raises(SystemExit, match="insureco-dev/database/insureco_agent"):
        cli.main(["env", "pull", "--env", "dev"])

    assert env_file.read_text() == EXISTING


def test_clear_removes_only_the_pulled_settings(env_file, aws):
    env_file.write_text(EXISTING)
    cli.main(["env", "pull", "--env", "dev"])

    cli.main(["env", "clear"])

    assert env_file.read_text() == (
        "# my settings\nOPENROUTER_API_KEY='or-key'\n\n"
        "SECURITY_CHECK_MODEL=some/model\n"
    )


def test_clear_with_nothing_pulled_or_no_file_is_fine(env_file, capsys):
    cli.main(["env", "clear"])
    assert not env_file.exists()

    env_file.write_text("A=1\n")
    cli.main(["env", "clear"])

    assert env_file.read_text() == "A=1\n"
    assert "Removed CLAIMS_AGENT_API" in capsys.readouterr().out


def test_clear_gives_the_worker_back_the_local_apps_key(env_file, aws):
    env_file.write_text(
        "AGENT_DIRECT_KEY='local-key'\nCLAIMS_AGENT_API_KEY='local-key'\n"
    )
    cli.main(["env", "pull", "--env", "dev"])
    assert values_in(env_file.read_text())["CLAIMS_AGENT_API_KEY"] == "the-direct-key"

    cli.main(["env", "clear"])

    assert values_in(env_file.read_text()) == {
        "AGENT_DIRECT_KEY": "local-key",
        "CLAIMS_AGENT_API_KEY": "local-key",
    }


def test_set_values_quotes_values_and_rewrites_an_export_line_in_place():
    text = set_values("export B=old\nC=3\n", {"B": "a b&c", "D": "4"})

    assert text == "B='a b&c'\nC=3\nD='4'\n"


def test_remove_keys_keeps_comments_that_mention_a_key():
    assert remove_keys("# B=old\nB=1\n", ["B"]) == "# B=old\n"


def test_reset_agent_refuses_env_rather_than_clear_the_wrong_database(monkeypatch):
    monkeypatch.setattr(cli, "run_reset_agent", lambda _: pytest.fail("cleared"))

    with pytest.raises(SystemExit, match="--env works with --confirm only"):
        cli.main(["reset", "--agent", "--env", "dev"])


def test_value_of_reads_quoted_and_bare_values():
    assert value_of("A='x y'\nB=2\n# C=3\n", "A") == "x y"
    assert value_of("A='x y'\nB=2\n", "B") == "2"
    assert value_of("# C=3\n", "C") is None
    assert value_of('export D="4\'"\n', "D") == "4'"


def test_pull_with_expired_credentials_exits_and_touches_nothing(env_file, monkeypatch):
    env_file.write_text(EXISTING)

    def expired():
        raise NoCredentialsError()

    monkeypatch.setattr(cli, "SecretsManager", expired)

    with pytest.raises(SystemExit, match="Not pulled: Unable to locate credentials"):
        cli.main(["env", "pull", "--env", "dev"])

    assert env_file.read_text() == EXISTING
