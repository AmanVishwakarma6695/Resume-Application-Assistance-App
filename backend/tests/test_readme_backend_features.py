"""Tests for all 11 backend-implemented README features."""
import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest


def test_creative_boards_registry_and_selected_boards():
    from backend.scraper.sources import creative
    from backend.models.db import Search

    assert set(creative.CREATIVE_BOARDS) == {
        "behance", "dribbble", "artstation", "wana_create", "hollylist", "work_with_indies"
    }
    s = Search(name="Design", search_term="illustrator", sources=["behance", "dribbble"])
    selected = creative._selected_boards(s)
    assert set(selected.keys()) == {"behance", "dribbble"}


@pytest.mark.asyncio
async def test_gmail_oauth_url_and_status(api_client, test_db, monkeypatch):
    from backend.email_monitor import gmail_client
    from backend.models.db import Setting

    test_db.add(Setting(key="dashboard_api_key", value=""))
    test_db.commit()

    monkeypatch.setattr(gmail_client, "GMAIL_CLIENT_ID", "cid-123")
    monkeypatch.setattr(gmail_client, "GMAIL_CLIENT_SECRET", "sec-456")

    st = api_client.get("/api/gmail/status")
    assert st.status_code == 200
    assert st.json()["configured"] is True

    auth = api_client.get("/api/gmail/auth-url")
    assert auth.status_code == 200
    assert "accounts.google.com" in auth.json()["url"]
    assert "cid-123" in auth.json()["url"]


@pytest.mark.asyncio
async def test_telegram_link_code_and_callback(test_db, monkeypatch):
    from backend.models.db import Application, Job, Setting
    from backend.notifier import telegram

    test_db.add(Setting(key="dashboard_api_key", value=""))
    job = Job(external_id="ext-1", title="Staff Designer", company="Acme", url="https://example.com/1", source="test", status="new")
    test_db.add(job)
    test_db.commit()

    code = telegram.create_link_code("owner-id")
    assert code

    monkeypatch.setattr(telegram, "_send_message", AsyncMock(return_value=True))
    res = await telegram.handle_callback({"id": "cb1", "data": f"applied:{job.id}"}, db=test_db)
    assert res["ok"] is True
    test_db.refresh(job)
    assert job.status == "applied"
    assert test_db.query(Application).filter(Application.job_id == job.id).count() == 1


def test_tracer_redirect_and_stats(api_client, test_db):
    from backend.models.db import Resume, Setting, TracerLink

    test_db.add(Setting(key="dashboard_api_key", value=""))
    r = Resume(name="Base", is_base=True, json_data={})
    test_db.add(r)
    test_db.flush()
    link = TracerLink(
        token="abc123xyz0",
        resume_id=r.id,
        destination_url="https://example.com/portfolio",
        source_label="Portfolio",
        is_active=True,
    )
    test_db.add(link)
    test_db.commit()

    resp = api_client.get("/cv/abc123xyz0", follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["location"] == "https://example.com/portfolio"

    stats = api_client.get(f"/api/resumes/{r.id}/tracer-stats")
    assert stats.status_code == 200
    assert stats.json()["total_clicks"] == 1


def test_db_backup_non_postgres_and_list(api_client, test_db, tmp_path):
    from backend.db_backup import list_backups, run_pg_dump
    from backend.models.db import Setting

    test_db.add(Setting(key="dashboard_api_key", value=""))
    test_db.commit()

    res = run_pg_dump(backup_dir=str(tmp_path), db_url="sqlite:///:memory:")
    assert res["status"] == "skipped_non_postgres"
    assert list_backups(backup_dir=str(tmp_path)) == []

    resp = api_client.get("/api/db/backups")
    assert resp.status_code == 200
    assert "backups" in resp.json()


def test_telemetry_preview_and_env_disable(api_client, test_db, monkeypatch):
    from backend.models.db import Setting

    test_db.add(Setting(key="dashboard_api_key", value=""))
    test_db.commit()

    monkeypatch.setenv("JN_TELEMETRY", "off")
    resp = api_client.get("/api/telemetry/preview")
    assert resp.status_code == 200
    data = resp.json()
    assert data["disabled_by_env"] is True
    assert "metrics" in data["payload"]


def test_stats_funnel_and_sankey_and_scheduler_presets(api_client, test_db):
    from backend.models.db import Setting

    test_db.add(Setting(key="dashboard_api_key", value=""))
    test_db.commit()

    funnel = api_client.get("/api/stats/funnel")
    assert funnel.status_code == 200
    assert len(funnel.json()["stages"]) == 6

    sankey = api_client.get("/api/stats/sankey")
    assert sankey.status_code == 200
    assert "nodes" in sankey.json() and "links" in sankey.json()

    presets = api_client.get("/api/scheduler/presets")
    assert presets.status_code == 200
    assert any(p["id"] == "daily_4am" for p in presets.json()["presets"])


def test_llm_runners_and_efforts(api_client, test_db):
    from backend.models.db import Setting

    test_db.add(Setting(key="dashboard_api_key", value=""))
    test_db.commit()

    efforts = api_client.get("/api/llm/efforts")
    assert efforts.status_code == 200
    assert "claude_api" in efforts.json()["efforts"]

    runners = api_client.get("/api/llm/runners")
    assert runners.status_code == 200
    ids = {r["id"] for r in runners.json()["runners"]}
    assert ids == {"claude_code", "codex_cli", "antigravity_cli"}


@pytest.mark.asyncio
async def test_h1b_myvisajobs_and_refresh_all(test_db, monkeypatch):
    from backend.analyzer import h1b_checker
    from backend.models.db import Company

    c = Company(name="Stripe", scrape_urls=["https://stripe.com/jobs"], active=True)
    test_db.add(c)
    test_db.commit()

    from backend.scraper._shared import url_safety
    fake_resp = MagicMock(status_code=200, text="<table><tr><td>Stripe</td><td>SWE</td><td>$180,000</td></tr></table>")
    monkeypatch.setattr(url_safety, "safe_get", AsyncMock(return_value=fake_resp))

    parsed = await h1b_checker._fetch_myvisajobs("Stripe")
    assert parsed["lca_count"] == 1
    assert parsed["median_salary"] == 180000

    monkeypatch.setattr(h1b_checker, "resolve_company_h1b", AsyncMock(return_value={"lca_count": 1}))
    refreshed = await h1b_checker.refresh_all_h1b(db=test_db)
    assert refreshed["status"] == "ok"
    assert refreshed["refreshed"] == 1
