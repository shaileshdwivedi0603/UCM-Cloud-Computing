"""Loading, validating and enriching the YAML content file.

Everything the templates need is prepared here, so the templates only deal with
presentation: dates are parsed, durations calculated and "auto" stats filled in.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import yaml


class ContentError(ValueError):
    """The content file is missing something required or has an invalid value."""


# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------

@dataclass(frozen=True, order=True)
class YearMonth:
    year: int
    month: int  # 1-12; a bare year like "2024" is stored with month=1 and has_month=False
    has_month: bool = True

    @classmethod
    def parse(cls, value: Any, field: str = "date") -> "YearMonth | None":
        # Accepts "YYYY-MM", "YYYY" or an int year. "present" is handled by the caller.
        if value is None or value == "":
            return None
        text = str(value).strip()
        match = re.fullmatch(r"(\d{4})(?:-(\d{1,2}))?", text)  # 4-digit year, optional month
        if not match:
            raise ContentError(f"{field}: expected 'YYYY-MM' or 'YYYY', got {value!r}")
        if match.group(2) is None:
            return cls(int(match.group(1)), 1, has_month=False)
        ym = cls(int(match.group(1)), int(match.group(2)))
        if not 1 <= ym.month <= 12:
            raise ContentError(f"{field}: month must be 1-12, got {value!r}")
        return ym

    def label(self) -> str:
        # "Jun 2026", or just "2026" for a bare year
        return f"{calendar.month_abbr[self.month]} {self.year}" if self.has_month else str(self.year)

    def months_until(self, other: "YearMonth") -> int:
        return (other.year - self.year) * 12 + (other.month - self.month)


def today_ym(today: date | None = None) -> YearMonth:
    today = today or date.today()
    return YearMonth(today.year, today.month)


def duration_label(months: int) -> str:
    # LinkedIn-style "2 yrs 5 mos". Both ends of a range are counted, so a role from
    # Jul 2022 to Nov 2024 is 2 yrs 5 mos, the same as LinkedIn shows.
    years, months = divmod(max(months, 1), 12)
    parts = []
    if years:
        parts.append(f"{years} yr{'s' if years != 1 else ''}")
    if months:
        parts.append(f"{months} mo{'s' if months != 1 else ''}")
    return " ".join(parts)


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

def load(path: Path, today: date | None = None) -> dict:
    """Read the YAML file, check it and add derived fields used by the templates."""
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise ContentError("the content file must be a mapping at the top level")

    _validate(data)
    now = today_ym(today)
    _enrich_experience(data, now)
    _enrich_education(data)
    _enrich_dated_lists(data)
    data["stats"] = _resolve_stats(data, now)
    data["featured_projects"] = [p for p in data.get("projects", []) if p.get("featured")]
    data["career"] = _career_summary(data, now)
    return data


def _career_summary(data: dict, now: YearMonth) -> dict:
    # Used by the hero's "terminal" panel: career length since the first role
    roles = [r for c in data.get("experience", []) for r in c["roles"]]
    if not roles:
        return {"uptime": "", "since": "", "current_role": "", "current_company": ""}
    first = min(r["_start"] for r in roles)
    current_company = next((c for c in data["experience"] if c.get("current")), data["experience"][0])
    current_role = current_company["roles"][0]
    return {
        "uptime": duration_label(first.months_until(now)),
        "since": first.label(),
        "current_role": current_role["title"],
        "current_company": current_company["company"],
    }


def _require(mapping: dict, key: str, where: str) -> Any:
    value = mapping.get(key)
    if value in (None, "", [], {}):
        raise ContentError(f"{where}.{key} is required")
    return value


def _validate(data: dict) -> None:
    site = _require(data, "site", "content")
    for key in ("url", "title", "description"):
        _require(site, key, "site")
    if not str(site["url"]).startswith(("http://", "https://")):
        raise ContentError("site.url must start with http:// or https://")

    person = _require(data, "person", "content")
    for key in ("name", "headline", "tagline"):
        _require(person, key, "person")

    for i, company in enumerate(data.get("experience", [])):
        _require(company, "company", f"experience[{i}]")
        for j, role in enumerate(_require(company, "roles", f"experience[{i}]")):
            where = f"experience[{i}].roles[{j}]"
            _require(role, "title", where)
            _require(role, "start", where)

    for i, project in enumerate(data.get("projects", [])):
        _require(project, "title", f"projects[{i}]")
        _require(project, "summary", f"projects[{i}]")


def _enrich_experience(data: dict, now: YearMonth) -> None:
    for company in data.get("experience", []):
        starts, ends = [], []
        for role in company["roles"]:
            start = YearMonth.parse(role["start"], f"{role['title']}.start")
            is_current = str(role.get("end", "")).lower() == "present"
            end = now if is_current else YearMonth.parse(role.get("end"), f"{role['title']}.end") or now
            if end < start:
                raise ContentError(f"{role['title']}: end date is before start date")
            role["start_label"] = start.label()
            role["end_label"] = "Present" if is_current else end.label()
            role["current"] = is_current
            role["duration"] = duration_label(start.months_until(end) + 1)
            role["_start"], role["_end"] = start, end
            starts.append(start)
            ends.append(end)
        first, last = min(starts), max(ends)
        company["current"] = any(r["current"] for r in company["roles"])
        company["span_label"] = f"{first.label()} - {'Present' if company['current'] else last.label()}"
        company["duration"] = duration_label(first.months_until(last) + 1)


def _enrich_education(data: dict) -> None:
    for edu in data.get("education", []):
        start = YearMonth.parse(edu.get("start"), "education.start")
        end = YearMonth.parse(edu.get("end"), "education.end")
        edu["years_label"] = " - ".join(x.label() for x in (start, end) if x)


def _enrich_dated_lists(data: dict) -> None:
    for cert in data.get("certifications", []):
        ym = YearMonth.parse(cert.get("date"), f"certification {cert.get('name')!r}")
        cert["date_label"] = ym.label() if ym else ""
    for award in data.get("awards", []):
        labels = [YearMonth.parse(d, f"award {award.get('name')!r}").label() for d in award.get("dates", [])]
        award["date_labels"] = labels
        award["times"] = len(labels)


def _resolve_stats(data: dict, now: YearMonth) -> list[dict]:
    # Replace the "auto_*" values with numbers calculated from the content
    roles = [r for c in data.get("experience", []) for r in c["roles"]]
    earliest = min((r["_start"] for r in roles), default=None)
    auto = {
        "auto_years": earliest.months_until(now) // 12 if earliest else None,
        "auto_roles": len(roles),
        "auto_certifications": len(data.get("certifications", [])),
        "auto_projects": len(data.get("projects", [])),
        "auto_awards": sum(a.get("times", 1) or 1 for a in data.get("awards", [])),
    }
    resolved = []
    for stat in data.get("stats", []):
        value = stat.get("value")
        if isinstance(value, str) and value.startswith("auto_"):
            if value not in auto:
                raise ContentError(f"unknown stat value {value!r}; options: {', '.join(auto)}")
            value = auto[value]
        if value is None:
            continue  # nothing to show yet (e.g. no experience entered)
        resolved.append({**stat, "value": value})
    return resolved


# ---------------------------------------------------------------------------
# TODO scan
# ---------------------------------------------------------------------------

def find_todos(node: Any, path: str = "") -> list[str]:
    """Return the location of every string that still contains 'TODO'."""
    found = []
    if isinstance(node, dict):
        for key, value in node.items():
            if not str(key).startswith("_"):
                found += find_todos(value, f"{path}.{key}" if path else str(key))
    elif isinstance(node, list):
        for i, value in enumerate(node):
            found += find_todos(value, f"{path}[{i}]")
    elif isinstance(node, str) and "TODO" in node:
        found.append(path)
    return found
