"""Tests for content loading: dates, durations, derived stats and validation."""

from datetime import date
from pathlib import Path

import pytest
import yaml

from portfolio import CONTENT_FILE
from portfolio.content import ContentError, YearMonth, duration_label, find_todos, load

TODAY = date(2026, 11, 29)


def write_yaml(tmp_path: Path, data: dict) -> Path:
    path = tmp_path / "profile.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def minimal(**overrides) -> dict:
    data = {
        "site": {"url": "https://example.org", "title": "T", "description": "D"},
        "person": {"name": "N", "headline": "H", "tagline": "Tag"},
    }
    data.update(overrides)
    return data


# ------------------------------------------------------------------ dates
def test_yearmonth_parses_month_and_year():
    assert YearMonth.parse("2024-06").label() == "Jun 2024"
    assert YearMonth.parse("2024").label() == "2024"
    assert YearMonth.parse(None) is None


@pytest.mark.parametrize("bad", ["2024-13", "June 2024", "24-01"])
def test_yearmonth_rejects_bad_dates(bad):
    with pytest.raises(ContentError):
        YearMonth.parse(bad)


@pytest.mark.parametrize("months, label", [(1, "1 mo"), (6, "6 mos"), (12, "1 yr"), (29, "2 yrs 5 mos"), (68, "5 yrs 8 mos")])
def test_duration_label(months, label):
    assert duration_label(months) == label


# ------------------------------------------------------------------ the real profile
def test_real_profile_durations_match_linkedin():
    # These are the durations LinkedIn shows in the Profile.pdf export
    data = load(CONTENT_FILE, today=TODAY)
    companies = {c["company"]: c for c in data["experience"]}
    assert companies["Mastercard"]["duration"] == "5 yrs 8 mos"
    roles = {r["title"]: r for c in data["experience"] for r in c["roles"]}
    assert roles["Lead Engineer, Site Reliability Engineering"]["duration"] == "2 yrs 5 mos"
    assert roles["Manager, Site Reliability Engineering"]["duration"] == "1 yr 8 mos"
    assert roles["Lead Site Reliability Engineer"]["duration"] == "6 mos"
    assert roles["Lead Site Reliability Engineer"]["current"] is True


def test_real_profile_auto_stats():
    data = load(CONTENT_FILE, today=TODAY)
    stats = {s["label"]: s["value"] for s in data["stats"]}
    assert stats["Years in technology"] == 19          # since Jun 2007
    assert stats["Roles held, trainee to lead"] == 12
    assert stats["Certifications"] == len(data["certifications"])
    assert data["career"]["current_company"] == "Mastercard"


def test_real_profile_has_no_todos_except_domain():
    data = load(CONTENT_FILE, today=TODAY)
    assert find_todos(data) == []


# ------------------------------------------------------------------ validation
def test_missing_required_field(tmp_path):
    data = minimal()
    del data["person"]["headline"]
    with pytest.raises(ContentError, match="person.headline"):
        load(write_yaml(tmp_path, data), today=TODAY)


def test_end_before_start_is_rejected(tmp_path):
    data = minimal(experience=[{"company": "X", "roles": [{"title": "R", "start": "2020-05", "end": "2019-01"}]}])
    with pytest.raises(ContentError, match="before start"):
        load(write_yaml(tmp_path, data), today=TODAY)


def test_unknown_auto_stat_is_rejected(tmp_path):
    with pytest.raises(ContentError, match="unknown stat"):
        load(write_yaml(tmp_path, minimal(stats=[{"value": "auto_nope", "label": "x"}])), today=TODAY)


def test_find_todos_reports_locations():
    assert find_todos({"a": {"b": ["ok", "TODO fix"]}, "_private": "TODO"}) == ["a.b[1]"]
