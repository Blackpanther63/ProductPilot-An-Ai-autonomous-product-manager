"""
Core AI pipeline package for PM Automation.

Organized into modular subpackages:
- genai.prd: PRD generation, schema, quality checks, prompts
- genai.tech_stack: Technology stack generation, HITL decisions, schema, prompts
- genai.stories: User stories and product backlog generation, validation, schema, prompts
- genai.pdf: Reusable PDF report generation
- genai.chains: Groq LLM client configuration
"""

from genai.chains import get_llm
from genai.prd.generator import generate_prd
from genai.prd.quality_check import check_prd_quality
from genai.tech_stack.generator import (
    apply_component_decision,
    generate_technology_stack,
    regenerate_rejected_component,
)
from genai.stories.generator import (
    generate_product_backlog,
    generate_user_stories,
    validate_product_backlog,
)
from genai.pdf.generator import (
    generate_consolidated_pdf,
    generate_prd_pdf,
)

__all__ = [
    "get_llm",
    "generate_prd",
    "check_prd_quality",
    "generate_technology_stack",
    "apply_component_decision",
    "regenerate_rejected_component",
    "generate_product_backlog",
    "generate_user_stories",
    "validate_product_backlog",
    "generate_prd_pdf",
    "generate_consolidated_pdf",
]
