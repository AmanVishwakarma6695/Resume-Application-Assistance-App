"""Deterministic resume & skillset profile extraction and job relevance matching."""
from dataclasses import dataclass, field
import re
from typing import Optional

from backend.accounts.settings import get_setting
from backend.models.db import Company, Persona, Resume


_ROLE_PREFIX_NOISE = {
    "senior", "sr", "sr.", "lead", "principal", "staff", "junior", "jr", "jr.",
    "associate", "assistant", "head", "vp", "chief", "founding", "group",
}

_STOP_TOKENS = {
    "and", "or", "the", "for", "with", "of", "in", "to", "a", "an", "on", "at",
    "by", "from", "tools", "products", "product", "services", "domain", "technical",
    "management", "experience", "strong", "skills", "core", "general", "other",
}

# Generic single words too broad to match on their own unless paired or in title
_WEAK_SINGLE_WORDS = {
    "payments", "marketplace", "delivery", "decision", "making", "research",
    "user", "testing", "data", "growth", "strategy", "platform", "products",
    "software", "engineering", "manager", "engineer", "analyst", "developer",
}


@dataclass
class ResumeProfile:
    roles: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)
    tracked_companies: set[str] = field(default_factory=set)
    search_query: str = ""

    @property
    def is_populated(self) -> bool:
        return bool(self.roles or self.skills)


def _split_csv_or_list(val) -> list[str]:
    if not val:
        return []
    if isinstance(val, (list, tuple)):
        out = []
        for item in val:
            if isinstance(item, str):
                out.extend(x.strip() for x in re.split(r"[,;\n]+", item) if x.strip())
        return out
    if isinstance(val, str):
        return [x.strip() for x in re.split(r"[,;\n]+", val) if x.strip()]
    return []


def _expand_skill_tokens(raw_skill: str) -> list[str]:
    """Expand 'Agile/Scrum' or 'AI/ML Products' into searchable phrases/tokens."""
    s = (raw_skill or "").strip()
    if not s:
        return []
    items = [s]
    # Split slash-separated items such as 'Agile/Scrum' only when every part is >= 2 chars (preserve 'A/B Testing')
    if "/" in s and " " not in s:
        parts = [p.strip() for p in re.split(r"[/|]+", s) if p.strip()]
        if len(parts) >= 2 and all(len(p) >= 2 for p in parts):
            for p in parts:
                if p.lower() not in _STOP_TOKENS:
                    items.append(p)
    # Strip trailing generic word 'Products' / 'Tools' when multi-word (e.g. 'AI/ML Products' -> 'AI', 'ML')
    words = s.split()
    if len(words) >= 2 and words[-1].lower() in ("products", "tools", "frameworks", "platforms"):
        head = " ".join(words[:-1]).strip()
        if len(head) >= 2:
            items.append(head)
            if "/" in head:
                parts = [p.strip() for p in re.split(r"[/|]+", head) if p.strip()]
                if all(len(p) >= 2 for p in parts):
                    items.extend(parts)
    seen = set()
    unique = []
    for item in items:
        k = item.lower()
        if k not in seen and k not in _STOP_TOKENS:
            seen.add(k)
            unique.append(item)
    return unique


def _add_role(roles: list[str], seen_lower: set[str], raw: str) -> None:
    title = re.sub(r"\s*\([^)]*\)", "", str(raw or "")).strip(" -|,")
    if not title or len(title) < 3 or len(title) > 80:
        return
    key = title.lower()
    if key not in seen_lower:
        seen_lower.add(key)
        roles.append(title)
    # Also add stripped seniority variant ("Senior Product Manager" -> "Product Manager")
    words = title.split()
    if len(words) >= 2 and words[0].lower().rstrip(".") in _ROLE_PREFIX_NOISE:
        base = " ".join(words[1:]).strip()
        bkey = base.lower()
        if len(base) >= 4 and bkey not in seen_lower:
            seen_lower.add(bkey)
            roles.append(base)


def _extract_summary_role(summary: str) -> Optional[str]:
    text = (summary or "").strip()
    if not text:
        return None
    m = re.match(
        r"^([A-Za-z][A-Za-z0-9/&\-\s]{2,45}?)\s+(?:with\s+\d+|specializing|focused|experienced|building)\b",
        text,
        re.IGNORECASE,
    )
    if m:
        return m.group(1).strip()
    return None


def _ingest_resume_json(data: dict, roles: list[str], seen_roles: set[str],
                        skills: list[str], seen_skills: set[str]) -> None:
    if not isinstance(data, dict):
        return
    s_role = _extract_summary_role(data.get("summary") or "")
    if s_role:
        _add_role(roles, seen_roles, s_role)
    for exp in data.get("experience") or []:
        if isinstance(exp, dict) and exp.get("title"):
            _add_role(roles, seen_roles, exp["title"])

    raw_skills = data.get("skills")
    candidates = []
    if isinstance(raw_skills, dict):
        for k, v in raw_skills.items():
            # Profile.jsx stores skill tags as keys { "Python": [] }, while resumes use { "Technical": "SQL, Python" }
            vals = _split_csv_or_list(v)
            if vals:
                candidates.extend(vals)
            elif isinstance(k, str) and k.strip():
                candidates.append(k.strip())
    elif isinstance(raw_skills, (list, str)):
        candidates.extend(_split_csv_or_list(raw_skills))

    for proj in data.get("projects") or []:
        if isinstance(proj, dict) and proj.get("technologies"):
            candidates.extend(_split_csv_or_list(proj["technologies"]))

    for cand in candidates:
        for tok in _expand_skill_tokens(cand):
            low = tok.lower()
            if low not in seen_skills:
                seen_skills.add(low)
                skills.append(tok)


def _is_sample_resume(res) -> bool:
    try:
        from backend.seed import is_sample_resume
        return bool(is_sample_resume(res))
    except Exception:
        return False


def extract_profile_from_json(data: dict) -> ResumeProfile:
    """Build a ResumeProfile from a single resume or persona content dict."""
    roles: list[str] = []
    seen_roles: set[str] = set()
    skills: list[str] = []
    seen_skills: set[str] = set()
    _ingest_resume_json(data or {}, roles, seen_roles, skills, seen_skills)
    search_query = roles[0] if roles else " ".join(skills[:3])
    return ResumeProfile(roles=roles, skills=skills, search_query=search_query.strip())


def load_resume_profile(db) -> ResumeProfile:
    """Build a deterministic ResumeProfile from default/base resumes, Persona, and active companies."""
    roles: list[str] = []
    seen_roles: set[str] = set()
    skills: list[str] = []
    seen_skills: set[str] = set()

    persona = db.query(Persona).first()
    if persona is not None:
        prefs = persona.preferences if isinstance(persona.preferences, dict) else {}
        for key in ("preferred_roles", "target_roles", "roles"):
            for r in _split_csv_or_list(prefs.get(key)):
                _add_role(roles, seen_roles, r)
        for key in ("skills", "keywords"):
            for s in _split_csv_or_list(prefs.get(key)):
                for tok in _expand_skill_tokens(s):
                    if tok.lower() not in seen_skills:
                        seen_skills.add(tok.lower())
                        skills.append(tok)
        _ingest_resume_json(persona.resume_content or {}, roles, seen_roles, skills, seen_skills)

    default_id = ""
    try:
        default_id = str(get_setting(db, "default_resume_id", "") or "").strip()
    except Exception:
        default_id = ""

    base_resumes = (
        db.query(Resume)
        .filter(Resume.is_base == True)  # noqa: E712
        .order_by(Resume.updated_at.desc())
        .all()
    )
    own_resumes = [r for r in base_resumes if not _is_sample_resume(r)]
    # Ignore the seeded "Sample PM" once the account has any own base resume or populated Persona.
    if own_resumes or roles or skills:
        active_resumes = own_resumes
    else:
        active_resumes = base_resumes

    if default_id and default_id != "persona":
        active_resumes.sort(key=lambda r: 0 if str(r.id) == default_id else 1)

    for res in active_resumes:
        _ingest_resume_json(res.json_data or {}, roles, seen_roles, skills, seen_skills)

    tracked: set[str] = set()
    try:
        for co in db.query(Company).filter(Company.active == True).all():  # noqa: E712
            if co.name:
                tracked.add(co.name.strip().lower())
            for alias in co.aliases or []:
                if alias:
                    tracked.add(str(alias).strip().lower())
    except Exception:
        pass

    search_query = roles[0] if roles else " ".join(skills[:3])
    return ResumeProfile(
        roles=roles,
        skills=skills,
        tracked_companies=tracked,
        search_query=search_query.strip(),
    )


def _phrase_pattern(phrase: str) -> re.Pattern:
    s = phrase.strip()
    escaped = re.escape(s)
    # Keep short uppercase acronyms (AI, ML, BI, UI, UX, QA, PM) case-sensitive so units like "500 ml" never match "ML".
    if len(s) <= 3 and s.isupper():
        return re.compile(rf"(?<!\w){escaped}(?!\w)")
    return re.compile(rf"(?<!\w){escaped}(?!\w)", re.IGNORECASE)


def _build_union_regex(phrases: list[str], ignore_case: bool = False):
    """Build a single fast alternation pattern without per-branch lookbehinds."""
    clean = [p.strip() for p in phrases if p and p.strip()]
    if not clean:
        return None
    ordered = sorted(clean, key=len, reverse=True)
    body = "|".join(re.escape(p) for p in ordered)
    # Using word-boundary grouping once around the union is ~50x faster in CPython re than per-branch (?<!\w).
    # Only if a phrase starts/ends with non-word punctuation (e.g. C++ or .NET) fall back cleanly.
    flags = re.IGNORECASE if ignore_case else 0
    if all(p[0].isalnum() and p[-1].isalnum() for p in ordered):
        return re.compile(rf"\b(?:{body})\b", flags)
    return re.compile(rf"(?<!\w)(?:{body})(?!\w)", flags)


def compile_profile_matchers(profile: ResumeProfile) -> dict:
    """Pre-compile combined regex matchers once per batch query for high throughput."""
    role_union = _build_union_regex(profile.roles, ignore_case=True)

    cs_skills = []
    ci_skills = []
    canon_map = {}
    for s in profile.skills:
        low = s.lower()
        if " " not in s and low in _WEAK_SINGLE_WORDS:
            continue
        if len(s) < 2:
            continue
        canon_map.setdefault(low, s)
        if len(s) <= 3 and s.isupper():
            cs_skills.append(s.strip())
        else:
            ci_skills.append(s.strip())

    return {
        "role_union": role_union,
        "cs_union": _build_union_regex(cs_skills, ignore_case=False),
        "ci_union": _build_union_regex(ci_skills, ignore_case=True),
        "canon_map": canon_map,
        "tracked": profile.tracked_companies,
    }


def _canonical_skill_group(skill: str) -> str:
    low = skill.lower()
    if low in ("ai/ml products", "ai/ml", "ai", "ml", "ml products"):
        return "ai/ml"
    if low in ("agile/scrum", "agile", "scrum"):
        return "agile/scrum"
    return low


def evaluate_job_match(title: str, company: str, description: str,
                       profile: ResumeProfile, matchers: Optional[dict] = None) -> dict:
    """Determine whether a job and company match the user's resume & skillset."""
    if not profile.is_populated:
        return {
            "matched": True,
            "score": 0,
            "matched_roles": [],
            "matched_skills": [],
            "tracked_company": False,
        }

    compiled = matchers or compile_profile_matchers(profile)
    t = title or ""
    c = (company or "").strip().lower()
    desc = (description or "")[:4000]
    haystack = f"{t}\n{desc}"

    role_union = compiled["role_union"]
    title_roles = list(dict.fromkeys(m.group(0) for m in role_union.finditer(t))) if role_union else []
    desc_roles = []
    if role_union and not title_roles:
        desc_roles = list(dict.fromkeys(m.group(0) for m in role_union.finditer(desc)))
    matched_roles = title_roles + desc_roles

    matched_skills = []
    seen_groups = set()
    canon_map = compiled["canon_map"]

    def _collect(pattern, text, sensitive=False):
        if not pattern:
            return
        for m in pattern.finditer(text):
            raw = m.group(0)
            label = raw if sensitive else canon_map.get(raw.lower(), raw)
            grp = _canonical_skill_group(label)
            if grp not in seen_groups:
                seen_groups.add(grp)
                matched_skills.append(label)

    _collect(compiled["cs_union"], haystack, sensitive=True)
    _collect(compiled["ci_union"], haystack, sensitive=False)

    tracked_company = bool(c and c in compiled["tracked"])

    # Compute deterministic relevance score (0-100)
    score = min(
        100,
        (50 if title_roles else (25 if desc_roles else 0))
        + min(45, len(matched_skills) * 14)
        + (5 if tracked_company and (title_roles or len(matched_skills) >= 2) else 0),
    )

    matched = bool(title_roles or len(matched_skills) >= 3 or (desc_roles and len(matched_skills) >= 1))
    return {
        "matched": matched,
        "score": score,
        "matched_roles": matched_roles[:4],
        "matched_skills": matched_skills[:8],
        "tracked_company": tracked_company,
    }


def explain_job_match(
    profile: ResumeProfile,
    title: str,
    company: str = "",
    description: str = "",
    *,
    matchers: dict | None = None,
) -> dict:
    """Explainable compatibility breakdown between a job and the user's ResumeProfile."""
    ev = evaluate_job_match(title, company, description, profile, matchers=matchers)
    matched_low = {_canonical_skill_group(s) for s in ev["matched_skills"]}
    missing = [s for s in (profile.skills or []) if _canonical_skill_group(s) not in matched_low][:6]

    reasons = []
    if ev["matched_roles"]:
        reasons.append(f"Role alignment: {', '.join(ev['matched_roles'][:2])}")
    if ev["matched_skills"]:
        reasons.append(f"Matched {len(ev['matched_skills'])} key skill(s): {', '.join(ev['matched_skills'][:4])}")
    if ev["tracked_company"]:
        reasons.append("From a target company on your Companies list")
    if not reasons:
        reasons.append("Partial keyword overlap; run full AI scoring for detailed analysis")

    return {
        "score": ev["score"],
        "matched": ev["matched"],
        "matched_roles": ev["matched_roles"],
        "matched_skills": ev["matched_skills"],
        "missing_skills": missing,
        "reasons": reasons,
    }
