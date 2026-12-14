"""Truthful verification obstacles are not confirmed answers to a business request."""

from copy import deepcopy

import pytest
from pydantic import ValidationError

from dots_phone.post_call_review import review_input, reviewed_conclusion
from dots_phone.service import Refused, digest


def frozen_review(text, *, outcome="unresolved", questions=None):
    report = {
        "outcome": outcome,
        "evidence": [{"criterion_id": "balance", "text": text, "quote": text}],
        "unresolved_questions": questions or [],
    }
    call = {
        "revision": 1,
        "brief_hash": "synthetic-approved-scope",
        "brief": {
            "purpose": "Obtain the current available rewards balance.",
            "completion_criteria": [
                {
                    "id": "balance",
                    "description": "Current available points balance",
                    "required": True,
                }
            ],
        },
        "final_report_review": {
            "revision": 1,
            "brief_hash": "synthetic-approved-scope",
            "report": report,
            "report_sha256": digest(report),
            "entries": [{"role": "user", "text": text}],
        },
    }
    context = review_input(call)
    verdict = {
        "claim_index": 0,
        "status": "supported",
        "claim_scope": "business_fact",
        "criterion_met": False,
        "evidence_id": context["recipient_evidence"][0]["id"],
        "reason": "The recipient statement is authentic but does not supply the requested balance.",
    }
    return call, verdict


@pytest.mark.parametrize("scope", ["procedural_obstacle", "unrelated"])
def test_supported_nonanswer_is_kept_as_uncertainty_instead_of_a_confirmed_fact(scope):
    call, verdict = frozen_review(
        "Verification requires an account reference that is unavailable.",
        questions=["What is the current available balance?"],
    )
    verdict["claim_scope"] = scope
    original = deepcopy(call)
    conclusion = reviewed_conclusion(call, {"verdicts": [verdict]})
    assert conclusion.outcome == "unresolved"
    assert conclusion.confirmed_facts == []
    assert "What is the current available balance?" in conclusion.unresolved_questions
    assert any("does not supply" in value for value in conclusion.unresolved_questions)
    assert call == original


@pytest.mark.parametrize("scope", ["procedural_obstacle", "unrelated"])
def test_nonbusiness_claim_cannot_satisfy_a_completion_criterion(scope):
    call, verdict = frozen_review("Verification cannot proceed.", outcome="completed")
    verdict.update(claim_scope=scope, criterion_met=True)
    with pytest.raises(Refused, match="nonbusiness claim cannot satisfy"):
        reviewed_conclusion(call, {"verdicts": [verdict]})


def test_review_requires_explicit_claim_scope_instead_of_defaulting_to_business_fact():
    call, verdict = frozen_review("The available balance is 184 points.")
    del verdict["claim_scope"]
    with pytest.raises(ValidationError, match="claim_scope"):
        reviewed_conclusion(call, {"verdicts": [verdict]})


@pytest.mark.parametrize(
    ("text", "outcome", "met", "questions"),
    [
        ("The current available balance is 184 points.", "completed", True, []),
        (
            "There are 184 pending points.",
            "unresolved",
            False,
            ["Current available balance unknown."],
        ),
        ("The recipient declined the balance request.", "declined", False, []),
    ],
)
def test_requested_complete_partial_and_declined_business_facts_remain_reportable(
    text, outcome, met, questions
):
    call, verdict = frozen_review(text, outcome=outcome, questions=questions)
    verdict["criterion_met"] = met
    conclusion = reviewed_conclusion(call, {"verdicts": [verdict]})
    assert conclusion.outcome == outcome
    assert len(conclusion.confirmed_facts) == 1
    assert conclusion.confirmed_facts[0].text == text
    assert conclusion.confirmed_facts[0].quote == text
