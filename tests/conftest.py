"""
Shared test setup.

These tests never talk to MongoDB, Jira, Groq or Gmail. They only test the
pure helper functions (text cleaning, Jira key rules, story title rules,
workload balancing) and that the FastAPI app has the expected routes.

Dummy values are set BEFORE the app modules are imported, so a missing or
real .env file does not matter. Nothing is sent anywhere.
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

for name, value in {
    "MONGO_URL": "mongodb://localhost:27017/test-not-used",
    "MONGO_DB": "test_not_used",
    "GROQ_API_KEY": "test-not-used",
    "JIRA_BASE_URL": "https://example.atlassian.net",
    "JIRA_EMAIL": "test@example.com",
    "JIRA_API_TOKEN": "test-not-used",
    "JIRA_PROJECT_KEY": "TEST",
}.items():
    os.environ.setdefault(name, value)
