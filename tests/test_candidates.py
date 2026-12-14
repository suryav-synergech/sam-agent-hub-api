from app.models.program import Program
from app.services import program_service as ps
from app.services.submission_service import practice_group_of

P = [
    Program(id="a", name="A", practiceGroup="casualty"),
    Program(id="b", name="B", practiceGroup="property"),
    Program(id="c", name="C"),
]


def test_narrows_to_same_group():
    progs, narrowed = ps.candidates_for_group(P, "casualty")
    assert [p.id for p in progs] == ["a"] and narrowed


def test_falls_back_to_all_when_group_missing_or_unknown():
    for g in (None, "marine"):
        progs, narrowed = ps.candidates_for_group(P, g)
        assert len(progs) == 3 and not narrowed


def test_practice_group_of():
    assert practice_group_of({"CorePracticeFields": {"PracticeGroup": " Casualty "}}) == "casualty"
    assert practice_group_of({"PracticeGroup": "Property"}) == "property"
    assert practice_group_of({}, {"practice_group": "Marine"}) == "marine"
    assert practice_group_of([1, 2]) is None
