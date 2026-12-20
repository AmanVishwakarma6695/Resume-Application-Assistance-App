"""Unit and integration tests for LLM Search Planner, Normalizer, 4-stage Dedup, Discovery Orchestrator, and SearchSession APIs."""
import asyncio
import json
from unittest.mock import AsyncMock

import pytest


@pytest.mark.asyncio
async def test_search_planner_llm_and_deterministic_fallback(monkeypatch):
    from backend.analyzer import search_planner

    # 1. Valid LLM JSON response
    async def _ok_llm(*a, **k):
        return {
            "text": json.dumps({
                "primary_role": "Machine Learning Engineer",
                "related_roles": ["ML Engineer", "Applied ML Engineer", "AI Engineer"],
                "skills": ["Python", "PyTorch", "TensorFlow"],
                "seniority": None,
                "employment_type": ["fulltime"],
                "locations": ["Bengaluru"],
                "remote_preference": None,
                "query_variations": ["Machine Learning Engineer", "ML Engineer", "AI Engineer"],
            }),
            "usage": {"input_tokens": 10, "output_tokens": 20},
        }

    monkeypatch.setattr(search_planner, "call_llm", _ok_llm)
    plan = await search_planner.plan_job_search("Machine Learning Engineer", use_cache=False)
    assert plan.primary_role == "Machine Learning Engineer"
    assert "ML Engineer" in plan.related_roles
    assert plan.query_variations[0] == "Machine Learning Engineer"

    # 2. LLM failure -> deterministic fallback
    async def _boom(*a, **k):
        raise RuntimeError("LLM offline")

    monkeypatch.setattr(search_planner, "call_llm", _boom)
    fb = await search_planner.plan_job_search("Machine Learning Engineer", use_cache=False)
    assert fb.primary_role == "Machine Learning Engineer"
    assert len(fb.query_variations) >= 2
    assert "ML Engineer" in fb.query_variations


def test_normalizer_and_four_stage_dedup():
    from backend.scraper._shared.normalizer import deduplicate_jobs, normalize_raw_job

    raw = [
        {"title": "Machine Learning Engineer", "company": "Acme Inc.", "location": "Remote", "url": "https://a.com/jobs/1", "source": "himalayas", "source_job_id": "h1"},
        # Stage 1 dup (same source + source_job_id)
        {"title": "Machine Learning Engineer", "company": "Acme Inc.", "location": "Remote", "url": "https://a.com/jobs/1-dup", "source": "himalayas", "source_job_id": "h1"},
        # Stage 2 dup (same URL)
        {"title": "Machine Learning Engineer", "company": "Acme Inc.", "location": "Remote", "url": "https://a.com/jobs/1", "source": "freehire"},
        # Stage 3 dup (normalized company + title + location)
        {"title": "Machine Learning Engineer", "company": "Acme", "location": "Remote", "url": "https://b.com/apply/99", "source": "indeed", "description": "Full ML role description"},
        # Stage 4 dup (fuzzy title >= 0.90 at same company)
        {"title": "Machine Learning Engineeer", "company": "Acme", "location": "Remote", "url": "https://c.com/99", "source": "linkedin"},
        # Distinct role at same company -> MUST NOT be merged
        {"title": "Data Engineer", "company": "Acme", "location": "Remote", "url": "https://a.com/jobs/2", "source": "himalayas", "source_job_id": "h2"},
    ]

    norm = [n for r in raw if (n := normalize_raw_job(r)) is not None]
    assert len(norm) == 6
    unique, dups = deduplicate_jobs(norm)
    assert dups == 4
    assert len(unique) == 2
    assert unique[0].description == "Full ML role description"
    assert len(unique[0].alternate_urls) >= 2


def test_explain_job_match():
    from backend.analyzer.resume_profile import ResumeProfile, explain_job_match

    profile = ResumeProfile(
        roles=["Machine Learning Engineer"],
        skills=["Python", "PyTorch", "Kubernetes"],
        tracked_companies=set(),
        search_query="Machine Learning Engineer",
    )
    info = explain_job_match(
        profile,
        "Machine Learning Engineer",
        "OpenAI",
        "Looking for Python and PyTorch experience.",
    )
    assert info["matched"] is True
    assert info["score"] > 50
    assert "Python" in info["matched_skills"]
    assert "Kubernetes" in info["missing_skills"]


@pytest.mark.asyncio
async def test_orchestrator_partial_failure_and_persistence(test_db, monkeypatch):
    from backend.models.db import SearchSession
    from backend.scraper import discovery_engine

    sess = SearchSession(original_query="ML Engineer", status="PENDING")
    test_db.add(sess)
    test_db.commit()

    async def _ok_himalayas(*a, **k):
        return ([
            {"title": "ML Engineer", "company": "Beta", "url": "https://beta.example/jobs/1", "location": "Remote", "source": "himalayas"},
            {"title": "Applied ML Engineer", "company": "Gamma", "url": "https://gamma.example/jobs/2", "location": "Remote", "source": "himalayas"},
        ], 2)

    async def _fail_freehire(*a, **k):
        raise TimeoutError("freehire timed out")

    monkeypatch.setattr(discovery_engine, "_fetch_himalayas", _ok_himalayas)
    monkeypatch.setattr(discovery_engine, "_fetch_freehire", _fail_freehire)
    monkeypatch.setattr(discovery_engine, "_fetch_trulyremote", AsyncMock(return_value=([], 1)))
    monkeypatch.setattr(discovery_engine, "_fetch_jobspy", AsyncMock(return_value=([], 1)))
    monkeypatch.setattr(discovery_engine, "_match_tracked_company_jobs", lambda db, q: ([], 1))

    from backend.analyzer.search_planner import SearchPlan
    plan = SearchPlan(primary_role="ML Engineer", query_variations=["ML Engineer", "Machine Learning Engineer"])

    orch = discovery_engine.JobSearchOrchestrator()
    res = await orch.run_session(
        str(sess.id),
        sess.account_id,
        "ML Engineer",
        sources=["himalayas", "freehire"],
        precomputed_plan=plan,
    )
    assert res["status"] == "PARTIAL"
    assert res["total_stored"] == 2
    assert res["failed_connector_count"] == 1


def test_search_session_endpoints_and_cancel(api_client, test_db, monkeypatch):
    from backend.models.db import Setting
    from backend.analyzer import search_planner
    from backend.scraper import discovery_engine

    test_db.add(Setting(key="dashboard_api_key", value=""))
    test_db.commit()

    monkeypatch.setattr(
        search_planner,
        "plan_job_search",
        AsyncMock(return_value=search_planner.SearchPlan(primary_role="ML Engineer", query_variations=["ML Engineer"])),
    )
    monkeypatch.setattr(
        discovery_engine.JobSearchOrchestrator,
        "run_session",
        AsyncMock(return_value={"status": "COMPLETED", "total_stored": 0}),
    )

    resp = api_client.post("/api/jobs/search", json={"query": "ML Engineer"})
    assert resp.status_code == 202
    sid = resp.json()["search_id"]

    st = api_client.get(f"/api/jobs/search/{sid}")
    assert st.status_code == 200
    assert st.json()["original_query"] == "ML Engineer"

    cancel = api_client.post(f"/api/jobs/search/{sid}/cancel")
    assert cancel.status_code == 200
    assert cancel.json()["cancelled"] is True
