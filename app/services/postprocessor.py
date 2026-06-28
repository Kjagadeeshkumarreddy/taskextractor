"""
Steps 3 & 4: Post-process raw LLM output into fully enriched ExtractedTask objects.

Implements:
  7a. Assignee name mapping (exact → first name → fuzzy → null)
  7b. Source anchoring (line index → source_quote + source_timestamp)
  7c. Relative date resolution (fallback with python-dateutil)
  7d. Confidence split (uncertain_flag = confidence < 0.6)
"""

import logging
from datetime import date, timedelta
from typing import Optional

from dateutil import parser as dateutil_parser
from dateutil.relativedelta import relativedelta, MO, TU, WE, TH, FR, SA, SU
from thefuzz import fuzz

from app.models.schemas import (
    TranscriptChunk,
    TeamMember,
    RawLLMTask,
    ExtractedTask,
)

logger = logging.getLogger(__name__)

# Weekday name → dateutil constant mapping
_WEEKDAY_MAP = {
    "monday": MO, "tuesday": TU, "wednesday": WE,
    "thursday": TH, "friday": FR, "saturday": SA, "sunday": SU,
}

# Minimum fuzz ratio for a fuzzy match to count
_FUZZY_THRESHOLD = 70


# ── 7a. Assignee Name Mapping ─────────────────────────────────────────────────

def resolve_assignee(
    assignee_name: Optional[str],
    team_members: list[TeamMember],
) -> Optional[str]:
    """
    Map an assignee name from the transcript to a team member ID.

    Priority:
      1. Exact match (case-insensitive)
      2. First name match — "Rahul" matches "Rahul Sharma"
      3. Fuzzy match above threshold
      4. None (unresolved)
    """
    if not assignee_name:
        return None

    name_lower = assignee_name.strip().lower()

    # 1. Exact match
    for member in team_members:
        if member.name.lower() == name_lower:
            return member.id

    # 2. First name match
    for member in team_members:
        first_name = member.name.split()[0].lower()
        if first_name == name_lower:
            return member.id

    # 3. Fuzzy match
    best_score = 0
    best_id = None
    for member in team_members:
        score = fuzz.partial_ratio(name_lower, member.name.lower())
        if score > best_score:
            best_score = score
            best_id = member.id

    if best_score >= _FUZZY_THRESHOLD:
        return best_id

    # 4. No match
    logger.info("Could not resolve assignee '%s' to any team member", assignee_name)
    return None


# ── 7b. Source Anchoring ──────────────────────────────────────────────────────

def anchor_source(
    source_line_index: int,
    transcript: list[TranscriptChunk],
) -> tuple[str, str]:
    """
    Look up the original TranscriptChunk by line index.

    Returns:
        (source_quote, source_timestamp)
    """
    if 0 <= source_line_index < len(transcript):
        chunk = transcript[source_line_index]
        return chunk.text, chunk.start_time
    else:
        logger.warning(
            "Source line index %d out of range (0-%d), flagging as uncertain",
            source_line_index, len(transcript) - 1,
        )
        return "", ""


# ── 7c. Relative Date Resolution ─────────────────────────────────────────────

def resolve_date(
    raw_date: Optional[str],
    meeting_date: date,
) -> Optional[date]:
    """
    Parse a date string. If the LLM already resolved it to YYYY-MM-DD, parse directly.
    If it's a relative expression (e.g., "next Friday"), resolve using meeting_date.
    """
    if not raw_date:
        return None

    raw = raw_date.strip()

    # Try ISO format first (YYYY-MM-DD)
    try:
        return date.fromisoformat(raw)
    except ValueError:
        pass

    # Handle relative expressions
    raw_lower = raw.lower()

    # "tomorrow"
    if "tomorrow" in raw_lower:
        return meeting_date + timedelta(days=1)

    # "next <weekday>"
    for day_name, day_const in _WEEKDAY_MAP.items():
        if day_name in raw_lower:
            # Find next occurrence of this weekday after meeting_date
            target = meeting_date + relativedelta(weekday=day_const(+1))
            # If "next" is mentioned and target == meeting_date, push to following week
            if "next" in raw_lower and target == meeting_date:
                target += timedelta(weeks=1)
            return target

    # "end of week" → next Friday
    if "end of week" in raw_lower or "end of the week" in raw_lower:
        return meeting_date + relativedelta(weekday=FR(+1))

    # "end of month"
    if "end of month" in raw_lower or "end of the month" in raw_lower:
        next_month = meeting_date + relativedelta(months=1)
        return next_month.replace(day=1) - timedelta(days=1)

    # "in X days"
    if "in" in raw_lower and "day" in raw_lower:
        try:
            parts = raw_lower.split()
            idx = parts.index("in")
            num = int(parts[idx + 1])
            return meeting_date + timedelta(days=num)
        except (ValueError, IndexError):
            pass

    # Last resort: try dateutil parser
    try:
        parsed = dateutil_parser.parse(raw, default=meeting_date)
        return parsed.date()
    except (ValueError, dateutil_parser.ParserError):
        logger.warning("Could not parse date '%s', returning None", raw_date)
        return None


# ── Main Post-Processor ───────────────────────────────────────────────────────

def postprocess_tasks(
    raw_tasks: list[RawLLMTask],
    transcript: list[TranscriptChunk],
    team_members: list[TeamMember],
    meeting_date: date,
    project_id: str,
) -> list[ExtractedTask]:
    """
    Take raw LLM output and produce fully enriched ExtractedTask objects.
    Applies all post-processing rules from Section 7 of the design.
    """
    results: list[ExtractedTask] = []

    for raw in raw_tasks:
        # 7a: Assignee mapping
        assignee_id = resolve_assignee(raw.assignee_name, team_members)

        # 7b: Source anchoring
        source_quote, source_timestamp = anchor_source(
            raw.source_line_index, transcript
        )

        # 7c: Date resolution
        due_date_obj = resolve_date(raw.due_date, meeting_date)
        due_date_str = None
        if due_date_obj:
            due_date_str = f"{due_date_obj.isoformat()}T12:00:00.000Z"

        # 7d: Confidence flagging
        uncertain = raw.confidence < 0.6

        # Additional uncertainty: unresolved assignee or missing source
        if raw.assignee_name and assignee_id is None:
            uncertain = True
        if source_quote == "" and source_timestamp == "":
            uncertain = True

        # Validate and normalize priority value to uppercase
        priority = raw.priority.upper() if raw.priority else None
        if priority and priority not in ("HIGH", "MEDIUM", "LOW"):
            priority = None

        task = ExtractedTask(
            title=raw.title,
            project=project_id,
            description=raw.description,
            status="TODO",
            priority=priority,
            assignee=assignee_id,
            dueDate=due_date_str,
            section=raw.section or "Recently assigned",
            tags=raw.tags or [],
            
            # Curation metadata
            assignee_name=raw.assignee_name,
            dependencies=raw.dependencies,
            source_quote=source_quote,
            source_timestamp=source_timestamp,
            confidence=raw.confidence,
            uncertain_flag=uncertain,
        )
        results.append(task)

    return results
