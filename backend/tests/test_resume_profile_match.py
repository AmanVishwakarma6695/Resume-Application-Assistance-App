"""Tests for deterministic resume profile extraction and job relevance matching."""
from backend.analyzer.resume_profile import (
    compile_profile_matchers,
    evaluate_job_match,
    load_resume_profile,
)
from backend.tests.r4_support import client, make_job  # noqa: F401


def test_resume_profile_filters_out_unrelated_companies(client, test_db):
    from backend.models.db import Resume

    res = Resume(
        name="Backend Python CV",
        is_base=True,
        json_data={
            "summary": "Backend Engineer specializing in Python microservices",
            "experience": [{"title": "Senior Backend Engineer", "company": "Acme"}],
            "skills": {"Languages": "Python, SQL", "Tools": "FastAPI, PostgreSQL"},
        },
    )
    test_db.add(res)
    test_db.commit()

    make_job(
        test_db,
        title="Backend Engineer",
        company="Razorpay",
        description="Build scalable APIs using Python, FastAPI, SQL, and PostgreSQL.",
    )
    make_job(
        test_db,
        title="Salon Manager",
        company="Bodycraft Salon",
        description="Manage front desk and retail store 500 ml shampoo sales.",
    )
    make_job(
        test_db,
        title="Sales Manager",
        company="Swiggy",
        description="Drive field sales targets for 500 ml beverage SKUs.",
    )

    profile = load_resume_profile(test_db)
    assert profile.is_populated
    assert "Backend Engineer" in profile.roles
    assert "Python" in profile.skills

    resp = client.get("/api/jobs?resume_match=true").json()
    companies = [j["company"] for j in resp["jobs"]]
    assert companies == ["Razorpay"]
    assert "Python" in resp["jobs"][0]["matched_skills"]


def test_evaluate_job_match_empty_profile_passes():
    from backend.analyzer.resume_profile import ResumeProfile

    empty = ResumeProfile()
    out = evaluate_job_match("Any Role", "Any Co", "", empty)
    assert out["matched"] is True


def test_adding_new_resume_replaces_sample_and_updates_jobs_feed(client, test_db):
    from backend.models.db import Resume, Search
    from backend.seed import MOCK_RESUME_JSON, SAMPLE_RESUME_NAME

    sample = Resume(name=SAMPLE_RESUME_NAME, is_base=True, json_data=MOCK_RESUME_JSON)
    kw_search = Search(name="Keyword Search", search_mode="keyword", search_term="Product manager", active=True)
    test_db.add_all([sample, kw_search])
    test_db.commit()

    make_job(
        test_db,
        title="Product Manager",
        company="Swiggy",
        description="Own product roadmap, OKRs, and PRDs.",
    )
    make_job(
        test_db,
        title="Go Systems Engineer",
        company="Razorpay",
        description="Build distributed Go microservices using Kubernetes and Kafka.",
    )

    before = [j["title"] for j in client.get("/api/jobs?resume_match=true").json()["jobs"]]
    assert before == ["Product Manager"]

    resp = client.post(
        "/api/resumes",
        json={
            "name": "Go Backend Resume",
            "is_base": True,
            "json_data": {
                "summary": "Systems Engineer specializing in Go distributed services",
                "experience": [{"title": "Go Systems Engineer", "company": "Acme"}],
                "skills": {"Languages": "Go, Kubernetes, Kafka"},
            },
        },
    )
    assert resp.status_code == 201

    after = [j["title"] for j in client.get("/api/jobs?resume_match=true").json()["jobs"]]
    assert after == ["Go Systems Engineer"]

    test_db.expire_all()
    updated_search = test_db.query(Search).filter(Search.id == kw_search.id).one()
    assert updated_search.search_term == "Systems Engineer"
    assert "Go Systems Engineer" in (updated_search.title_include_keywords or [])
