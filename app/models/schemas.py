"""
Pydantic models for request/response schemas.
Matches the Input Schema (Section 4) and Output Schema (Section 5) of the design.
"""

from pydantic import BaseModel, Field
from typing import Optional
from datetime import date, datetime


# ── Input Schemas ──────────────────────────────────────────────────────────────

class TranscriptChunk(BaseModel):
    """A single segment of meeting transcript."""
    speaker: str = Field(..., description="Speaker label e.g. 'Manager', 'Rahul'")
    text: str = Field(..., description="Spoken text")
    start_time: str = Field(..., description="HH:MM:SS format")
    end_time: str = Field(..., description="HH:MM:SS format")


class TeamMember(BaseModel):
    """A project team member for name mapping."""
    id: str
    name: str


class TaskExtractionInput(BaseModel):
    """Full input payload for task extraction."""
    meeting_id: str
    project_id: str
    meeting_date: date = Field(..., description="ISO date, needed for relative date resolution")
    team_members: list[TeamMember] = Field(..., description="Full list of project members for name mapping")
    transcript: list[TranscriptChunk] = Field(..., min_length=1, description="Non-empty transcript")


# ── LLM Raw Output ────────────────────────────────────────────────────────────

class RawLLMTask(BaseModel):
    """Raw task as returned by the LLM (before post-processing)."""
    title: str
    description: Optional[str] = None
    assignee_name: Optional[str] = None
    due_date: Optional[str] = None
    dependencies: list[str] = Field(default_factory=list)
    priority: Optional[str] = None
    section: Optional[str] = None
    tags: list[str] = Field(default_factory=list)
    source_line_index: int
    confidence: float = Field(..., ge=0.0, le=1.0)


# ── Output Schemas ─────────────────────────────────────────────────────────────

class ExtractedTask(BaseModel):
    """Fully processed extracted task (after post-processing)."""
    title: str
    project: str
    description: Optional[str] = None
    status: str = "TODO"
    priority: Optional[str] = None  # "HIGH", "MEDIUM", "LOW" or null
    assignee: Optional[str] = None  # mapped team member ID; null if unresolved
    dueDate: Optional[str] = None   # ISO datetime string (e.g. "2026-06-30T12:00:00.000Z")
    section: str = "Recently assigned"
    tags: list[str] = Field(default_factory=list)

    # Curation / context metadata
    assignee_name: Optional[str] = None  # raw name from transcript
    dependencies: list[str] = Field(default_factory=list)
    source_quote: str = ""
    source_timestamp: str = ""
    confidence: float = Field(..., ge=0.0, le=1.0)
    uncertain_flag: bool = False


class TaskExtractionOutput(BaseModel):
    """Final output returned by the API endpoint."""
    model_config = {"protected_namespaces": ()}

    meeting_id: str
    tasks: list[ExtractedTask]
    extracted_at: datetime
    model_used: str
