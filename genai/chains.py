"""
LLM client configuration (Groq, OpenAI-compatible API).
"""

import os
from pathlib import Path
from dotenv import load_dotenv
from openai import OpenAI

_project_root = Path(__file__).resolve().parent.parent
_env_path = _project_root / ".env"
load_dotenv(dotenv_path=_env_path)


def get_llm():
    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    if not api_key:
        raise EnvironmentError(f"GROQ_API_KEY is not set in {_env_path}")
    model_name = os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b")
    client = OpenAI(api_key=api_key, base_url="https://api.groq.com/openai/v1")
    return client, model_name