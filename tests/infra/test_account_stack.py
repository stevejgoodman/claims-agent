import aws_cdk as cdk
from account_stack import InsurecoAccount
from aws_cdk.assertions import Template

EMAIL = "me@example.com"


def template() -> Template:
    app = cdk.App()
    stack = InsurecoAccount(
        app,
        "InsurecoAccount",
        budget_email=EMAIL,
        env=cdk.Environment(account="111111111111", region="us-east-1"),
    )
    return Template.from_stack(stack)


def test_transaction_search_is_on_after_its_log_policy():
    t = template()

    t.resource_count_is("AWS::XRay::TransactionSearchConfig", 1)
    t.has_resource(
        "AWS::XRay::TransactionSearchConfig", {"DependsOn": ["XRaySpansPolicy"]}
    )
    t.resource_count_is("AWS::Logs::ResourcePolicy", 1)


def test_the_budget_is_twenty_dollars_a_month_for_our_tag():
    budgets = template().find_resources("AWS::Budgets::Budget")

    assert len(budgets) == 1
    props = next(iter(budgets.values()))["Properties"]
    data = props["Budget"]
    assert data["BudgetType"] == "COST"
    assert data["TimeUnit"] == "MONTHLY"
    assert data["BudgetLimit"] == {"Amount": 20, "Unit": "USD"}
    assert data["CostFilters"] == {"TagKeyValue": ["user:project$insureco"]}
    notes = {
        (n["Notification"]["NotificationType"], n["Notification"]["Threshold"])
        for n in props["NotificationsWithSubscribers"]
    }
    assert notes == {("ACTUAL", 80), ("FORECASTED", 100)}
    for n in props["NotificationsWithSubscribers"]:
        assert n["Subscribers"] == [{"SubscriptionType": "EMAIL", "Address": EMAIL}]


def test_the_stack_is_tagged_and_not_protected():
    app = cdk.App()
    stack = InsurecoAccount(
        app,
        "InsurecoAccount",
        budget_email=EMAIL,
        env=cdk.Environment(account="111111111111", region="us-east-1"),
    )
    cdk.Tags.of(app).add("project", "insureco")
    cdk.Tags.of(app).add("env", "dev")

    artifact = app.synth().get_stack_by_name(stack.stack_name)

    assert artifact.tags == {"project": "insureco", "env": "dev"}
    assert not stack.termination_protection


def test_transaction_search_can_be_left_out_for_importing_it_later():
    stack = InsurecoAccount(
        cdk.App(),
        "InsurecoAccount",
        budget_email=EMAIL,
        transaction_search=False,
        env=cdk.Environment(account="111111111111", region="us-east-1"),
    )

    t = Template.from_stack(stack)

    t.resource_count_is("AWS::XRay::TransactionSearchConfig", 0)
    t.resource_count_is("AWS::Budgets::Budget", 1)


def test_the_stack_keeps_transaction_search_when_it_is_removed():
    t = template()

    t.has_resource("AWS::XRay::TransactionSearchConfig", {"DeletionPolicy": "Retain"})
