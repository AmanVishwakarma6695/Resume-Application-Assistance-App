"""Tests for POST /api/companies/lookup and auto_discover on POST /api/companies."""
import json


def _seed_first_run(db):
    from backend.models.db import Resume, Setting
    resume = Resume(name="PM Base", is_base=True, json_data={})
    db.add(resume)
    db.flush()
    db.add(Setting(key="dashboard_api_key", value=""))
    db.add(Setting(key="default_resume_id", value=str(resume.id)))
    db.commit()


def test_lookup_company_returns_ai_and_ats_details(api_client, test_db, monkeypatch):
    _seed_first_run(test_db)

    async def _fake_llm(prompt, system, max_tokens=500):
        return {
            "text": json.dumps({
                "name": "Razorpay",
                "aliases": ["Razorpay India"],
                "tier": 1,
                "candidate_urls": ["https://boards.greenhouse.io/razorpay"],
            })
        }

    async def _fake_probe(query):
        return [("https://boards.greenhouse.io/razorpay", True, "Greenhouse API")]

    async def _fake_verify(url):
        return (url, True, "Greenhouse API")

    import backend.analyzer.llm_client as llm_mod
    import backend.api.routes_companies as rc
    monkeypatch.setattr(llm_mod, "call_llm", _fake_llm)
    monkeypatch.setattr(rc, "_probe_ats_boards", _fake_probe)
    monkeypatch.setattr(rc, "_verify_candidate_url", _fake_verify)

    resp = api_client.post("/api/companies/lookup", json={"name": "Razorpay"})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["name"] == "Razorpay"
    assert data["aliases"] == ["Razorpay India"]
    assert data["tier"] == 1
    assert data["scrape_url"] == "https://boards.greenhouse.io/razorpay"
    assert data["detected_ats"] == "Greenhouse API"
    assert data["verified"] is True
    assert len(data["selected_resume_ids"]) == 1


def test_lookup_company_works_when_llm_unavailable(api_client, test_db, monkeypatch):
    _seed_first_run(test_db)

    import backend.analyzer.llm_client as llm_mod
    import backend.api.routes_companies as rc

    async def _broken_llm(prompt, system, max_tokens=500):
        raise llm_mod.NonRetryableLLMError("No Gemini API key configured")

    async def _empty_probe(query):
        return []

    monkeypatch.setattr(llm_mod, "call_llm", _broken_llm)
    monkeypatch.setattr(rc, "_probe_ats_boards", _empty_probe)

    resp = api_client.post("/api/companies/lookup", json={"name": "Swiggy"})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["name"] == "Swiggy"
    assert data["scrape_url"] == "https://www.swiggy.com/careers"
    assert data["verified"] is False


def test_create_company_auto_discover_populates_details(api_client, test_db, monkeypatch):
    _seed_first_run(test_db)

    async def _fake_llm(prompt, system, max_tokens=500):
        return {
            "text": json.dumps({
                "name": "Zerodha",
                "aliases": ["Zerodha Broking"],
                "tier": 1,
                "candidate_urls": ["https://zerodha.com/careers"],
            })
        }

    async def _fake_probe(query):
        return [("https://boards.greenhouse.io/zerodha", True, "Greenhouse API")]

    async def _fake_verify(url):
        return (url, True, "Generic (Playwright)")

    import backend.analyzer.llm_client as llm_mod
    import backend.api.routes_companies as rc
    monkeypatch.setattr(llm_mod, "call_llm", _fake_llm)
    monkeypatch.setattr(rc, "_probe_ats_boards", _fake_probe)
    monkeypatch.setattr(rc, "_verify_candidate_url", _fake_verify)

    resp = api_client.post("/api/companies", json={
        "name": "Zerodha",
        "auto_discover": True,
    })
    assert resp.status_code in (200, 201), resp.text
    data = resp.json()
    assert data["name"] == "Zerodha"
    assert data["aliases"] == ["Zerodha Broking"]
    assert data["tier"] == 1
    assert data["scrape_urls"] == ["https://boards.greenhouse.io/zerodha"]
    assert len(data["selected_resume_ids"]) == 1


def test_create_company_without_auto_discover_keeps_empty_urls(api_client, test_db):
    _seed_first_run(test_db)
    resp = api_client.post("/api/companies", json={
        "name": "PlainCo",
        "scrape_urls": [],
    })
    assert resp.status_code in (200, 201), resp.text
    assert resp.json()["scrape_urls"] == []
