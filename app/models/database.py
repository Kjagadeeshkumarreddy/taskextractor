"""
SQLAlchemy model for the draft_tasks table.
Matches Section 9 of the design document.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Column, String, Text, Float, Boolean, DateTime, JSON
)
from sqlalchemy.dialects.postgresql import UUID

from app.db import Base


class DraftTask(Base):
    """Draft task extracted from a meeting transcript."""

    __tablename__ = "draft_tasks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    meeting_id = Column(String(255), nullable=False, index=True)
    project = Column(String(255), nullable=False, index=True)  # renamed from project_id
    title = Column(Text, nullable=False)
    description = Column(Text, nullable=True)  # NEW
    status = Column(String(50), default="TODO", nullable=False)  # NEW (task board status)
    priority = Column(String(50), nullable=True)  # e.g., "HIGH", "MEDIUM", "LOW"
    assignee = Column(String(255), nullable=True)  # renamed from assignee_id
    assignee_name = Column(String(255), nullable=True)
    dueDate = Column(DateTime(timezone=True), nullable=True)  # renamed from due_date
    section = Column(String(255), default="Recently assigned", nullable=False)  # NEW
    tags = Column(JSON, default=list)  # NEW

    dependencies = Column(JSON, default=list)  # JSON array of draft_task titles
    source_quote = Column(Text, default="")
    source_timestamp = Column(String(20), default="")
    confidence = Column(Float, nullable=False)
    uncertain_flag = Column(Boolean, default=False)
    
    curation_status = Column(String(50), default="pending", nullable=False)  # renamed from status
    
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
