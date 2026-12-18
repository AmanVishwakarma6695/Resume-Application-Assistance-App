"""LLM-assisted job discovery using grounded query expansion plus JobSpy."""
import copy
import json
import logging
import re

from backend.analyzer.llm_client import call_llm, llm_feature, resolve_llm_config
from backend.analyzer.llm_logger import track_llm_call

logger = logging.getLogger("jobnavigator.llm_assisted")
MAX_VARIANTS = 3


def _queries(text: str, raw: str) -> list[str]:
    try:
        match = re.search(r"\[[\s\S]*\]", raw or "")
        data = json.loads(match.group(0)) if match else []
        values = data if isinstance(data, list) else data.get("queries", [])
    except (ValueError, TypeError, AttributeError):
        values = []
    out = []
    for value in values:
        query = str(value).strip()
        if query and query.lower() not in {item.lower() for item in out}:
            out.append(query[:180])
    return (out or [text.strip()])[:MAX_VARIANTS]


async def _expand(search) -> list[str]:
    prompt = json.dumps({
        "intent": search.search_term or "",
        "location": search.location or "",
        "country": search.country or "",
        "include_titles": search.title_include_keywords or [],
        "exclude_titles": search.title_exclude_keywords or [],
    }, ensure_ascii=False)
    system = ("Expand job-search intent into up to three concise job-board queries. "
              "Return JSON only as an array of strings. Preserve role and seniority. "
              "Never invent companies, jobs, URLs, or facts.")
    config = resolve_llm_config("job_discovery")
    async with track_llm_call("job_discovery", config["provider"], config["model"]) as tracker:
        with llm_feature("job_discovery"):
            response = await call_llm(prompt, system, max_tokens=300)
        tracker.record(response)
    return _queries(search.search_term or "", response.get("text", ""))


async def run(search, **kwargs) -> dict:
    from backend.scraper.sources import jobspy
    try:
        variants = await _expand(search)
    except Exception as exc:
        logger.warning("LLM query expansion failed for %s; using original query: %s", search.name, exc)
        variants = [search.search_term or ""]
    total = {"jobs_found": 0, "new_jobs": 0, "ignored_jobs": 0, "duration": 0.0, "error": None}
    breakdown = {}
    for query in variants:
        candidate = copy.copy(search)
        candidate.search_term = query
        try:
            result = await jobspy.run(candidate, proxy_url=kwargs.get("proxy_url"))
        except Exception as exc:
            logger.warning("Expanded JobSpy query failed for %r: %s", query, exc)
            total["error"] = str(exc)
            continue
        for key in ("jobs_found", "new_jobs", "ignored_jobs"):
            total[key] += int(result.get(key) or 0)
        total["duration"] += float(result.get("duration") or 0)
        for source, stats in (result.get("source_breakdown") or {}).items():
            current = breakdown.setdefault(source, {"seen": 0, "new": 0})
            current["seen"] += int(stats.get("seen") or 0)
            current["new"] += int(stats.get("new") or 0)
        if result.get("error") and not total["error"]:
            total["error"] = result["error"]
    total["source_breakdown"] = breakdown
    return total
