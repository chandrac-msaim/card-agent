"""uv run pytest test_skills.py -q"""
import re

import pytest

import skills


def test_every_skill_is_complete():
    assert set(skills.ALL) == {"held-payment", "dispute-charge", "lost-card"}
    for name, (description, body) in skills.ALL.items():
        assert description and "search_policy" in body, name


def test_catalog_is_short_and_has_no_steps():
    assert len(skills.catalog()) < 600
    assert "search_policy" not in skills.catalog()


def test_skills_do_not_copy_policy_numbers():
    """Limits belong in the policies. A copy here would go out of date."""
    for name, (_, body) in skills.ALL.items():
        assert not re.search(r"\d+ (days|minutes)|\$\d", body), name


@pytest.mark.parametrize("name", ["../agent", "held-payment/../../.env", "", "unknown"])
def test_only_known_skills_can_be_loaded(name):
    assert skills.load_skill.invoke({"name": name}).startswith("No such skill")
