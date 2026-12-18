"""Deterministic local parser converting extracted resume PDF text to canonical json_data."""
import re


_SECTION_ALIASES = {
    "summary": {
        "summary", "professional summary", "profile", "career summary",
        "executive summary", "about", "about me", "objective", "career objective",
    },
    "experience": {
        "experience", "work experience", "professional experience", "employment",
        "employment history", "work history", "career history", "internships",
        "experience and internships",
    },
    "skills": {
        "skills", "technical skills", "core competencies", "competencies",
        "skills & tools", "technologies", "tools & technologies", "tech stack",
        "key skills", "areas of expertise",
    },
    "education": {
        "education", "academic background", "academics", "qualifications",
        "educational qualifications",
    },
    "projects": {
        "projects", "key projects", "personal projects", "academic projects",
        "selected projects", "notable projects",
    },
    "publications": {
        "publications", "papers", "research", "certifications",
        "licenses & certifications", "awards", "achievements",
    },
}

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?:\+?\d[\d\s\-().]{7,}\d)")
_URL_RE = re.compile(r"(?:https?://)?(?:www\.)?(?:linkedin\.com/in/[A-Za-z0-9_-]+|github\.com/[A-Za-z0-9_.-]+|[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?:/[^\s|,;]*)?)", re.I)
_DATE_RANGE_RE = re.compile(
    r"((?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{4}|\d{1,2}/\d{4}|(?:19|20)\d{2})\s*(?:[-–—−]|\bto\b)\s*(present|current|now|ongoing|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{4}|\d{1,2}/\d{4}|(?:19|20)\d{2})",
    re.I,
)
_BULLET_PREFIX_RE = re.compile(r"^\s*(?:[-•●▪◦*]|\d+[.)])\s+")
_DEGREE_RE = re.compile(
    r"\b(?:b\.?\s?tech|m\.?\s?tech|b\.?\s?e\.?|m\.?\s?e\.?|b\.?\s?sc|m\.?\s?sc|b\.?\s?c\.?\s?a|m\.?\s?c\.?\s?a|m\.?\s?b\.?\s?a|ph\.?\s?d|bachelor(?:'s)?|master(?:'s)?|diploma|associate)\b",
    re.I,
)


def _match_heading(line: str) -> str | None:
    clean = re.sub(r"[:|\-_=•]+", " ", line or "").strip().lower()
    clean = re.sub(r"\s+", " ", clean)
    if not clean or len(clean) > 40:
        return None
    for sec, names in _SECTION_ALIASES.items():
        if clean in names:
            return sec
    return None


def _parse_header(top_lines: list[str]) -> dict:
    name = ""
    items = []
    seen_texts = set()

    def _add_item(text: str, url: str = "") -> None:
        t = (text or "").strip(" |•·,;")
        if not t or t.lower() in seen_texts:
            return
        seen_texts.add(t.lower())
        items.append({"text": t, "url": url})

    for line in top_lines:
        s = line.strip()
        if not s:
            continue
        if not name and not _EMAIL_RE.search(s) and not _PHONE_RE.search(s) and "http" not in s.lower() and "@" not in s:
            # Likely candidate name if short line with alphabetic words
            words = s.split()
            if 1 <= len(words) <= 5 and sum(1 for c in s if c.isalpha()) >= 3:
                name = s
                continue

        # Split contact bar pieces on pipes / bullets
        segments = [seg.strip() for seg in re.split(r"[|•·]+", s) if seg.strip()]
        for seg in segments:
            remainder = seg
            for m in _EMAIL_RE.finditer(seg):
                em = m.group(0)
                _add_item(em, f"mailto:{em}")
                remainder = remainder.replace(em, " ")
            for m in _URL_RE.finditer(remainder):
                raw_u = m.group(0).strip(".,;)")
                if "@" in raw_u:
                    continue
                low = raw_u.lower()
                if any(dom in low for dom in ("linkedin.com", "github.com", "http", ".io", ".dev", ".me", ".in", ".com", ".org", ".co")):
                    full_u = raw_u if low.startswith(("http://", "https://")) else f"https://{raw_u}"
                    _add_item(raw_u, full_u)
                    remainder = remainder.replace(m.group(0), " ")
            for m in _PHONE_RE.finditer(remainder):
                ph = m.group(0).strip()
                if sum(c.isdigit() for c in ph) >= 8:
                    _add_item(ph, "")
                    remainder = remainder.replace(ph, " ")
            rem = re.sub(r"\s+", " ", remainder).strip(" ,;-|")
            if rem and len(rem) <= 60 and any(c.isalpha() for c in rem):
                _add_item(rem, "")

    if not name and top_lines:
        name = top_lines[0].strip()[:80]
    return {"name": name, "contact_items": items}


def _parse_skills(lines: list[str]) -> dict:
    skills = {}
    loose = []
    for raw in lines:
        s = _BULLET_PREFIX_RE.sub("", raw).strip()
        if not s:
            continue
        if ":" in s:
            cat, rest = s.split(":", 1)
            cat = cat.strip(" -•*")
            rest = rest.strip()
            if cat and rest and len(cat) <= 45:
                skills[cat] = f"{skills[cat]}, {rest}" if cat in skills else rest
                continue
        parts = [p.strip() for p in re.split(r"[,|•]+", s) if p.strip()]
        loose.extend(parts)
    if loose:
        key = "Technical Skills" if not skills else "Additional"
        skills[key] = ", ".join(dict.fromkeys(loose))
    return skills


def _parse_experience(lines: list[str]) -> list[dict]:
    entries = []
    current = None
    for raw in lines:
        s = raw.strip()
        if not s:
            continue
        is_bullet = bool(_BULLET_PREFIX_RE.match(raw))
        dm = _DATE_RANGE_RE.search(s)
        if not is_bullet and (dm or current is None):
            date_str = dm.group(0).strip() if dm else ""
            head = (s[:dm.start()] + " " + s[dm.end():]).strip(" |–—-,") if dm else s
            parts = [p.strip() for p in re.split(r"\s*(?:\||@|—|–| - |,)\s*", head) if p.strip()]
            title = parts[0] if parts else head
            company = parts[1] if len(parts) > 1 else ""
            location = parts[2] if len(parts) > 2 else ""
            if current and not current["company"] and not current["bullets"] and not dm and len(parts) <= 2:
                # Continuation header line (e.g. Line 1 = Title, Line 2 = Company | Location)
                current["company"] = head
                continue
            current = {
                "company": company,
                "title": title,
                "location": location,
                "date": date_str,
                "description": "",
                "bullets": [],
            }
            entries.append(current)
            continue
        if current is None:
            current = {"company": "", "title": s, "location": "", "date": "", "description": "", "bullets": []}
            entries.append(current)
            continue
        cleaned = _BULLET_PREFIX_RE.sub("", s).strip()
        if cleaned:
            current["bullets"].append(cleaned)
    return entries


def _parse_education(lines: list[str]) -> list[dict]:
    entries = []
    for raw in lines:
        s = _BULLET_PREFIX_RE.sub("", raw).strip()
        if not s:
            continue
        if _DEGREE_RE.search(s) or not entries:
            parts = [p.strip() for p in re.split(r"\s*(?:\||—|–| - )\s*", s) if p.strip()]
            if len(parts) >= 2:
                first_deg = bool(_DEGREE_RE.search(parts[0]))
                degree = parts[0] if first_deg else parts[1]
                school = parts[1] if first_deg else parts[0]
                loc = parts[2] if len(parts) > 2 else ""
            else:
                degree = s if _DEGREE_RE.search(s) else ""
                school = "" if degree else s
                loc = ""
            entries.append({"school": school, "location": loc, "degree": degree})
        else:
            last = entries[-1]
            if not last["school"]:
                last["school"] = s
            elif not last["degree"]:
                last["degree"] = s
            elif not last["location"]:
                last["location"] = s
    return entries


def _parse_projects(lines: list[str]) -> list[dict]:
    entries = []
    current = None
    for raw in lines:
        s = raw.strip()
        if not s:
            continue
        is_bullet = bool(_BULLET_PREFIX_RE.match(raw))
        if not is_bullet and (current is None or len(s) < 90):
            parts = [p.strip() for p in s.split("|", 1)]
            name = parts[0]
            tech = parts[1] if len(parts) > 1 else ""
            current = {"name": name, "description": "", "technologies": tech, "bullets": []}
            entries.append(current)
            continue
        cleaned = _BULLET_PREFIX_RE.sub("", s).strip()
        if current is None:
            current = {"name": cleaned[:60], "description": cleaned, "technologies": "", "bullets": []}
            entries.append(current)
        elif is_bullet:
            current["bullets"].append(cleaned)
        elif not current["description"]:
            current["description"] = cleaned
        else:
            current["bullets"].append(cleaned)
    return entries


def parse_resume_text_fallback(extracted_text: str) -> dict:
    """Parse extracted resume plaintext into structured json_data without requiring an LLM."""
    lines = [ln.rstrip() for ln in (extracted_text or "").splitlines()]
    buckets: dict[str, list[str]] = {
        "top": [],
        "summary": [],
        "experience": [],
        "skills": [],
        "education": [],
        "projects": [],
        "publications": [],
    }
    section = "top"
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        hit = _match_heading(stripped)
        if hit:
            section = hit
            continue
        # Handle inline "Skills: Python, SQL" on the top or within a section
        if section == "top" and ":" in stripped:
            prefix = stripped.split(":", 1)[0].strip().lower()
            inline_hit = _match_heading(prefix)
            if inline_hit:
                section = inline_hit
                rest = stripped.split(":", 1)[1].strip()
                if rest:
                    buckets[section].append(rest)
                continue
        buckets[section].append(line)

    header = _parse_header(buckets["top"])
    summary = " ".join(ln.strip() for ln in buckets["summary"] if ln.strip())
    skills = _parse_skills(buckets["skills"])
    experience = _parse_experience(buckets["experience"])
    education = _parse_education(buckets["education"])
    projects = _parse_projects(buckets["projects"])
    publications = [{"title": _BULLET_PREFIX_RE.sub("", ln).strip(), "description": ""} for ln in buckets["publications"] if ln.strip()]

    return {
        "header": header,
        "summary": summary,
        "experience": experience,
        "skills": skills,
        "education": education,
        "projects": projects,
        "publications": publications,
    }
