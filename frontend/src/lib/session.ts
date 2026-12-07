// A random id per browser, sent as X-Session-Id so reviewers sharing the hosted app
// never see each other's profile or outreach. Not authentication.
const KEY = "proofr.session-id";
let memoryId: string | null = null; // used when localStorage is blocked

function randomId(): string {
  // randomUUID needs a secure context (https or localhost); fall back to random bytes elsewhere.
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

export function getSessionId(): string {
  try {
    let id = localStorage.getItem(KEY);
    if (!id) {
      id = randomId();
      localStorage.setItem(KEY, id);
    }
    return id;
  } catch {
    memoryId ??= randomId();
    return memoryId;
  }
}

/** Forget the current id (after "Delete my data") so the next request starts a fresh session. */
export function resetSessionId(): void {
  try {
    localStorage.removeItem(KEY);
  } catch {
    /* storage blocked */
  }
  memoryId = null;
}
