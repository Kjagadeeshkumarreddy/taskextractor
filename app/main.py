"""
FastAPI application entry point for AI Task Extraction (MEETFLOW-12).

Exposes:
  POST /api/meetings/{meeting_id}/extract-tasks

Wires together the full pipeline:
  validate input → preprocess → LLM extraction → post-process → store
"""

import logging
from datetime import datetime, timezone

from fastapi import FastAPI, Depends, HTTPException
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db, create_tables
from app.models.schemas import (
    TaskExtractionInput,
    TaskExtractionOutput,
    ExtractedTask,
)
from app.services.preprocessor import flatten_transcript, chunk_transcript
from app.services.llm_extractor import extract_tasks_from_llm
from app.services.postprocessor import postprocess_tasks
from app.services.storage import store_draft_tasks

# ── Logging ────────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

from fastapi.middleware.cors import CORSMiddleware

# ── App ────────────────────────────────────────────────────────────────────────

app = FastAPI(
    title="MeetFlow — AI Task Extraction",
    description="Extract actionable tasks from meeting transcripts using LLM (MEETFLOW-12).",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup():
    """Create database tables on startup (if DB is configured)."""
    logger.info("Creating database tables if they don't exist...")
    try:
        create_tables()
        logger.info("Database tables ready.")
    except Exception as e:
        logger.warning("Database initialization skipped: %s", e)


# ── Endpoint ───────────────────────────────────────────────────────────────────

@app.post(
    "/api/meetings/{meeting_id}/extract-tasks",
    response_model=TaskExtractionOutput,
    summary="Extract tasks from a meeting transcript",
    description=(
        "Analyzes a meeting transcript and extracts actionable draft tasks. "
        "Idempotent — calling again replaces previous draft tasks for this meeting."
    ),
)
def extract_tasks(
    meeting_id: str,
    payload: TaskExtractionInput,
    db: Session = Depends(get_db),
):
    """
    Full task extraction pipeline:
      1. Validate input
      2. Preprocess transcript into numbered lines
      3. Call LLM to extract tasks
      4. Post-process (name mapping, source anchoring, date resolution)
      5. Store draft tasks in database
    """
    settings = get_settings()

    # Validate meeting_id consistency
    if payload.meeting_id != meeting_id:
        raise HTTPException(
            status_code=400,
            detail=f"meeting_id in URL ({meeting_id}) does not match body ({payload.meeting_id})",
        )

    # Validate transcript is not empty (also enforced by Pydantic min_length=1)
    if not payload.transcript:
        raise HTTPException(status_code=400, detail="Transcript is empty")

    logger.info(
        "Starting task extraction for meeting %s (%d transcript chunks)",
        meeting_id, len(payload.transcript),
    )

    # ── Step 1: Preprocess ────────────────────────────────────────────────
    team_member_names = [m.name for m in payload.team_members]
    transcript_blocks = chunk_transcript(payload.transcript)

    logger.info(
        "Transcript preprocessed into %d block(s)", len(transcript_blocks),
    )

    # ── Step 2: LLM Extraction ────────────────────────────────────────────
    all_raw_tasks = []
    for block_text, offset in transcript_blocks:
        try:
            raw_tasks = extract_tasks_from_llm(
                meeting_date=payload.meeting_date,
                team_member_names=team_member_names,
                transcript_text=block_text,
            )
            # Adjust source_line_index by the block offset
            for task in raw_tasks:
                task.source_line_index += offset
            all_raw_tasks.extend(raw_tasks)
        except RuntimeError as e:
            logger.error("LLM extraction failed: %s", str(e))
            raise HTTPException(
                status_code=502,
                detail=f"LLM extraction failed: {str(e)}",
            )

    # Truncate total tasks
    if len(all_raw_tasks) > settings.MAX_TASKS_PER_MEETING:
        logger.warning(
            "Total extracted tasks (%d) exceeds limit (%d), truncating",
            len(all_raw_tasks), settings.MAX_TASKS_PER_MEETING,
        )
        all_raw_tasks = all_raw_tasks[: settings.MAX_TASKS_PER_MEETING]

    logger.info("LLM extracted %d raw tasks", len(all_raw_tasks))

    # ── Step 3 & 4: Post-Process ──────────────────────────────────────────
    processed_tasks: list[ExtractedTask] = postprocess_tasks(
        raw_tasks=all_raw_tasks,
        transcript=payload.transcript,
        team_members=payload.team_members,
        meeting_date=payload.meeting_date,
        project_id=payload.project_id,
    )

    logger.info(
        "Post-processed %d tasks (%d uncertain)",
        len(processed_tasks),
        sum(1 for t in processed_tasks if t.uncertain_flag),
    )

    # ── Step 5: Store ─────────────────────────────────────────────────────
    if db is not None:
        try:
            store_draft_tasks(
                db=db,
                meeting_id=meeting_id,
                project_id=payload.project_id,
                tasks=processed_tasks,
            )
        except Exception as e:
            logger.error("Failed to store draft tasks: %s", str(e))
            raise HTTPException(
                status_code=500,
                detail=f"Failed to store draft tasks: {str(e)}",
            )
    else:
        logger.info("No database configured — skipping task storage.")

    # ── Build response ────────────────────────────────────────────────────
    output = TaskExtractionOutput(
        meeting_id=meeting_id,
        tasks=processed_tasks,
        extracted_at=datetime.now(timezone.utc),
        model_used=settings.MODEL_NAME,
    )

    logger.info(
        "Task extraction complete for meeting %s: %d tasks",
        meeting_id, len(processed_tasks),
    )

    return output


# ── Health check ───────────────────────────────────────────────────────────────

@app.get("/health")
def health_check():
    """Simple health check endpoint."""
    return {"status": "ok", "service": "meetflow-task-extraction"}


if __name__ == "__main__":
    import uvicorn
    import os
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run("app.main:app", host="0.0.0.0", port=port)
