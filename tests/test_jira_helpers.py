"""Jira helpers that do not call Jira (key rules, ADF text, FR parsing)."""

import pytest

from app.services import jira_service
from app.services.jira_service import adf_to_text, jira_description, text_to_adf
from app.services.jira_sync_service import extract_functional_requirements


# ---------- project key from the PRD title ----------

def test_project_key_from_title(monkeypatch):
    monkeypatch.setattr(jira_service, "_project_exists", lambda key: False)
    assert jira_service._make_project_key("Library Book Reservation App", "abc") == "LBRA"


def test_project_key_adds_number_when_taken(monkeypatch):
    taken = {"CERA", "CERA2"}
    monkeypatch.setattr(jira_service, "_project_exists", lambda key: key in taken)
    assert jira_service._make_project_key("Campus Event Registration App", "abc") == "CERA3"


def test_project_key_short_title(monkeypatch):
    monkeypatch.setattr(jira_service, "_project_exists", lambda key: False)
    key = jira_service._make_project_key("Gym", "abc")
    assert key.isalnum() and key[0].isalpha() and len(key) >= 2


def test_project_key_is_valid_for_jira(monkeypatch):
    monkeypatch.setattr(jira_service, "_project_exists", lambda key: False)
    key = jira_service._make_project_key("A very long title with many many words here", "abc")
    assert key.isupper() and key.isalnum() and len(key) <= 10


# ---------- ADF (Jira rich text) ----------

def test_text_to_adf_and_back():
    adf = text_to_adf("First line\n\nSecond line")
    assert adf["type"] == "doc"
    assert len(adf["content"]) == 2
    assert adf_to_text(adf).split() == ["First", "line", "Second", "line"]


def test_text_to_adf_empty_text():
    adf = text_to_adf("")
    assert adf["content"][0]["content"][0]["text"] == "-"


def test_adf_mention_and_break():
    adf = {
        "type": "doc",
        "content": [
            {
                "type": "paragraph",
                "content": [
                    {"type": "mention", "attrs": {"text": "@Amar"}},
                    {"type": "text", "text": " please check"},
                    {"type": "hardBreak"},
                    {"type": "text", "text": "thanks"},
                ],
            }
        ],
    }
    assert adf_to_text(adf).strip() == "@Amar please check\nthanks"


def test_jira_description_default_text():
    adf = jira_description(None)
    assert adf["content"][0]["content"][0]["text"] == "No description"


# ---------- functional requirements from the PRD ----------

def test_extract_functional_requirements():
    prd = {
        "functional_requirements": [
            {"id": "FR-1", "title": "Book reservation", "description": "Reserve a book"},
            {"requirement_id": "FR-2", "name": "Notifications"},
        ]
    }
    frs = extract_functional_requirements(prd)
    assert frs == [
        {"id": "FR-1", "title": "Book reservation", "description": "Reserve a book"},
        {"id": "FR-2", "title": "Notifications", "description": ""},
    ]


def test_extract_functional_requirements_missing_title():
    with pytest.raises(ValueError):
        extract_functional_requirements({"functional_requirements": [{"id": "FR-1"}]})


def test_extract_functional_requirements_not_a_list():
    with pytest.raises(ValueError):
        extract_functional_requirements({"functional_requirements": "FR-1"})
