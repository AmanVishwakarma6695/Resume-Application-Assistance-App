"""Tests for POST /api/resumes/from-persona."""


def _seed_persona(db, *, contact=None, resume_content=None):
    from backend.accounts.owned import get_persona
    from backend.models.db import Setting

    db.add(Setting(key="dashboard_api_key", value=""))
    p = get_persona(db)
    p.contact = contact or {}
    p.resume_content = resume_content or {}
    db.commit()


def test_create_resume_from_persona_uses_content_and_contact_fallback(api_client, test_db):
    _seed_persona(
        test_db,
        contact={
            "first_name": "Aryan",
            "last_name": "Sharma",
            "email": "aryan@example.com",
            "city": "Bengaluru",
            "country": "India",
        },
        resume_content={
            "summary": "Backend engineer building distributed systems.",
            "experience": [{"company": "Acme", "title": "SWE", "date": "2023-Present", "bullets": ["Built APIs"]}],
            "skills": {"Languages": ["Python", "Go"]},
        },
    )

    resp = api_client.post("/api/resumes/from-persona", json={})
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["is_base"] is True
    assert data["name"] == "Aryan Sharma \u2014 Persona"
    assert data["json_data"]["header"]["name"] == "Aryan Sharma"
    assert any(item["text"] == "aryan@example.com" for item in data["json_data"]["header"]["contact_items"])
    assert data["json_data"]["summary"] == "Backend engineer building distributed systems."
    assert len(data["json_data"]["experience"]) == 1

    # Second call deduplicates the name cleanly.
    resp2 = api_client.post("/api/resumes/from-persona", json={})
    assert resp2.status_code == 201
    assert resp2.json()["name"] == "Aryan Sharma \u2014 Persona (2)"


def test_create_resume_from_empty_persona_returns_400(api_client, test_db):
    _seed_persona(test_db, contact={}, resume_content={})
    resp = api_client.post("/api/resumes/from-persona", json={})
    assert resp.status_code == 400
