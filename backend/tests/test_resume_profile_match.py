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
