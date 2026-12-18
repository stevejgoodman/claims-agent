"""``insureco-<env>-app``: the app on Lambda behind a public Function URL, and the
Gateway with its Cognito client and Lambda targets.

The Function URL has no auth: the app's own guards are the only gate (ADR 0008).
The app reads the data stack's ``insureco_app`` secret by name, and two agent
keys this stack generates.
"""

import aws_cdk as cdk
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_secretsmanager as secretsmanager
from bundle import APP_ZIP, PYTHONPATH, RUNTIME, Bundle, lambda_code
from constructs import Construct
from gateway import (
    APP_CONCURRENCY,
    AgentClient,
    AgentGateway,
    AppAt,
    LambdaTargets,
)
from log_groups import week_of_logs

from insureco.names import (
    APP,
    APP_URL_OUTPUT,
    ENV_VARIABLE,
    GATEWAY,
    ROUTES,
    agent_key_secret,
    database_secret,
)

HANDLER = "backend.lambda_handler.handler"
MEMORY_MB = 1024
TIMEOUT = cdk.Duration.seconds(60)
KEY_LENGTH = 40


class InsurecoApp(cdk.Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        env_name: str,
        reserve_concurrency: bool = True,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        log_group = week_of_logs(self, "AppLogs")
        function = lambda_.Function(
            self,
            "App",
            runtime=RUNTIME,
            architecture=lambda_.Architecture.ARM_64,
            code=lambda_code(Bundle(APP_ZIP)),
            handler=HANDLER,
            memory_size=MEMORY_MB,
            timeout=TIMEOUT,
            reserved_concurrent_executions=(
                APP_CONCURRENCY if reserve_concurrency else None
            ),
            environment={ENV_VARIABLE: env_name, "PYTHONPATH": PYTHONPATH},
            log_group=log_group,
            tracing=lambda_.Tracing.ACTIVE,
            # JSON logs let Lambda set the app's log level, so its INFO lines show.
            logging_format=lambda_.LoggingFormat.JSON,
            application_log_level_v2=lambda_.ApplicationLogLevel.INFO,
        )
        keys = {}
        for route in ROUTES:
            keys[route] = secretsmanager.Secret(
                self,
                f"{route.capitalize()}Key",
                secret_name=agent_key_secret(env_name, route),
                description=f"The agent key for the {route} route",
                generate_secret_string=secretsmanager.SecretStringGenerator(
                    password_length=KEY_LENGTH, exclude_punctuation=True
                ),
                removal_policy=cdk.RemovalPolicy.DESTROY,
            )
            keys[route].grant_read(function)
        secretsmanager.Secret.from_secret_name_v2(
            self, "AppDatabaseUrl", database_secret(env_name, APP)
        ).grant_read(function)
        url = function.add_function_url(auth_type=lambda_.FunctionUrlAuthType.NONE)
        cdk.CfnOutput(self, APP_URL_OUTPUT, value=url.url)
        client = AgentClient(self, "AgentClient", env_name=env_name)
        targets = LambdaTargets(
            self,
            "LambdaTargets",
            env_name=env_name,
            app=AppAt(url.url, keys[GATEWAY]),
            reserve_concurrency=reserve_concurrency,
        )
        AgentGateway(
            self,
            "AgentGateway",
            env_name=env_name,
            client=client,
            targets=targets,
        )
