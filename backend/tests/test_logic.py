from datetime import date

import pytest

from untangle.agent import transition
from untangle.analytics import totals
from untangle.records import next_due
from untangle.schemas import SubscriptionInput


@pytest.mark.parametrize(("cycle", "annual"), [("weekly", 520), ("monthly", 120), ("quarterly", 40), ("yearly", 10)])
def test_integer_minor_units_and_currency_scope(cycle, annual):
    plan = {"amountMinor": 1000, "billingCycle": cycle, "category": "Entertainment", "currency": "GBP", "status": "active"}
    rows = [plan, {**plan, "currency": "USD"}, {**plan, "status": "cancelled"}]
    assert totals(rows, "GBP") == {"currency": "GBP", "activeCount": 1, "yearly": annual, "monthly": annual / 12, "potential": 0}


def test_month_end_is_anchored_to_original_billing_date():
    record = {"nextBillingDate": date(2024, 1, 31), "autoRenew": True, "billingCycle": "monthly"}
    assert next_due(record, date(2024, 3, 1)) == date(2024, 3, 31)


def test_login_pause_and_approval_gates():
    task = {"status": "starting", "stage": "account", "scenario": "login", "pausedFrom": None}
    assert transition(task, "approve") is None
    paused = transition(task, "pause")
    assert paused.status == "paused"
    assert transition({**task, "status": "paused", "pausedFrom": paused.paused_from}, "resume").status == "starting"
    sign_in = transition(task, "tick")
    assert sign_in.status == "waiting_for_login"
    task.update(status=sign_in.status, stage=sign_in.stage)
    assert transition(task, "tick") is None
    assert transition(task, "login").status == "running"
    task["status"] = "waiting_for_approval"
    assert transition(task, "tick") is None
    assert transition(task, "approve").status == "verifying"


def test_confusing_flow_and_provider_error():
    task = {"status": "running", "stage": "membership", "scenario": "confusing", "pausedFrom": None}
    assert transition(task, "tick").stage == "help"
    assert transition({**task, "stage": "help"}, "tick").status == "waiting_for_approval"
    assert transition({**task, "scenario": "error"}, "tick").status == "failed"


def test_credential_urls_are_rejected():
    with pytest.raises(ValueError):
        SubscriptionInput.safe_website("https://test:password@provider.example/path")
