import os
import tempfile
from pathlib import Path

# Point the app at a throwaway database before anything imports app.database.
_TMP_DIR = Path(tempfile.mkdtemp(prefix="proofr-tests-"))
os.environ["DATABASE_URL"] = f"sqlite:///{(_TMP_DIR / 'test.db').as_posix()}"
# Never let tests pick up real SMTP settings from the repo's .env (env vars win over the file).
for _var in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM", "MY_EMAIL"):
    os.environ[_var] = ""
