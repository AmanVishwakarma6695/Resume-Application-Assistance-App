"""Tests for PDF resume import without requiring a configured LLM API key."""
from unittest.mock import patch

from backend.analyzer.pdf_resume_parser import parse_resume_text_fallback
from backend.tests.r4_support import client  # noqa: F401


SAMPLE_TEXT = """
Vipul Bhamare
Pune, India | vipul@example.com | +91 9876543210 | linkedin.com/in/vipulbhamare | github.com/vipul

Summary
Software engineer with experience in Python, React, and PostgreSQL web applications.

Technical Skills
Languages: Python, JavaScript, SQL
Frameworks: FastAPI, React

Experience
Software Engineer | TechCorp India | Jan 2024 - Present
- Built REST APIs with FastAPI and PostgreSQL
- Improved search accuracy by 35%

Projects
JobNavigator | Python, React, Playwright
- Automated job scraping and resume matching

Education
B.Tech Computer Science - Pune University
"""


def test_parse_resume_text_fallback_extracts_sections():
    data = parse_resume_text_fallback(SAMPLE_TEXT)
    assert data["header"]["name"] == "Vipul Bhamare"
    assert any("vipul@example.com" in i["text"] for i in data["header"]["contact_items"])
    assert "Python" in data["skills"]["Languages"]
    assert len(data["experience"]) == 1
    assert data["experience"][0]["company"] == "TechCorp India"
    assert len(data["projects"]) == 1
    assert len(data["education"]) == 1


def test_persona_import_pdf_succeeds_without_api_key(client, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    class _FakePage:
        def extract_text(self):
            return SAMPLE_TEXT

    class _FakePdf:
        pages = [_FakePage()]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    with patch("pdfplumber.open", return_value=_FakePdf()):
        resp = client.post(
            "/api/persona/import",
            files={"file": ("Vipul_Bhamare_Resume.pdf", b"%PDF-1.4\n%fake", "application/pdf")},
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["persona"]["contact"]["first_name"] == "Vipul"
    assert body["persona"]["resume_content"]["skills"]["Languages"] == "Python, JavaScript, SQL"
