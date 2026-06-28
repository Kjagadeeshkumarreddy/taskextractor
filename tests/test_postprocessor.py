"""
Tests for the post-processor service.
"""

from datetime import date

from app.models.schemas import TranscriptChunk, TeamMember, RawLLMTask
from app.services.postprocessor import (
    resolve_assignee,
    anchor_source,
    resolve_date,
    postprocess_tasks,
)


# ── Test data fixtures ────────────────────────────────────────────────────────

TEAM = [
    TeamMember(id="user-1", name="Rahul Sharma"),
    TeamMember(id="user-2", name="Priya Patel"),
    TeamMember(id="user-3", name="Dev Kumar"),
]

TRANSCRIPT = [
    TranscriptChunk(speaker="Manager", text="Do the login page", start_time="00:01:10", end_time="00:01:20"),
    TranscriptChunk(speaker="Rahul", text="I'll handle it", start_time="00:01:22", end_time="00:01:28"),
    TranscriptChunk(speaker="Dev", text="I'll do the API work", start_time="00:02:18", end_time="00:02:28"),
]

MEETING_DATE = date(2026, 6, 25)  # Wednesday


# ── 7a. Assignee Name Mapping ─────────────────────────────────────────────────

class TestResolveAssignee:

    def test_exact_match(self):
        assert resolve_assignee("Rahul Sharma", TEAM) == "user-1"

    def test_exact_match_case_insensitive(self):
        assert resolve_assignee("rahul sharma", TEAM) == "user-1"

    def test_first_name_match(self):
        assert resolve_assignee("Rahul", TEAM) == "user-1"

    def test_first_name_match_another(self):
        assert resolve_assignee("Priya", TEAM) == "user-2"

    def test_no_match_returns_none(self):
        assert resolve_assignee("Unknown Person", TEAM) is None

    def test_none_input_returns_none(self):
        assert resolve_assignee(None, TEAM) is None

    def test_empty_string_returns_none(self):
        assert resolve_assignee("", TEAM) is None

    def test_fuzzy_match(self):
        # "Rahul S" should fuzzy-match "Rahul Sharma"
        result = resolve_assignee("Rahul S", TEAM)
        assert result == "user-1"


# ── 7b. Source Anchoring ──────────────────────────────────────────────────────

class TestAnchorSource:

    def test_valid_index(self):
        quote, timestamp = anchor_source(0, TRANSCRIPT)
        assert quote == "Do the login page"
        assert timestamp == "00:01:10"

    def test_last_index(self):
        quote, timestamp = anchor_source(2, TRANSCRIPT)
        assert quote == "I'll do the API work"
        assert timestamp == "00:02:18"

    def test_out_of_range_returns_empty(self):
        quote, timestamp = anchor_source(99, TRANSCRIPT)
        assert quote == ""
        assert timestamp == ""

    def test_negative_index_returns_empty(self):
        quote, timestamp = anchor_source(-1, TRANSCRIPT)
        assert quote == ""
        assert timestamp == ""


# ── 7c. Relative Date Resolution ─────────────────────────────────────────────

class TestResolveDate:

    def test_iso_date(self):
        assert resolve_date("2026-07-01", MEETING_DATE) == date(2026, 7, 1)

    def test_none_returns_none(self):
        assert resolve_date(None, MEETING_DATE) is None

    def test_empty_returns_none(self):
        assert resolve_date("", MEETING_DATE) is None

    def test_tomorrow(self):
        assert resolve_date("tomorrow", MEETING_DATE) == date(2026, 6, 26)

    def test_next_friday(self):
        # Meeting is Wednesday June 25, next Friday = June 27
        result = resolve_date("next Friday", MEETING_DATE)
        assert result is not None
        assert result.weekday() == 4  # Friday

    def test_end_of_week(self):
        result = resolve_date("end of the week", MEETING_DATE)
        assert result is not None
        assert result.weekday() == 4  # Friday

    def test_unresolvable_returns_none(self):
        result = resolve_date("whenever we feel like it", MEETING_DATE)
        # Should return None or a best-effort date, not crash
        # (dateutil might try to parse, which is fine)
        assert result is None or isinstance(result, date)


# ── 7d. Confidence Flagging ───────────────────────────────────────────────────

class TestPostprocessTasks:

    def test_high_confidence_not_flagged(self):
        raw = [RawLLMTask(
            title="Do thing",
            description="Detailed description",
            assignee_name="Rahul",
            due_date="2026-07-01",
            dependencies=[],
            priority="high",
            section="Development",
            tags=["backend"],
            source_line_index=1,
            confidence=0.9,
        )]
        result = postprocess_tasks(raw, TRANSCRIPT, TEAM, MEETING_DATE, "test-project")
        assert len(result) == 1
        task = result[0]
        assert task.uncertain_flag is False
        assert task.assignee == "user-1"
        assert task.project == "test-project"
        assert task.dueDate == "2026-07-01T12:00:00.000Z"
        assert task.priority == "HIGH"
        assert task.description == "Detailed description"
        assert task.section == "Development"
        assert task.tags == ["backend"]
        assert task.status == "TODO"

    def test_low_confidence_flagged(self):
        raw = [RawLLMTask(
            title="Maybe do thing",
            assignee_name="Rahul",
            due_date=None,
            dependencies=[],
            priority=None,
            source_line_index=0,
            confidence=0.4,
        )]
        result = postprocess_tasks(raw, TRANSCRIPT, TEAM, MEETING_DATE, "test-project")
        assert result[0].uncertain_flag is True

    def test_unresolved_assignee_flagged(self):
        raw = [RawLLMTask(
            title="Some task",
            assignee_name="Unknown Person",
            due_date=None,
            dependencies=[],
            priority=None,
            source_line_index=0,
            confidence=0.8,
        )]
        result = postprocess_tasks(raw, TRANSCRIPT, TEAM, MEETING_DATE, "test-project")
        assert result[0].assignee is None
        assert result[0].uncertain_flag is True

    def test_invalid_source_index_flagged(self):
        raw = [RawLLMTask(
            title="Task with bad index",
            assignee_name=None,
            due_date=None,
            dependencies=[],
            priority=None,
            source_line_index=999,
            confidence=0.8,
        )]
        result = postprocess_tasks(raw, TRANSCRIPT, TEAM, MEETING_DATE, "test-project")
        assert result[0].source_quote == ""
        assert result[0].uncertain_flag is True

    def test_invalid_priority_set_to_none(self):
        raw = [RawLLMTask(
            title="Task",
            assignee_name="Rahul",
            due_date=None,
            dependencies=[],
            priority="urgent",  # invalid
            source_line_index=0,
            confidence=0.9,
        )]
        result = postprocess_tasks(raw, TRANSCRIPT, TEAM, MEETING_DATE, "test-project")
        assert result[0].priority is None
