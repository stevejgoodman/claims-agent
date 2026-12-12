"""Reading a stack's outputs from CloudFormation, against a stand-in client."""

import pytest
from botocore.exceptions import ClientError

from insureco import deployed
from insureco.deployed import CloudFormation


def error(code: str, message: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": message}}, "DescribeStacks")


class FakeClient:
    def __init__(self, stacks=None, failure=None, client=None):
        self.stacks, self.failure, self.client = stacks, failure, client or {}
        self.asked: list[tuple[str, str]] = []

    def describe_stacks(self, StackName):
        if self.failure:
            raise self.failure
        return {"Stacks": self.stacks}

    def describe_user_pool_client(self, UserPoolId, ClientId):
        self.asked.append((UserPoolId, ClientId))
        return {"UserPoolClient": self.client}


def cloudformation(monkeypatch, client: FakeClient) -> CloudFormation:
    monkeypatch.setattr(deployed.boto3, "client", lambda _: client)
    return CloudFormation()


def test_reads_the_cognito_clients_secret(monkeypatch):
    client = FakeClient(client={"ClientSecret": "s"})
    found = cloudformation(monkeypatch, client)

    assert found.client_secret("us-east-1_pool", "the-client") == "s"
    assert client.asked == [("us-east-1_pool", "the-client")]


def test_a_client_without_a_secret_gives_none(monkeypatch):
    found = cloudformation(monkeypatch, FakeClient())

    assert found.client_secret("us-east-1_pool", "the-client") is None


def test_reads_an_output(monkeypatch):
    outputs = [
        {"OutputKey": "Other", "OutputValue": "x"},
        {"OutputKey": "AppUrl", "OutputValue": "https://u/"},
    ]
    found = cloudformation(monkeypatch, FakeClient([{"Outputs": outputs}]))

    assert found.output("insureco-dev-app", "AppUrl") == "https://u/"


def test_a_stack_without_the_output_gives_none(monkeypatch):
    found = cloudformation(monkeypatch, FakeClient([{}]))

    assert found.output("insureco-dev-app", "AppUrl") is None


def test_a_missing_stack_gives_none(monkeypatch):
    missing = error("ValidationError", "Stack with id insureco-dev-app does not exist")
    found = cloudformation(monkeypatch, FakeClient(failure=missing))

    assert found.output("insureco-dev-app", "AppUrl") is None


def test_other_errors_are_raised(monkeypatch):
    denied = error("AccessDenied", "not allowed")
    found = cloudformation(monkeypatch, FakeClient(failure=denied))

    with pytest.raises(ClientError):
        found.output("insureco-dev-app", "AppUrl")
