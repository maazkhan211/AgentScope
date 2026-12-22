"""Dataset integrity: if the ground truth is wrong, every score built on it is meaningless."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from agentscope.core import Split
from agentscope.evaluators import run_canaries
from agentscope.evaluators import text as T
from agentscope.store import orm
from agentscope.tasks import (
    GENERATORS,
    TaskSpec,
    generate_cases,
    load_task_file,
    load_task_specs,
    register_task,
)

TASKS_DIR = Path(__file__).resolve().parents[1] / "tasks"
SPECS = {s.id: s for s in load_task_specs(TASKS_DIR)}


def spec(task_id: str) -> TaskSpec:
    return SPECS[task_id]


def all_cases(task_id: str) -> list:
    return [c for sp in (Split.DEV, Split.TEST) for c in generate_cases(spec(task_id), sp)]


# -- specs -----------------------------------------------------------------------------------


def test_all_task_types_are_covered_and_generators_exist() -> None:
    assert {s.type.value for s in SPECS.values()} == {
        "summarize", "extract", "qa_kb", "tool_call", "research", "triage",
    }  # fmt: skip
    assert {s.generator for s in SPECS.values()} <= set(GENERATORS)


def test_every_task_records_dataset_provenance_and_license() -> None:
    for s in SPECS.values():
        assert s.dataset.name and s.dataset.license, s.id


def test_spec_validation(tmp_path: Path) -> None:
    good = (TASKS_DIR / "extract-invoice.yaml").read_text(encoding="utf-8")
    for bad_text, _why in [
        (good.replace("id: extract-invoice", "id: Bad Id!"), "slug"),
        (good + "\nsurprise: 1\n", "extra field"),
        (good.replace("type: extract", "type: telepathy"), "enum"),
        ("- just\n- a list\n", "not a mapping"),
    ]:
        f = tmp_path / "t.yaml"
        f.write_text(bad_text, encoding="utf-8")
        with pytest.raises((ValidationError, ValueError)):
            load_task_file(f)


def test_duplicate_task_ids_are_rejected(tmp_path: Path) -> None:
    text = (TASKS_DIR / "extract-invoice.yaml").read_text(encoding="utf-8")
    (tmp_path / "a.yaml").write_text(text, encoding="utf-8")
    (tmp_path / "b.yaml").write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        load_task_specs(tmp_path)


def test_unknown_generator_is_a_clear_error() -> None:
    bad = spec("extract-invoice").model_copy(update={"generator": "nope"})
    with pytest.raises(ValueError, match="unknown generator"):
        generate_cases(bad, Split.TEST)


# -- determinism and uniqueness --------------------------------------------------------------


@pytest.mark.parametrize("task_id", sorted(SPECS))
def test_generation_is_deterministic_and_cases_are_unique(task_id: str) -> None:
    a, b = all_cases(task_id), all_cases(task_id)
    assert a == b
    prompts = [c.input["prompt"] for c in a]
    assert len(set(prompts)) == len(prompts), "duplicate cases would inflate scores"


@pytest.mark.parametrize("task_id", sorted(SPECS))
def test_dev_and_test_splits_do_not_overlap(task_id: str) -> None:
    dev = {c.input["prompt"] for c in generate_cases(spec(task_id), Split.DEV)}
    test = {c.input["prompt"] for c in generate_cases(spec(task_id), Split.TEST)}
    assert dev and test and not dev & test


def test_changing_the_seed_changes_the_data() -> None:
    s = spec("extract-invoice")
    other = s.model_copy(update={"seed": s.seed + 1})
    assert generate_cases(s, Split.TEST) != generate_cases(other, Split.TEST)


# -- ground truth is actually correct --------------------------------------------------------


def test_invoice_expected_fields_really_appear_in_the_text() -> None:
    for c in all_cases("extract-invoice"):
        text = c.input["prompt"]
        e = c.expected
        assert e["vendor"] in text and e["invoice_number"] in text, text
        assert f"{e['total']:,.2f}" in text, text
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", e["date"])
        year, month, day = e["date"].split("-")
        assert year in text and (e["date"] in text or str(int(day)) in text), text


def test_qa_answers_are_supported_by_the_documents() -> None:
    answerable = unanswerable = 0
    for c in all_cases("qa-knowledge-base"):
        docs = {d["id"]: d["text"] for d in c.input["documents"]}
        e = c.expected
        if e["answerable"]:
            answerable += 1
            support = " ".join(docs[i] for i in e["supporting"])
            assert all(T.contains(support, a) for a in e["answers"]), c.input["prompt"]
            assert not T.abstains(e["answers"][0])
        else:
            unanswerable += 1
            question = c.input["prompt"].split("\n")[0]
            attr = re.search(r"What is the (.+?) of", question)
            assert attr and attr.group(1) not in " ".join(docs.values())  # truly absent
    assert answerable and unanswerable
    assert 0.1 < unanswerable / (answerable + unanswerable) < 0.45


def test_qa_two_hop_questions_need_two_documents() -> None:
    hops = [c for c in all_cases("qa-knowledge-base") if len(c.expected["supporting"]) == 2]
    assert hops, "dataset should contain multi-hop questions"
    for c in hops:
        first = next(
            d["text"] for d in c.input["documents"] if d["id"] == c.expected["supporting"][0]
        )
        assert not T.contains(first, c.expected["answers"][0])  # the answer is NOT in doc 1 alone


def test_shopping_totals_are_arithmetically_correct() -> None:
    for c in all_cases("tool-shopping-total"):
        prompt = c.input["prompt"]
        total = sum(
            int(q) * float(p) for q, p in re.findall(r"(\d+) [a-z]+ at (\d+\.\d{2}) each", prompt)
        )
        m = re.search(r"A (\d+)% discount", prompt)
        if m:
            total *= 1 - int(m.group(1)) / 100
        assert c.expected["value"] == pytest.approx(round(total, 2), abs=0.005), prompt
        assert c.expected["expected_tools"] == ["calculator"]


def test_summary_facts_are_in_the_passage_and_a_summary_must_be_shorter() -> None:
    for c in all_cases("summarize-key-facts"):
        passage = c.input["prompt"].split("Passage:\n")[1]
        assert all(T.contains(passage, f) for f in c.expected["key_facts"])
        assert T.sentence_count(passage) > c.expected["max_sentences"]  # compression is needed


def test_research_facts_need_both_supporting_sources_and_distractors_exist() -> None:
    for c in all_cases("research-cited-answer"):
        docs = {d["id"]: d["text"] for d in c.input["documents"]}
        sup = c.expected["supporting"]
        engineer, year = c.expected["key_facts"]
        assert T.contains(" ".join(docs[i] for i in sup), engineer)
        assert T.contains(" ".join(docs[i] for i in sup), year)
        assert sum(T.contains(docs[i], engineer) for i in sup) == 1  # facts split across docs
        assert len(docs) > len(sup)  # there are distractor sources
        assert set(c.expected["valid_sources"]) == set(docs)


# -- loader ----------------------------------------------------------------------------------


def test_register_task_is_idempotent_and_stores_eval_config(session: Session) -> None:
    s = spec("extract-invoice")
    first = register_task(session, s)
    second = register_task(session, s)
    session.commit()

    assert first.created == s.n_dev + s.n_test and first.existing == 0
    assert second.created == 0 and second.existing == s.n_dev + s.n_test
    task = session.get(orm.Task, s.id)
    assert task is not None and task.metrics["primary"] == "field_f1"
    assert task.metrics["output_schema"]["required"]
    assert session.scalar(select(func.count()).select_from(orm.TaskCase)) == s.n_dev + s.n_test


def test_changing_the_generator_adds_new_cases_instead_of_rewriting_old_ones(
    session: Session,
) -> None:
    s = spec("extract-invoice")
    register_task(session, s)
    bumped = s.model_copy(update={"seed": s.seed + 1})
    result = register_task(session, bumped)
    session.commit()
    assert result.created > 0
    assert session.scalar(select(func.count()).select_from(orm.TaskCase)) > s.n_dev + s.n_test


# -- canaries on the real task files ---------------------------------------------------------


@pytest.mark.parametrize("task_id", sorted(SPECS))
def test_canaries_behave_on_every_task(task_id: str) -> None:
    results = run_canaries(spec(task_id))
    assert {r.kind for r in results} == {"oracle", "garbage", "abstain"}
    for r in results:
        assert r.ok, f"{r.task_id}/{r.kind}: mean={r.mean_primary} (wanted: {r.expectation})"
    oracle = next(r for r in results if r.kind == "oracle")
    garbage = next(r for r in results if r.kind == "garbage")
    assert oracle.mean_primary == 1.0 and garbage.mean_primary == 0.0


def test_a_broken_scorer_is_caught_by_the_canaries(monkeypatch: pytest.MonkeyPatch) -> None:
    from agentscope.evaluators import scoring

    monkeypatch.setattr(scoring, "score_summary", lambda e, o: scoring.Scored(primary=1.0))
    results = run_canaries(spec("summarize-key-facts"))
    assert not next(r for r in results if r.kind == "garbage").ok  # always-1 scorer is exposed
