"""``insureco-account``: what the AWS account needs once, whatever the env.

Transaction Search turns on span indexing for X-Ray and a monthly budget
watches everything tagged ``project=insureco``.
"""

import json

import aws_cdk as cdk
from aws_cdk import aws_budgets as budgets
from aws_cdk import aws_logs as logs
from aws_cdk import aws_xray as xray
from constructs import Construct

from insureco.names import PROJECT

BUDGET_USD = 20
TAG_KEY = "project"
SPAN_LOG_GROUPS = ("aws/spans", "/aws/application-signals/data")


class InsurecoAccount(cdk.Stack):
    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        budget_email: str,
        transaction_search: bool = True,
        **kwargs,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        self._add_transaction_search(transaction_search)
        self._add_budget(budget_email)

    def _add_transaction_search(self, include: bool) -> None:
        # X-Ray must be allowed to write spans to CloudWatch Logs; the console
        # adds this policy when it turns the feature on, the API does not.
        def arn(service: str, rest: str) -> str:
            return f"arn:{self.partition}:{service}:{self.region}:{self.account}:{rest}"

        policy = logs.CfnResourcePolicy(
            self,
            "XRaySpansPolicy",
            policy_name="insureco-xray-spans",
            policy_document=json.dumps(
                {
                    "Version": "2012-10-17",
                    "Statement": [
                        {
                            "Sid": "XRayWritesSpans",
                            "Effect": "Allow",
                            "Principal": {"Service": "xray.amazonaws.com"},
                            "Action": "logs:PutLogEvents",
                            "Resource": [
                                arn("logs", f"log-group:{name}:*")
                                for name in SPAN_LOG_GROUPS
                            ],
                            "Condition": {
                                "ArnLike": {"aws:SourceArn": arn("xray", "*")},
                                "StringEquals": {"aws:SourceAccount": self.account},
                            },
                        }
                    ],
                }
            ),
        )
        if not include:
            return  # `-c transactionSearch=skip`: it's on already and gets imported
        search = xray.CfnTransactionSearchConfig(
            self, "TransactionSearch", indexing_percentage=100
        )
        search.node.add_dependency(policy)
        # One per account: removing this stack must not switch it off.
        search.apply_removal_policy(cdk.RemovalPolicy.RETAIN)

    def _add_budget(self, email: str) -> None:
        subscriber = budgets.CfnBudget.SubscriberProperty(
            subscription_type="EMAIL", address=email
        )

        def notification(
            notification_type: str, threshold: int
        ) -> budgets.CfnBudget.NotificationWithSubscribersProperty:
            return budgets.CfnBudget.NotificationWithSubscribersProperty(
                notification=budgets.CfnBudget.NotificationProperty(
                    comparison_operator="GREATER_THAN",
                    notification_type=notification_type,
                    threshold=threshold,
                    threshold_type="PERCENTAGE",
                ),
                subscribers=[subscriber],
            )

        budgets.CfnBudget(
            self,
            "MonthlyBudget",
            budget=budgets.CfnBudget.BudgetDataProperty(
                budget_name="insureco-monthly",
                budget_type="COST",
                time_unit="MONTHLY",
                budget_limit=budgets.CfnBudget.SpendProperty(
                    amount=BUDGET_USD, unit="USD"
                ),
                cost_filters={"TagKeyValue": [f"user:{TAG_KEY}${PROJECT}"]},
            ),
            notifications_with_subscribers=[
                notification("ACTUAL", 80),
                notification("FORECASTED", 100),
            ],
        )
