"""clarifier tests, fake gateway so no network is needed."""

from __future__ import annotations

from harness.clarifier.engine import ClarifierEngine, parse_question_json, parse_spec_json
from harness.clarifier.repository import create_task, finish_task, load_history, save_answer, save_question
from harness.clarifier.spec import task_tree_to_json
from harness.clarifier.types import ConversationTurn
from harness.db import init_db


def test_parse_plain_json():
    # normal llm reply with needs_more=true becomes a question
    raw = '{"question": "which db?", "reasoning": "storage matters", "options": ["sqlite", "pg"], "needs_more": true}'
    question = parse_question_json(raw, 0)
    assert question is not None
    assert question.question_text == "which db?"
    assert question.options == ["sqlite", "pg"]


def test_parse_done_returns_none():
    # needs_more=false means interview is complete
    raw = '{"question": "", "reasoning": "", "options": [], "needs_more": false}'
    assert parse_question_json(raw, 1) is None


def test_parse_fenced_json():
    # models wrap json in fences, parser should still cope
    raw = '```json\n{"question": "cli or http?", "reasoning": "x", "options": [], "needs_more": true}\n```'
    assert parse_question_json(raw, 2) is not None


def test_offline_engine_stops_at_cap():
    # offline rotation ends, never loops forever
    engine = ClarifierEngine(gateway=None, offline=True, max_steps=3)
    turns: list[ConversationTurn] = []
    for _ in range(5):
        question = engine.next_question("demo goal", turns)
        if question is None:
            break
        turns.append(
            ConversationTurn(
                step_index=question.step_index,
                question_text=question.question_text,
                answer_text="whatever",
            )
        )
    assert 1 <= len(turns) <= 3


def test_template_spec_mentions_answers():
    # fallback spec must include user words so it feels personal
    engine = ClarifierEngine(gateway=None, offline=True)
    turns = [ConversationTurn(step_index=0, question_text="which lang?", answer_text="python")]
    spec = engine.build_spec("demo", "demo goal", turns)
    assert "python" in spec.spec_markdown
    assert len(spec.task_tree) >= 2
    assert "t1" in task_tree_to_json(spec)


def test_repository_roundtrip(tmp_path):
    # questions + answers survive sqlite, history comes back ordered
    db = tmp_path / "h.db"
    init_db(db)
    task_id, _ = create_task(db, "demo project")
    save_question(db, task_id, 0, "which db?", "storage", ["sqlite"])
    save_answer(db, task_id, 0, "sqlite")
    history = load_history(db, task_id)
    assert len(history) == 1
    assert history[0].answer_text == "sqlite"
    spec = ClarifierEngine(gateway=None, offline=True).build_spec("demo", "goal", history)
    finish_task(db, task_id, spec)
    assert load_history(db, task_id)[0].question_text == "which db?"


def test_parse_spec_json_ok():
    # final spec call parses markdown + tasks
    raw = '{"spec_markdown": "# hi", "tasks": [{"id": "t1", "title": "do it", "depends_on": []}]}'
    spec = parse_spec_json(raw, "hi")
    assert spec is not None
    assert spec.task_tree[0].id == "t1"
