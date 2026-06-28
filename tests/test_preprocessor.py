"""
Tests for the preprocessor service.
"""

from app.models.schemas import TranscriptChunk
from app.services.preprocessor import flatten_transcript, chunk_transcript


def _make_chunk(speaker: str, text: str, start: str = "00:00:00", end: str = "00:00:10"):
    return TranscriptChunk(speaker=speaker, text=text, start_time=start, end_time=end)


class TestFlattenTranscript:
    """Tests for flatten_transcript."""

    def test_basic_formatting(self):
        chunks = [
            _make_chunk("Manager", "Do the thing", "00:01:10", "00:01:20"),
            _make_chunk("Rahul", "Sure, by Friday", "00:01:22", "00:01:28"),
        ]
        result = flatten_transcript(chunks)
        assert "[0][00:01:10] Manager: Do the thing" in result
        assert "[1][00:01:22] Rahul: Sure, by Friday" in result

    def test_empty_transcript(self):
        result = flatten_transcript([])
        assert result == ""

    def test_single_chunk(self):
        chunks = [_make_chunk("Alice", "Hello world", "00:00:05")]
        result = flatten_transcript(chunks)
        assert result == "[0][00:00:05] Alice: Hello world"

    def test_line_indices_are_sequential(self):
        chunks = [_make_chunk("A", f"Line {i}") for i in range(5)]
        result = flatten_transcript(chunks)
        for i in range(5):
            assert f"[{i}]" in result


class TestChunkTranscript:
    """Tests for chunk_transcript when transcript exceeds character limit."""

    def test_single_block_when_under_limit(self):
        chunks = [_make_chunk("A", "Short text")]
        blocks = chunk_transcript(chunks)
        assert len(blocks) == 1
        assert blocks[0][1] == 0  # offset is 0

    def test_multiple_blocks_when_over_limit(self, monkeypatch):
        """Force a very small character limit to trigger chunking."""
        from app.services import preprocessor

        class FakeSettings:
            MAX_TRANSCRIPT_CHARS = 50  # very small

        monkeypatch.setattr(preprocessor, "get_settings", lambda: FakeSettings())

        chunks = [_make_chunk("Speaker", f"This is line number {i}") for i in range(10)]
        blocks = chunk_transcript(chunks)

        assert len(blocks) > 1
        # All blocks should have increasing offsets
        offsets = [b[1] for b in blocks]
        assert offsets == sorted(offsets)
        # First offset should be 0
        assert offsets[0] == 0
