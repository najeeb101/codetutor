// Where the FastAPI server runs (`make api`). Server components call it directly; the browser
// goes through the /api rewrite in next.config.ts. Override with CODETUTOR_API_URL.
export const API_URL = process.env.CODETUTOR_API_URL ?? "http://127.0.0.1:8000";

// The read-only demo API (a simulated class, Deploy Step 2c): its own process, reached through
// the /demo-api rewrite. Override with CODETUTOR_DEMO_API_URL.
export const DEMO_API_URL = process.env.CODETUTOR_DEMO_API_URL ?? "http://127.0.0.1:8011";

// How hints are made, the same TUTOR_MODE the tutor worker reads (src/codetutor/settings.py):
// "teacher" = the problem's own hints, no model. Read on the server at request time.
export function aiTutorOn(): boolean {
  return (process.env.TUTOR_MODE ?? "ai") !== "teacher";
}

// True when the AI tutor's model runs on Groq (TUTOR_MODEL=groq/...): the hint prompt, incl. the
// student's code, then leaves our server, and the hint panel says so (docs/deploy.md §9).
export function hintsSentToGroq(): boolean {
  return aiTutorOn() && (process.env.TUTOR_MODEL ?? "").startsWith("groq/");
}
