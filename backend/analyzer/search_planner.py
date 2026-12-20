"""Agent 2 — LLM Intelligent Search Engine: structured query planning with deterministic fallback."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from typing import Optional

from pydantic import BaseModel, Field, field_validator

from backend.analyzer.llm_client import call_llm, llm_feature, resolve_llm_config
from backend.analyzer.llm_logger import track_llm_call
from backend.analyzer.model_json import parse_model_json

logger = logging.getLogger("jobnavigator.search_planner")

_PLAN_LOCK = threading.Lock()
_PLAN_CACHE: dict[str, tuple[float, "SearchPlan"]] = {}
_PLAN_TTL = 300.0
_MAX_VARIATIONS = 6


class SearchPlan(BaseModel):
    primary_role: str = Field(..., min_length=1, max_length=180)
    related_roles: list[str] = Field(default_factory=list, max_length=8)
    skills: list[str] = Field(default_factory=list, max_length=12)
    seniority: Optional[str] = Field(default=None, max_length=60)
    employment_type: list[str] = Field(default_factory=list, max_length=4)
    locations: list[str] = Field(default_factory=list, max_length=6)
    remote_preference: Optional[str] = Field(default=None, max_length=32)
    query_variations: list[str] = Field(default_factory=list, max_length=8)

    @field_validator("related_roles", "skills", "employment_type", "locations", "query_variations", mode="before")
    @classmethod
    def _clean_str_list(cls, v):
        if not isinstance(v, list):
            return []
        seen = set()
        out = []
        for item in v:
            s = str(item or "").strip()
            if s and s.lower() not in seen:
                seen.add(s.lower())
                out.append(s[:160])
        return out


# Deterministic synonym & abbreviation expansions when LLM is unavailable or times out.
_SYNONYMS: dict[str, list[str]] = {
    "machine learning": [
        "Machine Learning Engineer",
        "ML Engineer",
        "Applied Machine Learning Engineer",
        "AI Engineer",
        "Deep Learning Engineer",
        "NLP Engineer",
    ],
    "ml engineer": [
        "ML Engineer",
        "Machine Learning Engineer",
        "Applied ML Engineer",
        "AI Engineer",
        "MLOps Engineer",
    ],
    "deep learning": [
        "Deep Learning Engineer",
        "Machine Learning Engineer",
        "AI Engineer",
        "Computer Vision Engineer",
        "NLP Engineer",
    ],
    "data scientist": [
        "Data Scientist",
        "Applied Scientist",
        "Machine Learning Scientist",
        "Quantitative Analyst",
    ],
    "backend": [
        "Backend Engineer",
        "Software Engineer Backend",
        "Distributed Systems Engineer",
        "API Engineer",
    ],
    "frontend": [
        "Frontend Engineer",
        "React Developer",
        "UI Engineer",
        "Web Developer",
    ],
    "full stack": [
        "Full Stack Engineer",
        "Full Stack Developer",
        "Software Engineer",
    ],
    "devops": [
        "DevOps Engineer",
        "Site Reliability Engineer",
        "Platform Engineer",
        "Cloud Engineer",
    ],
    "product manager": [
        "Product Manager",
        "Technical Product Manager",
        "AI Product Manager",
    ],
}

_SENIORITY_RE = re.compile(
    r"\b(intern|internship|entry[- ]level|junior|associate|mid[- ]level|senior|staff|principal|lead|manager|director)\b",
    re.I,
)


def _deterministic_plan(query: str, user_context: Optional[dict] = None) -> SearchPlan:
    raw = " ".join(str(query or "").split()).strip()
    low = raw.lower()
    ctx = user_context or {}

    seniority = None
    sm = _SENIORITY_RE.search(raw)
    if sm:
        seniority = sm.group(1).lower()

    remote_pref = None
    if "remote" in low:
        remote_pref = "remote"
    elif "hybrid" in low:
        remote_pref = "hybrid"
    elif ctx.get("remote_only"):
        remote_pref = "remote"

    locations: list[str] = []
    if ctx.get("location"):
        locations.append(str(ctx["location"]).strip())

    related: list[str] = []
    for key, variants in _SYNONYMS.items():
        if key in low:
            for v in variants:
                if v.lower() != low and v not in related:
                    related.append(v)

    variations = [raw]
    for r in related:
        if len(variations) >= _MAX_VARIATIONS:
            break
        if r.lower() not in {q.lower() for q in variations}:
            variations.append(r)

    skills = [str(s).strip() for s in (ctx.get("skills") or [])[:8] if str(s).strip()]
    return SearchPlan(
        primary_role=raw,
        related_roles=related[:6],
        skills=skills,
        seniority=seniority,
        employment_type=[],
        locations=locations,
        remote_preference=remote_pref,
        query_variations=variations[:_MAX_VARIATIONS],
    )


def _cache_key(query: str, ctx: Optional[dict]) -> str:
    payload = json.dumps({"q": query.strip().lower(), "ctx": ctx or {}}, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


async def plan_job_search(
    query: str,
    user_context: Optional[dict] = None,
    *,
    use_cache: bool = True,
) -> SearchPlan:
    """Generate a validated SearchPlan using the configured LLM, with deterministic fallback."""
    clean = " ".join(str(query or "").split()).strip()
    if not clean:
        raise ValueError("Search query cannot be empty")

    ck = _cache_key(clean, user_context)
    now = time.monotonic()
    if use_cache:
        with _PLAN_LOCK:
            hit = _PLAN_CACHE.get(ck)
            if hit and (now - hit[0]) < _PLAN_TTL:
                return hit[1]

    ctx = user_context or {}
    system = (
        "You are a job-search query planner. Given a user's job search input and optional profile context, "
        "return ONLY a valid JSON object (no markdown) with keys:\n"
        "- primary_role (string)\n"
        "- related_roles (array of up to 6 closely related job titles/synonyms/abbreviations)\n"
        "- skills (array of up to 8 relevant technical/domain skills)\n"
        "- seniority (string or null, only if stated or strongly implied)\n"
        "- employment_type (array, e.g. ['fulltime'] or [])\n"
        "- locations (array of city/country strings if requested, else [])\n"
        "- remote_preference ('remote' | 'hybrid' | 'onsite' | null)\n"
        "- query_variations (array of 3 to 6 concise job-board search queries; MUST keep the original query first)\n"
        "Never invent companies, fake jobs, URLs, or unrelated categories."
    )
    prompt = json.dumps({"query": clean, "context": ctx}, ensure_ascii=False)

    plan: Optional[SearchPlan] = None
    try:
        config = resolve_llm_config("job_discovery")
        async with track_llm_call("job_discovery", config["provider"], config["model"]) as tracker:
            with llm_feature("job_discovery"):
                resp = await call_llm(prompt, system, max_tokens=450)
            tracker.record(resp)
        parsed = parse_model_json(resp.get("text", ""))
        if isinstance(parsed, dict):
            if not parsed.get("primary_role"):
                parsed["primary_role"] = clean
            raw_vars = parsed.get("query_variations") or []
            if clean.lower() not in {str(x).strip().lower() for x in raw_vars}:
                raw_vars = [clean] + list(raw_vars)
            parsed["query_variations"] = raw_vars[:_MAX_VARIATIONS]
            plan = SearchPlan.model_validate(parsed)
    except Exception as exc:
        logger.warning("LLM search planner fell back to deterministic plan for %r: %s", clean, exc)

    if plan is None:
        plan = _deterministic_plan(clean, user_context)
    elif not plan.query_variations:
        plan.query_variations = [clean]

    if use_cache:
        with _PLAN_LOCK:
            _PLAN_CACHE[ck] = (now, plan)
    return plan
