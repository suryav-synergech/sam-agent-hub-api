import os
from pathlib import Path

from app.services.content_store import ContentStore
from app.services.skill_manager.skill_loader import SkillLoader

# Override with SKILL_TEST_CONTENT_DIR; defaults to the sibling sam-anthropic repo.
DEFAULT_CONTENT_DIR = Path(__file__).resolve().parents[2] / "sam-anthropic"


def test_skill_loader():
    store = ContentStore(os.environ.get("SKILL_TEST_CONTENT_DIR", str(DEFAULT_CONTENT_DIR)))

    loader = SkillLoader(store)

    skills = loader.load_all()

    print("Total skills discovered:", len(skills))

    for skill in skills:
        print(
            skill["id"],
            "->",
            skill["description"]
        )

    assert len(skills) > 0
