"""
Integration test for the API endpoint using FastAPI's TestClient.
Uses a mocked LLM to avoid real API calls during testing.
"""

import json
from unittest.mock import patch, MagicMock
from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base, get_db
from app.main import app
from app.models.schemas import RawLLMTask

# ── Test DB setup (in-memory SQLite for tests) ────────────────────────────────

TEST_DATABASE_URL = "sqlite:///./test_meetflow.db"

test_engine = create_engine(TEST_DATABASE_URL, connect_args={"check_same_thread": False})
TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


def override_get_db():
    db = TestSessionLocal()
    try:
        yield db
    finally:
        db.close()


# Override the DB dependency for tests
app.dependency_overrides[get_db] = override_get_db

client = TestClient(app)

# ── Mock LLM response ─────────────────────────────────────────────────────────

MOCK_LLM_TASKS = [
    RawLLMTask(
        title="Complete login page",
        description="Implement user login page",
        assignee_name="Rahul",
        due_date="2026-06-27",
        dependencies=[],
        priority="high",
        section="Development",
        tags=["frontend", "auth"],
        source_line_index=1,
        confidence=0.95,
    ),
    RawLLMTask(
        title="API integration for payment gateway",
        description="Integrate Stripe payment backend",
        assignee_name="Dev",
        due_date=None,
        dependencies=["Complete login page"],
        priority="medium",
        section="Development",
        tags=["backend"],
        source_line_index=3,
        confidence=0.8,
    ),
]

SAMPLE_REQUEST = {
    "meeting_id": "meeting-test-001",
    "project_id": "project-test",
    "meeting_date": "2026-06-25",
    "team_members": [
        {"id": "user-1", "name": "Rahul Sharma"},
        {"id": "user-2", "name": "Dev Kumar"},
    ],
    "transcript": [
        {
            "speaker": "Manager",
            "text": "We need the login page done before the sprint ends.",
            "start_time": "00:01:10",
            "end_time": "00:01:20",
        },
        {
            "speaker": "Rahul",
            "text": "I can handle that, by Friday.",
            "start_time": "00:01:22",
            "end_time": "00:01:28",
        },
        {
            "speaker": "Manager",
            "text": "Also someone needs to own the API integration.",
            "start_time": "00:02:05",
            "end_time": "00:02:15",
        },
        {
            "speaker": "Dev",
            "text": "I'll take it, depends on Rahul finishing the auth first.",
            "start_time": "00:02:18",
            "end_time": "00:02:28",
        },
    ],
}


# ── Tests ──────────────────────────────────────────────────────────────────────

class TestExtractTasksEndpoint:

    @classmethod
    def setup_class(cls):
        """Create tables in test DB."""
        # Import the model so it registers with Base
        from app.models.database import DraftTask  # noqa: F401

        # For SQLite tests, we need to skip PostgreSQL-specific types
        # Create tables fresh
        Base.metadata.create_all(bind=test_engine)

    @classmethod
    def teardown_class(cls):
        """Drop test tables."""
        Base.metadata.drop_all(bind=test_engine)
        test_engine.dispose()
        import os
        if os.path.exists("./test_meetflow.db"):
            os.remove("./test_meetflow.db")

    @patch("app.main.extract_tasks_from_llm")
    def test_successful_extraction(self, mock_llm):
        """Full pipeline with mocked LLM should return processed tasks."""
        mock_llm.return_value = MOCK_LLM_TASKS

        response = client.post(
            "/api/meetings/meeting-test-001/extract-tasks",
            json=SAMPLE_REQUEST,
        )

        assert response.status_code == 200
        data = response.json()

        assert data["meeting_id"] == "meeting-test-001"
        assert data["model_used"] == "llama-3.1-8b-instant"
        assert len(data["tasks"]) == 2

        # First task should have resolved assignee
        task1 = data["tasks"][0]
        assert task1["title"] == "Complete login page"
        assert task1["project"] == "project-test"
        assert task1["description"] == "Implement user login page"
        assert task1["status"] == "TODO"
        assert task1["priority"] == "HIGH"
        assert task1["assignee"] == "user-1"  # Rahul → Rahul Sharma
        assert task1["dueDate"] == "2026-06-27T12:00:00.000Z"
        assert task1["section"] == "Development"
        assert task1["tags"] == ["frontend", "auth"]
        assert task1["source_quote"] == "I can handle that, by Friday."
        assert task1["uncertain_flag"] is False

    @patch("app.main.extract_tasks_from_llm")
    def test_idempotent_extraction(self, mock_llm):
        """Calling extract twice should replace previous drafts."""
        mock_llm.return_value = MOCK_LLM_TASKS

        # First call
        response1 = client.post(
            "/api/meetings/meeting-test-001/extract-tasks",
            json=SAMPLE_REQUEST,
        )
        assert response1.status_code == 200

        # Second call — should replace, not duplicate
        response2 = client.post(
            "/api/meetings/meeting-test-001/extract-tasks",
            json=SAMPLE_REQUEST,
        )
        assert response2.status_code == 200
        assert len(response2.json()["tasks"]) == 2

    @patch("app.main.extract_tasks_from_llm")
    def test_empty_extraction(self, mock_llm):
        """LLM returning empty array should be a valid success."""
        mock_llm.return_value = []

        response = client.post(
            "/api/meetings/meeting-test-001/extract-tasks",
            json=SAMPLE_REQUEST,
        )
        assert response.status_code == 200
        assert len(response.json()["tasks"]) == 0

    def test_mismatched_meeting_id(self):
        """URL meeting_id != body meeting_id should return 400."""
        response = client.post(
            "/api/meetings/different-id/extract-tasks",
            json=SAMPLE_REQUEST,
        )
        assert response.status_code == 400

    def test_empty_transcript_validation(self):
        """Empty transcript should be rejected."""
        bad_request = {**SAMPLE_REQUEST, "transcript": []}
        response = client.post(
            "/api/meetings/meeting-test-001/extract-tasks",
            json=bad_request,
        )
        assert response.status_code == 422  # Pydantic validation

    def test_health_check(self):
        """Health endpoint should return ok."""
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"
