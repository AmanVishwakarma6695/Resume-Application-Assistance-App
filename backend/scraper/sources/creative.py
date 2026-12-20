"""Creative boards source: design, illustration, art direction, animation, and game-art jobs.

Reads public feeds/APIs for six creative boards (Behance, Dribbble, ArtStation,
Wana Create, Hollylist, Work With Indies) through the shared `job_boards` pipeline.
"""
import re
from xml.etree import ElementTree as ET

import httpx
from bs4 import BeautifulSoup

from backend.analyzer.work_arrangement import REMOTE
from backend.models.db import Search
from backend.scraper._shared import job_boards
from backend.scraper._shared.html_text import html_to_text
from backend.scraper._shared.job_boards import Board, BoardError, make_row, term_of, too_old

CREATIVE_BOARDS = (
    "behance",
    "dribbble",
    "artstation",
    "wana_create",
    "hollylist",
    "work_with_indies",
)


def _match_term(text: str, term: str) -> bool:
    if not term:
        return True
    words = [w for w in re.split(r"\s+", term.strip().lower()) if w]
    hay = (text or "").lower()
    return all(w in hay for w in words)


async def _list_behance(client: httpx.AsyncClient, search: Search, limit: int) -> list:
    term = term_of(search)
    params = {"query": term, "per_page": min(48, max(12, limit)), "page": 1}
    if getattr(search, "remote_only", False):
        params["is_remote"] = "true"
    resp = await client.get("https://www.behance.net/v2/jobs", params=params)
    if resp.status_code >= 400:
        raise BoardError(f"HTTP {resp.status_code} from Behance jobs API")
    data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
    rows = []
    for j in (data.get("jobs") or data.get("results") or [])[:limit]:
        title = j.get("title") or ""
        company = (j.get("company") or {}).get("name") if isinstance(j.get("company"), dict) else (j.get("company") or "")
        url = j.get("url") or j.get("apply_url") or ""
        if not title or not url:
            continue
        loc = j.get("location") or ("Remote" if j.get("is_remote") else "")
        row = make_row(
            title=title,
            company=company,
            url=url,
            location=loc,
            description=html_to_text(j.get("description") or ""),
            arrangement=REMOTE if j.get("is_remote") else None,
            posted=j.get("published_on") or j.get("posted_at"),
        )
        if not too_old(row, search.hours_old):
            rows.append(row)
    return rows[:limit]


async def _list_dribbble(client: httpx.AsyncClient, search: Search, limit: int) -> list:
    term = term_of(search)
    params = {"q": term} if term else {}
    resp = await client.get("https://dribbble.com/jobs", params=params)
    if resp.status_code >= 400:
        raise BoardError(f"HTTP {resp.status_code} from Dribbble jobs")
    soup = BeautifulSoup(resp.text, "html.parser")
    rows = []
    for li in soup.select("li.job-list-item, div.job-board-job, article.job-item"):
        link = li.select_one("a[href*='/jobs/']") or li.select_one("a[href]")
        if not link:
            continue
        title = (li.select_one(".job-title, h4, h3") or link).get_text(" ", strip=True)
        company_el = li.select_one(".company-name, .job-company, .company")
        company = company_el.get_text(" ", strip=True) if company_el else ""
        loc_el = li.select_one(".job-location, .location")
        loc = loc_el.get_text(" ", strip=True) if loc_el else ""
        href = link.get("href") or ""
        url = href if href.startswith("http") else f"https://dribbble.com{href}"
        if not _match_term(f"{title} {company}", term):
            continue
        rows.append(make_row(
            title=title,
            company=company,
            url=url,
            location=loc,
            description="",
            arrangement=REMOTE if "remote" in loc.lower() else None,
        ))
        if len(rows) >= limit:
            break
    return rows[:limit]


async def _list_artstation(client: httpx.AsyncClient, search: Search, limit: int) -> list:
    term = term_of(search)
    params = {"q": term, "page": 1, "per_page": min(50, limit)}
    if getattr(search, "remote_only", False):
        params["remote"] = "true"
    resp = await client.get("https://www.artstation.com/api/v2/jobs.json", params=params)
    if resp.status_code >= 400:
        raise BoardError(f"HTTP {resp.status_code} from ArtStation jobs API")
    data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
    rows = []
    for j in (data.get("data") or data.get("jobs") or [])[:limit]:
        title = j.get("title") or ""
        company = (j.get("company") or {}).get("name") if isinstance(j.get("company"), dict) else (j.get("company_name") or "")
        url = j.get("url") or j.get("permalink") or ""
        if not title or not url:
            continue
        loc = j.get("location") or ("Remote" if j.get("remote") else "")
        row = make_row(
            title=title,
            company=company,
            url=url,
            location=loc,
            description=html_to_text(j.get("description") or ""),
            arrangement=REMOTE if j.get("remote") else None,
            posted=j.get("published_at"),
        )
        if not too_old(row, search.hours_old):
            rows.append(row)
    return rows[:limit]


async def _list_wana_create(client: httpx.AsyncClient, search: Search, limit: int) -> list:
    term = term_of(search)
    resp = await client.get("https://www.wanacreate.com/jobs")
    if resp.status_code >= 400:
        raise BoardError(f"HTTP {resp.status_code} from Wana Create")
    soup = BeautifulSoup(resp.text, "html.parser")
    rows = []
    for card in soup.select("article, .job-listing, .job-card, li.job"):
        link = card.select_one("a[href]")
        if not link:
            continue
        title = (card.select_one("h2, h3, .job-title") or link).get_text(" ", strip=True)
        company_el = card.select_one(".company, .studio, .job-company")
        company = company_el.get_text(" ", strip=True) if company_el else ""
        loc_el = card.select_one(".location, .job-location")
        loc = loc_el.get_text(" ", strip=True) if loc_el else ""
        href = link.get("href") or ""
        url = href if href.startswith("http") else f"https://www.wanacreate.com{href}"
        if not title or not _match_term(f"{title} {company}", term):
            continue
        rows.append(make_row(
            title=title,
            company=company,
            url=url,
            location=loc,
            description="",
            arrangement=REMOTE if "remote" in loc.lower() else None,
        ))
        if len(rows) >= limit:
            break
    return rows[:limit]


async def _list_hollylist(client: httpx.AsyncClient, search: Search, limit: int) -> list:
    term = term_of(search)
    resp = await client.get("https://www.hollylist.co/api/jobs")
    if resp.status_code >= 400:
        raise BoardError(f"HTTP {resp.status_code} from Hollylist")
    data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
    items = data if isinstance(data, list) else (data.get("jobs") or data.get("data") or [])
    rows = []
    for j in items:
        title = j.get("title") or ""
        company = j.get("company") or j.get("company_name") or ""
        url = j.get("url") or j.get("apply_url") or ""
        if not title or not url or not _match_term(f"{title} {company}", term):
            continue
        loc = j.get("location") or ("Remote" if j.get("remote") else "")
        row = make_row(
            title=title,
            company=company,
            url=url,
            location=loc,
            description=html_to_text(j.get("description") or ""),
            arrangement=REMOTE if j.get("remote") else None,
            posted=j.get("published_at") or j.get("created_at"),
        )
        if not too_old(row, search.hours_old):
            rows.append(row)
        if len(rows) >= limit:
            break
    return rows[:limit]


async def _list_work_with_indies(client: httpx.AsyncClient, search: Search, limit: int) -> list:
    term = term_of(search)
    resp = await client.get("https://www.workwithindies.com/careers/rss.xml")
    if resp.status_code >= 400:
        raise BoardError(f"HTTP {resp.status_code} from Work With Indies RSS")
    root = ET.fromstring(resp.text)
    rows = []
    for item in root.findall("./channel/item"):
        raw_title = (item.findtext("title") or "").strip()
        url = (item.findtext("link") or "").strip()
        desc = html_to_text(item.findtext("description") or "")
        pub_date = (item.findtext("pubDate") or "").strip()
        if not raw_title or not url:
            continue
        # WWI RSS titles often follow "Role at Studio".
        if " at " in raw_title:
            title, company = raw_title.rsplit(" at ", 1)
        else:
            title, company = raw_title, ""
        if not _match_term(f"{title} {company} {desc}", term):
            continue
        row = make_row(
            title=title.strip(),
            company=company.strip(),
            url=url,
            location="Remote" if "remote" in desc.lower() else "",
            description=desc,
            arrangement=REMOTE if "remote" in desc.lower() else None,
            posted=pub_date or None,
        )
        if not too_old(row, search.hours_old):
            rows.append(row)
        if len(rows) >= limit:
            break
    return rows[:limit]


BOARDS = {
    "behance": Board("Behance", _list_behance, local_city=True),
    "dribbble": Board("Dribbble", _list_dribbble, local_city=True),
    "artstation": Board("ArtStation", _list_artstation, local_city=True),
    "wana_create": Board("Wana Create", _list_wana_create, local_city=True),
    "hollylist": Board("Hollylist", _list_hollylist, local_city=True),
    "work_with_indies": Board("Work With Indies", _list_work_with_indies, local_city=True),
}


def _selected_boards(search: Search) -> dict:
    chosen = [b for b in (getattr(search, "sources", None) or []) if b in BOARDS]
    if not chosen:
        return BOARDS
    return {k: BOARDS[k] for k in chosen}


async def run(search: Search) -> dict:
    return await job_boards.run(search, _selected_boards(search), "creative")


async def preview(search: Search, db) -> dict:
    return await job_boards.preview(search, db, _selected_boards(search), "creative")
