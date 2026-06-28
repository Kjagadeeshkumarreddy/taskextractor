"""
Step 1: Preprocess transcript into numbered lines for LLM consumption.

Flattens TranscriptChunk[] into the format:
  [0][00:01:10] Manager: we need the login page done...
  [1][00:01:18] Rahul: I can handle that, by Friday

Also handles the 50,000 character limit by chunking if necessary.
"""

from app.models.schemas import TranscriptChunk
from app.config import get_settings


def flatten_transcript(chunks: list[TranscriptChunk]) -> str:
    """
    Convert transcript chunks into numbered lines with speaker + timestamp prefix.

    Returns a single string ready for the LLM prompt.
    """
    lines = []
    for idx, chunk in enumerate(chunks):
        line = f"[{idx}][{chunk.start_time}] {chunk.speaker}: {chunk.text}"
        lines.append(line)
    return "\n".join(lines)


def chunk_transcript(
    chunks: list[TranscriptChunk],
) -> list[tuple[str, int]]:
    """
    If the flattened transcript exceeds MAX_TRANSCRIPT_CHARS, split into
    multiple text blocks. Each block tracks its starting line index offset.

    Returns:
        List of (flattened_text, start_index_offset) tuples.
    """
    settings = get_settings()
    max_chars = settings.MAX_TRANSCRIPT_CHARS

    full_text = flatten_transcript(chunks)

    # Fast path: fits in one block
    if len(full_text) <= max_chars:
        return [(full_text, 0)]

    # Slow path: split by lines, grouping into blocks under the limit
    blocks: list[tuple[str, int]] = []
    current_lines: list[str] = []
    current_length = 0
    block_start_idx = 0

    for idx, chunk in enumerate(chunks):
        line = f"[{idx}][{chunk.start_time}] {chunk.speaker}: {chunk.text}"
        line_length = len(line) + 1  # +1 for newline

        if current_length + line_length > max_chars and current_lines:
            # Flush current block
            blocks.append(("\n".join(current_lines), block_start_idx))
            current_lines = []
            current_length = 0
            block_start_idx = idx

        current_lines.append(line)
        current_length += line_length

    # Flush last block
    if current_lines:
        blocks.append(("\n".join(current_lines), block_start_idx))

    return blocks
