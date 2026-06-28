"""
Step 2: LLM Extraction via Groq (LLaMA 3.1 8B).

Builds the prompt per Section 6 of the design, calls Groq API, and parses
the JSON response into RawLLMTask objects.

Handles:
  - Malformed JSON (1 retry)
  - Rate limit with exponential backoff (max 3 attempts)
  - Empty array = valid success
  - Max 50 tasks truncation
"""

import json
import time
import logging
from datetime import date

from groq import Groq, RateLimitError, APIError

from app.models.schemas import RawLLMTask
from app.config import get_settings

logger = logging.getLogger(__name__)

# ── System prompt (static) ────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are an assistant that extracts actionable tasks from meeting transcripts.
Respond ONLY with a valid JSON array. No explanation. No markdown."""

# ── User prompt template ──────────────────────────────────────────────────────

USER_PROMPT_TEMPLATE = """MEETING DATE: {meeting_date}
TEAM MEMBERS: {team_members}

TRANSCRIPT:
{transcript_text}

Extract all action items. Return JSON array:
[
  {{
    "title": "string",
    "description": "string",
    "assignee_name": "string or null",
    "due_date": "YYYY-MM-DD or null",
    "dependencies": ["string"],
    "priority": "HIGH | MEDIUM | LOW | null",
    "section": "string",
    "tags": ["string"],
    "source_line_index": 0,
    "confidence": 0.9
  }}
]

Rules:
- Only extract explicit action items, not general discussion points
- description = a clear, detailed explanation of what needs to be done, based on the transcript context
- source_line_index = the line number [N] where the task was mentioned
- confidence = 1.0 if all fields are clear and explicit
- confidence < 0.7 if assignee or deadline was inferred
- confidence < 0.5 if the action item is ambiguous
- priority = must be uppercase "HIGH", "MEDIUM", "LOW" or null
- section = suggest a suitable project board section (e.g. "Recently assigned", "In Progress", "Backlog", "Design", "Development") or default to "Recently assigned"
- tags = a list of relevant technology or topic tags (e.g. ["backend", "auth", "frontend", "ui", "database", "testing", "design"])
- dependencies[] = titles of other tasks that must complete first
- Resolve relative dates using MEETING DATE above"""


def _build_user_prompt(
    meeting_date: date,
    team_member_names: list[str],
    transcript_text: str,
) -> str:
    """Build the user message for the LLM."""
    return USER_PROMPT_TEMPLATE.format(
        meeting_date=meeting_date.isoformat(),
        team_members=", ".join(team_member_names),
        transcript_text=transcript_text,
    )


def _parse_llm_response(raw_text: str) -> list[dict]:
    """
    Parse the LLM response as JSON array.
    Strips any markdown fences or preamble the model might add despite instructions.
    """
    text = raw_text.strip()

    # Strip markdown code fences if present
    if text.startswith("```"):
        # Remove opening fence (possibly ```json)
        first_newline = text.index("\n")
        text = text[first_newline + 1:]
    if text.endswith("```"):
        text = text[:-3].rstrip()

    return json.loads(text)


def extract_tasks_from_llm(
    meeting_date: date,
    team_member_names: list[str],
    transcript_text: str,
) -> list[RawLLMTask]:
    """
    Call Groq LLM to extract tasks from the preprocessed transcript.

    Returns a list of RawLLMTask objects.

    Raises:
        RuntimeError: If LLM returns malformed JSON after retry, or all
                      rate-limit retries are exhausted.
    """
    settings = get_settings()
    client = Groq(api_key=settings.GROQ_API_KEY)

    user_prompt = _build_user_prompt(meeting_date, team_member_names, transcript_text)

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    # ── Call with retry logic ─────────────────────────────────────────────
    last_error = None
    for attempt in range(settings.LLM_MAX_RETRIES):
        try:
            response = client.chat.completions.create(
                model=settings.MODEL_NAME,
                messages=messages,
                temperature=settings.MODEL_TEMPERATURE,
                max_tokens=4096,
            )
            raw_text = response.choices[0].message.content

            # Try parsing JSON
            try:
                parsed = _parse_llm_response(raw_text)
            except (json.JSONDecodeError, ValueError) as e:
                if attempt == 0:
                    logger.warning(
                        "LLM returned malformed JSON (attempt %d), retrying: %s",
                        attempt + 1, str(e),
                    )
                    continue  # retry once for malformed JSON
                raise RuntimeError(
                    f"LLM returned malformed JSON after retry: {str(e)}"
                ) from e

            # Validate and convert to RawLLMTask objects
            if not isinstance(parsed, list):
                raise RuntimeError(f"LLM response is not a JSON array: {type(parsed)}")

            tasks = []
            for item in parsed:
                try:
                    tasks.append(RawLLMTask(**item))
                except Exception as e:
                    logger.warning("Skipping malformed task item: %s — %s", item, str(e))

            # Truncate to max tasks
            if len(tasks) > settings.MAX_TASKS_PER_MEETING:
                logger.warning(
                    "LLM returned %d tasks, truncating to %d",
                    len(tasks), settings.MAX_TASKS_PER_MEETING,
                )
                tasks = tasks[: settings.MAX_TASKS_PER_MEETING]

            return tasks

        except RateLimitError as e:
            last_error = e
            delay = settings.LLM_RETRY_BASE_DELAY * (2 ** attempt)
            logger.warning(
                "Groq rate limit hit (attempt %d/%d), retrying in %.1fs",
                attempt + 1, settings.LLM_MAX_RETRIES, delay,
            )
            time.sleep(delay)

        except APIError as e:
            last_error = e
            logger.error("Groq API error: %s", str(e))
            raise RuntimeError(f"Groq API error: {str(e)}") from e

    raise RuntimeError(
        f"All {settings.LLM_MAX_RETRIES} Groq retries exhausted. Last error: {last_error}"
    )
