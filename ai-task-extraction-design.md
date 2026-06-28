# Feature Design: AI Task Extraction from Meetings

**Feature ID:** MEETFLOW-12  
**Author:** Senior Architect  
**Status:** Ready for Development  
**Stack:** Blinko (Next.js + tRPC + Prisma + pgvector) · Groq (LLaMA 3.1 8B) · PostgreSQL

---

## 1. Overview

After a meeting is transcribed and stored, this feature analyzes the transcript and extracts actionable tasks automatically. The output is a set of **draft tasks** — not live tasks — that go into the curation queue (Feature 13) for the project head to review.

---

## 2. Responsibilities of This Model

| Responsibility | In Scope | Out of Scope |
|---|---|---|
| Extract action items from transcript | ✅ | |
| Map speaker names → team member IDs | ✅ | |
| Extract deadlines from natural language | ✅ | |
| Detect task dependencies | ✅ | |
| Assign confidence score per task | ✅ | |
| Anchor each task to a source quote + timestamp | ✅ | |
| Approve / reject tasks | | ✅ (Feature 13) |
| Create real tasks on the board | | ✅ (Feature 13) |
| Send notifications | | ✅ (separate service) |

---

## 3. Data Flow

```
Stored Transcript (TranscriptChunk[])
          │
          ▼
  Step 1: Preprocess
  Flatten transcript into numbered lines with speaker + timestamp prefix
          │
          ▼
  Step 2: LLM Extraction (Groq · LLaMA 3.1 8B)
  Single prompt → JSON array of raw extracted tasks
  Each task references a line index from Step 1
          │
          ▼
  Step 3: Post-Process
  ├── Map assignee_name → team_member_id (fuzzy match)
  ├── Anchor line index → { source_quote, source_timestamp }
  └── Resolve relative dates → ISO dates
          │
          ▼
  Step 4: Confidence Split
  ├── confidence ≥ 0.6 → normal draft task
  └── confidence < 0.6 → draft task flagged as uncertain
          │
          ▼
  Draft Tasks stored in DB (status = "draft")
  → Handed off to Curation Queue (Feature 13)
```

---

## 4. Input Schema

```
TranscriptChunk
  - speaker       : string         — speaker label e.g. "Manager", "Rahul"
  - text          : string         — spoken text
  - start_time    : string         — "HH:MM:SS"
  - end_time      : string         — "HH:MM:SS"

TaskExtractionInput
  - meeting_id    : string
  - project_id    : string
  - meeting_date  : ISO date       — needed for relative date resolution e.g. "next Friday"
  - team_members  : { id, name }[] — full list of project members for name mapping
  - transcript    : TranscriptChunk[]
```

---

## 5. Output Schema

```
ExtractedTask
  - title              : string         — short action item title
  - assignee_name      : string | null  — raw name as mentioned in transcript
  - assignee_id        : string | null  — mapped team member ID; null if unresolved
  - due_date           : ISO date | null
  - dependencies       : string[]       — titles of other tasks this depends on
  - priority           : "high" | "medium" | "low" | null
  - source_quote       : string         — exact line from transcript
  - source_timestamp   : string         — "HH:MM:SS" of that line
  - confidence         : float          — 0.0 to 1.0
  - uncertain_flag     : boolean        — true if confidence < 0.6

TaskExtractionOutput
  - meeting_id         : string
  - tasks              : ExtractedTask[]
  - extracted_at       : ISO datetime
  - model_used         : string         — log which Groq model was called
```

---

## 6. LLM Prompt Design

### Model
- **Provider:** Groq  
- **Model:** `llama-3.1-8b-instant`  
- **Temperature:** 0.1 (deterministic extraction, not creative)  
- **Response format:** JSON only — no preamble, no markdown

### Prompt Structure

```
SYSTEM:
You are an assistant that extracts actionable tasks from meeting transcripts.
Respond ONLY with a valid JSON array. No explanation. No markdown.

USER:
MEETING DATE: {meeting_date}
TEAM MEMBERS: {comma-separated list of names}

TRANSCRIPT:
[0][00:01:10] Manager: we need the login page done before the sprint ends
[1][00:01:18] Rahul: I can handle that, by Friday
[2][00:02:05] Manager: also someone needs to own the API integration
[3][00:02:12] Dev: I'll take it, depends on Rahul finishing the auth first
...

Extract all action items. Return JSON array:
[
  {
    "title": string,
    "assignee_name": string | null,
    "due_date": "YYYY-MM-DD" | null,
    "dependencies": string[],
    "priority": "high" | "medium" | "low" | null,
    "source_line_index": number,
    "confidence": float
  }
]

Rules:
- Only extract explicit action items, not general discussion points
- source_line_index = the line number [N] where the task was mentioned
- confidence = 1.0 if all fields are clear and explicit
- confidence < 0.7 if assignee or deadline was inferred
- confidence < 0.5 if the action item is ambiguous
- dependencies[] = titles of other tasks that must complete first
- Resolve relative dates using MEETING DATE above
```

---

## 7. Post-Processing Rules

### 7a. Assignee Name Mapping

Priority order for matching `assignee_name` → `team_member_id`:

1. Exact match (case-insensitive)
2. First name match — "Rahul" matches "Rahul Sharma"
3. Partial match — "the dev" or role hints → null (flag for curation)

If no match → `assignee_id = null`, `uncertain_flag = true`

### 7b. Source Anchoring

Use `source_line_index` returned by LLM to look up the original `TranscriptChunk`.  
Pull `text` → `source_quote` and `start_time` → `source_timestamp`.  
If index is out of range → fall back to empty string + flag as uncertain.

### 7c. Relative Date Resolution

The LLM should resolve dates using `meeting_date`. If it fails (returns "next Friday" literally), the post-processor must convert using `meeting_date` as the reference point.

### 7d. Confidence Threshold

| Confidence | Handling |
|---|---|
| ≥ 0.6 | Normal draft task in curation queue |
| < 0.6 | Draft task with `uncertain_flag: true` — shown with warning in curation UI |
| Any | All tasks go to curation queue — none are auto-created |

---

## 8. Trigger

This model is **not called automatically** after transcription. It is triggered explicitly:

```
POST /api/meetings/:meeting_id/extract-tasks
```

The project head or system triggers this. The result is persisted as draft tasks. The endpoint is idempotent — calling it twice replaces previous draft tasks for that meeting.

---

## 9. Storage

Draft tasks are stored in a new `draft_tasks` table (separate from the live `tasks` table):

```
draft_tasks
  - id
  - meeting_id         FK → meetings
  - project_id         FK → projects
  - title
  - assignee_name
  - assignee_id        FK → users (nullable)
  - due_date
  - dependencies       JSON array of draft_task IDs
  - priority
  - source_quote
  - source_timestamp
  - confidence
  - uncertain_flag
  - status             ENUM: "pending" | "accepted" | "rejected"
  - created_at
  - updated_at
```

---

## 10. Error Handling

| Scenario | Behaviour |
|---|---|
| LLM returns malformed JSON | Retry once. If still fails, mark job as failed, return error to caller |
| LLM returns empty array | Return success with empty tasks — no error |
| Transcript is empty | Reject at input validation before calling LLM |
| Groq rate limit hit | Retry with exponential backoff (max 3 attempts) |
| Name not found in team members | `assignee_id = null`, `uncertain_flag = true` — do not throw |

---

## 11. Constraints & Limits

- Maximum transcript length sent to LLM: **50,000 characters**. If longer, chunk the transcript and merge results.
- Maximum tasks returned per meeting: **50**. If LLM returns more, truncate and log a warning.
- This model has **no memory** between meetings — each call is stateless.
- Do **not** call this model in real-time during a meeting. Post-meeting only.

---

## 12. Dependencies on Other Features

| Depends On | Why |
|---|---|
| Feature 11 (Transcription) | Transcript must already exist in DB before this runs |
| Feature 13 (Curation Queue) | Consumes the `draft_tasks` output of this feature |
| Team Members API | Needs current project member list for name mapping |

---

## 13. Open Questions for Dev Team

1. Should re-triggering extraction replace all previous draft tasks or append?  
   → Recommended: **replace** (delete previous drafts for that meeting, rerun fresh)

2. Should uncertain tasks be separated in the DB or just flagged?  
   → Recommended: **same table, flagged** — simpler queries

3. What happens if the same person is mentioned by two different names in one transcript?  
   → Post-processor should resolve both to the same `assignee_id` if fuzzy match succeeds
