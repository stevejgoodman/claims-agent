"""``insureco-<env>-data``: the Aurora PostgreSQL cluster and the role secrets.

One Serverless v2 writer that pauses when idle, public in the default VPC and
open on 5432 (ADR 0009). The password is the only protection, so TLS is forced.
Nothing here is exported: other stacks read the secrets by name.
"""

import aws_cdk as cdk
from aws_cdk import Acknowledgment, Validations
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_rds as rds
from aws_cdk import aws_secretsmanager as secretsmanager
from constructs import Construct
from local_config import Config

DATABASE = "insureco"
ROLES = ("insureco_app", "insureco_agent", "insureco_memory")
ENGINE_VERSION = rds.AuroraPostgresEngineVersion.VER_17_9
MAX_ACU = 2
AUTO_PAUSE = cdk.Duration.minutes(5)


def secret_name(env_name: str, role: str) -> str:
    """The name of ``role``'s URL secret, which db-init fills and the app reads."""
    return f"insureco-{env_name}/database/{role}"


class InsurecoData(cdk.Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        env_name: str,
        config: Config,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        vpc = ec2.Vpc.from_vpc_attributes(
            self,
            "DefaultVpc",
            vpc_id=config.vpc_id,
            availability_zones=list(config.availability_zones),
            public_subnet_ids=list(config.subnet_ids),
        )
        security_group = ec2.SecurityGroup(
            self, "DatabaseSecurityGroup", vpc=vpc, description="Aurora, open on 5432"
        )
        security_group.add_ingress_rule(
            ec2.Peer.any_ipv4(), ec2.Port.tcp(5432), "PostgreSQL, TLS only"
        )
        parameter_group = rds.ParameterGroup(
            self,
            "ParameterGroup",
            engine=rds.DatabaseClusterEngine.aurora_postgres(version=ENGINE_VERSION),
            parameters={"rds.force_ssl": "1"},
        )
        rds.DatabaseCluster(
            self,
            "Cluster",
            engine=rds.DatabaseClusterEngine.aurora_postgres(version=ENGINE_VERSION),
            default_database_name=DATABASE,
            manage_master_user_password=True,
            credentials=rds.Credentials.from_username("postgres"),
            writer=rds.ClusterInstance.serverless_v2(
                "Writer", publicly_accessible=True
            ),
            serverless_v2_min_capacity=0,
            serverless_v2_max_capacity=MAX_ACU,
            serverless_v2_auto_pause_duration=AUTO_PAUSE,
            vpc=vpc,
            vpc_subnets=ec2.SubnetSelection(subnet_type=ec2.SubnetType.PUBLIC),
            security_groups=[security_group],
            parameter_group=parameter_group,
            storage_encrypted=True,
            deletion_protection=False,
            removal_policy=cdk.RemovalPolicy.DESTROY,
        )
        self._accept_public_database()
        for role in ROLES:
            # Empty on purpose: `insureco db-init` writes each role's URL.
            secretsmanager.CfnSecret(
                self,
                f"{role}Secret",
                name=secret_name(env_name, role),
                description=f"Connection URL for the {role} database role",
            )

    def _accept_public_database(self) -> None:
        """Acknowledge the warnings that ADR 0009's public database triggers."""
        reason = "ADR 0009: public, open on 5432, protected by TLS and passwords"
        for rule in ("W2508", "W9011"):
            Validations.of(self).acknowledge(
                Acknowledgment(id=f"CloudFormation-Validate::{rule}", reason=reason)
            )
        # The route table isn't needed: nothing here reads it.
        Validations.of(self).acknowledge(
            Acknowledgment(
                id="Construct-Annotations::@aws-cdk/aws-ec2:noSubnetRouteTableId",
                reason="Not read by this stack",
            )
        )
