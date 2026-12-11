import json
from pathlib import Path

import local_config
import pytest

ACCOUNT = "123456789012"


def write_local(path: Path, account: str) -> Path:
    path.write_text(
        json.dumps(
            {
                "account": account,
                "budget_email": "me@example.com",
                "vpc_id": "vpc-1",
                "availability_zones": ["us-east-1a"],
                "subnet_ids": ["subnet-1"],
            }
        )
    )
    return path


def test_reads_the_given_file(tmp_path):
    local = write_local(tmp_path / "local.json", ACCOUNT)

    config = local_config.load(ACCOUNT, local_file=local)

    assert config.vpc_id == "vpc-1"
    assert config.subnet_ids == ("subnet-1",)
    assert config.budget_email == "me@example.com"


def test_without_an_account_it_uses_the_examples_placeholders(monkeypatch, tmp_path):
    monkeypatch.delenv("CDK_DEFAULT_ACCOUNT", raising=False)

    config = local_config.load(local_file=tmp_path / "absent.json")

    assert config.vpc_id == "vpc-00000000"


def test_an_account_with_no_local_file_raises_without_the_full_id(tmp_path):
    with pytest.raises(local_config.LocalConfigError) as error:
        local_config.load(ACCOUNT, local_file=tmp_path / "local.json")

    assert ACCOUNT not in str(error.value)
    assert "local.example.json" in str(error.value)


def test_a_different_account_raises_without_naming_either_in_full(tmp_path):
    local = write_local(tmp_path / "local.json", "999999999999")

    with pytest.raises(local_config.LocalConfigError) as error:
        local_config.load(ACCOUNT, local_file=local)

    assert ACCOUNT not in str(error.value)
    assert "999999999999" not in str(error.value)


def test_the_example_file_parses():
    assert local_config.load(account=None).account == "111111111111"
