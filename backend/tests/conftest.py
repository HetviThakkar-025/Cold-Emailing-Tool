import os
import tempfile
from pathlib import Path

# Point the app at a throwaway database before anything imports app.database.
_TMP_DIR = Path(tempfile.mkdtemp(prefix="proofr-tests-"))
os.environ["DATABASE_URL"] = f"sqlite:///{(_TMP_DIR / 'test.db').as_posix()}"
