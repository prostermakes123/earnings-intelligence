"""Point every test at a throwaway database before any app module creates its engine.

Loaded by pytest before the test modules, so app.db binds to this file, never to data/earnings.db.
"""
import os
import tempfile
from pathlib import Path

_tmp = Path(tempfile.mkdtemp(prefix="fi-tests-"))
os.environ["DATABASE_URL"] = f"sqlite:///{(_tmp / 'test.db').as_posix()}"
os.environ["ECI_API_TOKEN"] = ""   # set before .env loads, so a token in .env does not lock the test client out
os.environ["ECI_SEED"] = "0"
