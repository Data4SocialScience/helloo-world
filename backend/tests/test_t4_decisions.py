"""Staff decisions outlive errors in readback."""

from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.content_admin import cards, detail
from app.errors import ApiError
from tests.t2_support import connect
from tests.test_t4_review_api import check_contract, client, expected, staff_app
from tests.test_t4_split import published_set, visible
from tests.test_t4_staff_guards import AUTH, services


def guard(vid):
    return dict(version_id=str(vid), state="published", hash="ab" * 32, revision=1)


@pytest.mark.parametrize("action", ["hold", "withdraw", "restrict"])
def test_F07_AC21_preflight_outage(action, capsys):
    svc, _ = services("publisher", "author", "clinical_reviewer")
    svc.staff_database = None
    suffix = (
        f"cards/{uuid4()}/transition" if action != "restrict" else f"sources/{uuid4()}/restrictions"
    )
    response = TestClient(staff_app(svc)).post(
        "/api/admin/" + suffix, headers=AUTH, json=dict(action=action, reason="private-fixture")
    )
    assert response.status_code == 503
    log = capsys.readouterr().err
    assert "rights_stop_unconfirmed" in log and "private-fixture" not in log


def test_F07_AC03_path_must_match_before_save(monkeypatch):
    db = MagicMock()
    monkeypatch.setattr(cards, "validate_fields", lambda f: None)
    with pytest.raises(ApiError):
        cards.save(db, {}, uuid4(), dict(expected=guard(uuid4()), fields={}))
    db.execute.assert_not_called()


def test_F07_AC08_replacement_requires_live_questions():
    vid = uuid4()
    db = MagicMock()
    db.execute.return_value.fetchone.return_value = None
    with pytest.raises(ApiError) as error:
        cards.transition(
            db,
            {},
            vid,
            dict(
                action="withdraw",
                expected=guard(vid),
                classification="error",
                reason="fixture",
                replacement_id=str(uuid4()),
            ),
            None,
        )
    assert error.value.body["issues"][0]["code"] == "replacement_unavailable"
    query = db.execute.call_args.args[0]
    assert "question_version" in query and "q.review_date" in query and "q.approval_state" in query


def test_F07_AC03_duplicate_condition_is_not_a_stale_draft():
    fields = dict(title="fixture", content_class=3, age_min_months=60, age_max_months=70)
    fields.update(
        {k: [] for k in (cards.ARRAYS + " claims conditions variants incompatible_cards").split()}
    )
    condition = dict(
        number=1,
        kind="applicability",
        fact_version_id=str(uuid4()),
        question_version_id=str(uuid4()),
        operator="eq",
        value=True,
        plain_words="fixture",
        exclusion=False,
    )
    fields["conditions"] = [condition, condition]
    with pytest.raises(ApiError) as error:
        cards.validate_fields(fields)
    assert error.value.body["issues"] == [
        dict(code="duplicate", pointer="/fields/conditions/1/number")
    ]


@pytest.mark.database
def test_F07_AC21_missing_metadata_and_committed_decisions(monkeypatch):
    with connect() as db:
        a, r, _, _, versions = published_set(db)
        author = client(db, a)
        reviewer = client(db, r)
        for kind in ("source", "situation"):
            check_contract(author.get("/api/admin/catalog?kind=" + kind), "CatalogPage")
        for vid, action, who in zip(
            versions[:2], ["hold", "withdraw"], [reviewer, author], strict=True
        ):
            path = "/api/admin/cards/" + str(vid)
            view = check_contract(who.get(path), "CardDetail")
            assert view["sources"] and view["situation"] and view["issues"]
            move = dict(action=action, reason="fixture", expected=expected(view))
            if action == "withdraw":
                move["classification"] = "error"
            with monkeypatch.context() as patch:
                patch.setattr(
                    detail, "detail", MagicMock(side_effect=ApiError("storage_unavailable"))
                )
                assert who.post(path + "/transition", json=move).status_code == 503
            assert visible(db, [vid]) == [False]
            current = check_contract(who.get(path), "CardDetail")
            assert (
                current["summary"]["held"]
                if action == "hold"
                else current["summary"]["state"] == "withdrawn"
            )
            refused = who.post(
                path + "/transition",
                json=dict(action="approve", expected=expected(current), review_date="2099-01-01"),
            )
            assert refused.status_code in (403, 422)
            if refused.status_code == 422:
                assert refused.json()["issues"][0]["code"] == "wrong_state"
        copy = dict(
            request_id=str(uuid4()),
            title="changed",
            content_class=3,
            age_min_months=60,
            age_max_months=191,
            placeholder=False,
            synthetic=False,
            copy_from=expected(author.get("/api/admin/cards/" + str(versions[2])).json()),
        )
        assert author.post("/api/admin/cards", json=copy).status_code == 422


@pytest.mark.parametrize("action,required", [("approve", "in_review"), ("publish", "approved")])
@pytest.mark.parametrize("reason", ["unresolved_hold", "rights_blocked"])
@pytest.mark.parametrize("eligible", [False, True])
def test_F07_AC21_hold_is_actionable_only_in_the_required_state(
    monkeypatch, action, required, reason, eligible
):
    db = MagicMock()
    vid = uuid4()
    summary = guard(vid)
    if eligible:
        summary["state"] = required
    blocks = [dict(action=action, code=reason, hold_id=str(uuid4()))]
    if eligible:
        blocks.insert(0, dict(action=action, code=reason))
    monkeypatch.setattr(
        cards, "detail", lambda *_: dict(summary=summary, actions=[], blocks=blocks)
    )
    move = dict(action=action, expected=summary)
    if action == "approve":
        move["review_date"] = "2099-01-01"
    with pytest.raises(ApiError) as refused:
        cards.transition(db, dict(roles=["clinical_reviewer", "publisher"]), vid, move, None)
    assert refused.value.status == 422
    assert refused.value.body["issues"] == [
        dict(code=reason if eligible else "wrong_state", pointer="/action")
    ]
    db.execute.assert_not_called()
