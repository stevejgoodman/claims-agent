from collections.abc import Mapping
from typing import Any

import aws_cdk as cdk
import local_config
from aws_cdk.assertions import Match, Template
from data_stack import InsurecoData


def build() -> tuple[cdk.App, InsurecoData]:
    app = cdk.App()
    stack = InsurecoData(
        app,
        "InsurecoDevData",
        stack_name="insureco-dev-data",
        env=cdk.Environment(account="111111111111", region="us-east-1"),
        env_name="dev",
        config=local_config.load(account=None),
        termination_protection=True,
    )
    cdk.Tags.of(app).add("project", "insureco")
    cdk.Tags.of(app).add("env", "dev")
    return app, stack


def template() -> Template:
    return Template.from_stack(build()[1])


def only(resources: Mapping[str, Any]) -> dict[str, Any]:
    assert len(resources) == 1
    return next(iter(resources.values()))


def test_the_cluster_is_aurora_17_9_with_a_managed_master_password():
    cluster = only(template().find_resources("AWS::RDS::DBCluster"))

    props = cluster["Properties"]
    assert props["Engine"] == "aurora-postgresql"
    assert props["EngineVersion"] == "17.9"
    assert props["DatabaseName"] == "insureco"
    assert props["ManageMasterUserPassword"] is True
    assert props["StorageEncrypted"] is True


def test_it_scales_to_zero_and_pauses_after_five_minutes():
    cluster = only(template().find_resources("AWS::RDS::DBCluster"))

    assert cluster["Properties"]["ServerlessV2ScalingConfiguration"] == {
        "MinCapacity": 0,
        "MaxCapacity": 2,
        "SecondsUntilAutoPause": 300,
    }


def test_one_public_serverless_writer_and_no_proxy():
    t = template()

    instance = only(t.find_resources("AWS::RDS::DBInstance"))
    assert instance["Properties"]["DBInstanceClass"] == "db.serverless"
    assert instance["Properties"]["PubliclyAccessible"] is True
    t.resource_count_is("AWS::RDS::DBProxy", 0)


def test_tls_is_forced_by_the_cluster_parameter_group():
    t = template()

    t.has_resource_properties(
        "AWS::RDS::DBClusterParameterGroup",
        {"Parameters": Match.object_like({"rds.force_ssl": "1"})},
    )


def test_5432_is_open_to_the_world_in_the_default_vpcs_subnets():
    t = template()

    t.has_resource_properties(
        "AWS::EC2::SecurityGroup",
        {
            "SecurityGroupIngress": [
                Match.object_like(
                    {"CidrIp": "0.0.0.0/0", "FromPort": 5432, "ToPort": 5432}
                )
            ]
        },
    )
    t.has_resource_properties(
        "AWS::RDS::DBSubnetGroup",
        {"SubnetIds": ["subnet-00000001", "subnet-00000002"]},
    )


def test_destroying_the_stack_deletes_the_data_with_no_snapshot():
    t = template()

    for kind in ("AWS::RDS::DBCluster", "AWS::RDS::DBInstance"):
        resource = only(t.find_resources(kind))
        assert resource["DeletionPolicy"] == "Delete"
    cluster = only(t.find_resources("AWS::RDS::DBCluster"))
    assert cluster["Properties"].get("DeletionProtection") is False


def test_each_role_has_an_empty_secret_named_for_the_app_stack_to_find():
    secrets = template().find_resources("AWS::SecretsManager::Secret")

    names = {s["Properties"]["Name"] for s in secrets.values()}
    assert names == {
        "insureco-dev/database/insureco_app",
        "insureco-dev/database/insureco_agent",
        "insureco-dev/database/insureco_memory",
    }
    for secret in secrets.values():
        assert "GenerateSecretString" not in secret["Properties"]
        assert "SecretString" not in secret["Properties"]


def test_the_stack_is_protected_tagged_and_exports_nothing():
    app, stack = build()

    artifact = app.synth().get_stack_by_name(stack.stack_name)

    assert stack.termination_protection
    assert artifact.tags == {"project": "insureco", "env": "dev"}
    assert "Outputs" not in Template.from_stack(stack).to_json()
