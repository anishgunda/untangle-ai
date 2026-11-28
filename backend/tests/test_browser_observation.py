from datetime import UTC, datetime, timedelta

import pytest

from untangle.browser_observation import ControlEvidence, FieldEvidence, classify, discover, fresh
from untangle.live_browser import action_signature, browser_command, clean, execute_cloud

ID = "84de6786-b773-45e1-918b-f4f78830e58d"


@pytest.mark.parametrize(("label", "role", "kind", "destination", "expected"), [
    ("Manage subscription", "link", "link", "/account/billing", "SAFE_NAVIGATION"),
    ("Cancellation options", "link", "link", "/account/cancellation-options", "SAFE_NAVIGATION"),
    ("Account menu", "button", "expand", "", "LOCAL_UI_INTERACTION"),
    ("Billing tab", "tab", "tab", "", "LOCAL_UI_INTERACTION"),
    ("Dismiss", "button", "dismiss", "", "LOCAL_UI_INTERACTION"),
    ("Cancel subscription", "button", "expand", "", "FINAL_CANCELLATION"),
    ("Accept offer", "button", "tab", "", "ACCOUNT_MUTATION"),
    ("Close sidebar", "button", "scoped_ui", "", "LOCAL_UI_INTERACTION"),
    ("Open profile menu", "button", "scoped_ui", "", "LOCAL_UI_INTERACTION"),
    ("Settings", "menuitem", "scoped_ui", "", "LOCAL_UI_INTERACTION"),
    ("Expand account dropdown", "button", "expand", "", "LOCAL_UI_INTERACTION"),
    ("Manage subscription", "button", "scoped_ui", "", "LOCAL_UI_INTERACTION"),
    ("Delete account", "menuitem", "scoped_ui", "", "ACCOUNT_MUTATION"),
    ("Update payment method", "button", "scoped_ui", "", "PAYMENT_MUTATION"),
    ("Turn off auto-renew", "button", "scoped_ui", "", "FINAL_CANCELLATION"),
    ("Continue", "button", "scoped_ui", "", "UNKNOWN"),
    ("Sign in", "link", "link", "/signin", "AUTHENTICATION"),
    ("Billing details", "button", "unknown", "", "UNKNOWN"),
    ("Manage subscription", "link", "link", "/cancel", "FINAL_CANCELLATION"),
    ("Manage subscription", "link", "link", "/account?cancel=true", "FINAL_CANCELLATION"),
])
def test_classifies_observed_controls(label, role, kind, destination, expected):
    control = ControlEvidence(id=ID + ":0", label=label, role=role, kind=kind, destination=destination)
    assert classify(control) == expected


def test_freshness_and_mutation_gate():
    control = ControlEvidence(id=ID + ":0", label="Cancel subscription", role="button", kind="unknown",
                              action_class="SAFE_NAVIGATION")
    context = {"at": datetime.now(UTC).isoformat(), "path": "hashed-path", "controls": [control.model_dump()]}
    run = {"pageContext": context}
    click = {"id": "call", "tool": "click_element", "element": control.id}
    assert browser_command(run, click) == (None, "blocked")
    highlight, error = browser_command(run, click | {"tool": "highlight_element"})
    assert not error and highlight["expectedPath"] == "hashed-path"
    context["at"] = (datetime.now(UTC) - timedelta(seconds=76)).isoformat()
    assert not fresh(context) and browser_command(run, click) == (None, "stale")


@pytest.mark.asyncio
async def test_repeated_action_pauses_before_another_browser_click(monkeypatch):
    from untangle import live_browser

    control = ControlEvidence(id=ID + ":0", label="Account menu", role="button", kind="expand")
    context = {"at": datetime.now(UTC).isoformat(), "path": "page", "fingerprint": "unchanged",
               "controls": [control.model_dump()]}
    run = {"pageContext": context, "pending": {"call": {"id": "call"}}}
    click = {"id": "call", "tool": "click_element", "element": control.id}
    signature = action_signature(run, click | {"control": control.model_dump()})
    context["history"] = [signature, signature]

    async def wait(_ctx, _task, _run, reason):
        return reason

    async def view(_ctx, task, _run):
        return task

    monkeypatch.setattr(live_browser, "mark_waiting", wait)
    monkeypatch.setattr(live_browser, "view", view)
    assert await execute_cloud(None, None, run, click, "fixture") == "NO_CANCELLATION_PATH_FOUND"


def test_discovery_retains_evidence_without_inventing_currency():
    visible = [
        FieldEvidence(label="Plan", value="Starter"),
        FieldEvidence(label="Billing amount", value="$12.99"),
        FieldEvidence(label="Next renewal date", value=clean("2027-01-15")),
        FieldEvidence(label="Cancellation terms", value=clean("token=fixture-secret")),
    ]
    summary = discover(visible, ID, origin="https://billing.example.com", offers=["50% offer for 3 months"])
    assert summary["fields"]["price"] == {
        "raw": "$12.99", "display": "12.99", "source_observation": ID, "evidence_status": "observed",
    }
    assert summary["fields"]["next_renewal"]["raw"] == "2027-01-15"
    assert "currency" not in summary["fields"] and "cancellation_terms" not in summary["fields"]
    assert summary["retention_offers"] == [{"raw": "50% offer for 3 months", "source_observation": ID}]

def test_prime_menu_and_final_action_are_classified_separately():
    from untangle.browser_observation import ControlEvidence, classify

    control = {"id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa:1", "role": "button"}
    menu = ControlEvidence(**control, label="Update, Cancel and More", kind="prime_menu")
    final = ControlEvidence(**control, label="End membership", kind="unknown")
    assert classify(menu) == "LOCAL_UI_INTERACTION"
    assert classify(final) == "FINAL_CANCELLATION"
