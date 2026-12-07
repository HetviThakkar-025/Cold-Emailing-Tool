"""Per-browser session isolation for the shared demo.

The frontend keeps a random UUID in localStorage and sends it as X-Session-Id. Profile,
matches and outreach are scoped to it; founders and startups are global. This separates
reviewers from each other, but it is not authentication: anyone holding the id can read that
session's data.
"""

import re
from typing import Annotated

from fastapi import Header, HTTPException

SESSION_HEADER = "X-Session-Id"
_SESSION_RE = re.compile(r"[A-Za-z0-9-]{8,64}")


def session_id(x_session_id: Annotated[str | None, Header(alias=SESSION_HEADER)] = None) -> str:
    if not x_session_id or not _SESSION_RE.fullmatch(x_session_id):
        raise HTTPException(
            status_code=400,
            detail=f"{SESSION_HEADER} header required: 8-64 letters, digits or dashes (the app sends a UUID).",
        )
    return x_session_id
