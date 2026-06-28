"""
Step 5: Persist draft tasks to the database.

Implements idempotent behavior — deletes previous draft tasks for a meeting
before inserting new ones (per Section 8 of the design: re-triggering replaces).
"""

import logging
from datetime import datetime
from sqlalchemy.orm import Session

from app.models.schemas import ExtractedTask
from app.models.database import DraftTask

logger = logging.getLogger(__name__)


def store_draft_tasks(
    db: Session,
    meeting_id: str,
    project_id: str,
    tasks: list[ExtractedTask],
) -> list[DraftTask]:
    """
    Persist extracted tasks as draft tasks in the database.

    Idempotent: deletes all existing draft tasks for this meeting_id first,
    then inserts the new batch.

    Returns the list of created DraftTask ORM objects.
    """
    # Delete previous drafts for this meeting (idempotent)
    deleted_count = (
        db.query(DraftTask)
        .filter(DraftTask.meeting_id == meeting_id)
        .delete(synchronize_session="fetch")
    )
    if deleted_count > 0:
        logger.info(
            "Deleted %d previous draft tasks for meeting %s",
            deleted_count, meeting_id,
        )

    # Insert new draft tasks
    db_tasks: list[DraftTask] = []
    for task in tasks:
        # Convert dueDate string back to datetime object for DB column
        db_due_date = None
        if task.dueDate:
            try:
                db_due_date = datetime.fromisoformat(task.dueDate.replace("Z", "+00:00"))
            except ValueError:
                logger.warning("Could not parse task.dueDate '%s' for database", task.dueDate)

        db_task = DraftTask(
            meeting_id=meeting_id,
            project=task.project,  # renamed project_id -> project
            title=task.title,
            description=task.description,  # NEW
            status=task.status,  # NEW (task status "TODO")
            priority=task.priority,  # Uppercase string
            assignee=task.assignee,  # renamed assignee_id -> assignee
            assignee_name=task.assignee_name,
            dueDate=db_due_date,  # renamed due_date -> dueDate (DateTime)
            section=task.section,  # NEW
            tags=task.tags,  # NEW
            dependencies=task.dependencies,
            source_quote=task.source_quote,
            source_timestamp=task.source_timestamp,
            confidence=task.confidence,
            uncertain_flag=task.uncertain_flag,
            curation_status="pending",  # renamed status -> curation_status
        )
        db.add(db_task)
        db_tasks.append(db_task)

    db.commit()

    # Refresh to get generated fields (id, created_at, etc.)
    for db_task in db_tasks:
        db.refresh(db_task)

    logger.info(
        "Stored %d draft tasks for meeting %s",
        len(db_tasks), meeting_id,
    )
    return db_tasks
