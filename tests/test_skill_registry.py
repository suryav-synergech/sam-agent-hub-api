import os
from pathlib import Path

from app.services.content_store import ContentStore
from app.services.skill_manager.skill_loader import SkillLoader
from app.services.skill_manager.skill_registry import SkillRegistry

# Override with SKILL_TEST_CONTENT_DIR; defaults to the sibling sam-anthropic repo.
DEFAULT_CONTENT_DIR = Path(__file__).resolve().parents[2] / "sam-anthropic"


def test_skill_registry():

    store = ContentStore(os.environ.get("SKILL_TEST_CONTENT_DIR", str(DEFAULT_CONTENT_DIR)))

    loader = SkillLoader(store)

    registry = SkillRegistry(loader)

    count = registry.refresh()

    print("\nTotal registered skills:", count)

    assert count == 6

    skills = registry.list_skills()

    for skill in skills:
        print(skill["id"], "->", skill["name"])

    result = registry.search("Westcor")

    print("\nWestcor search results:", len(result))

    assert len(result) == 2

    skill = registry.get_skill(
        "westcor-title-underwriting-match"
    )

    assert skill is not None
    assert skill["instructions"]

