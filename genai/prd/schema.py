from typing import List, Literal
from pydantic import BaseModel, Field, field_validator, model_validator


# Defines each functional requirement and identifies whether it is confirmed or proposed.
class FunctionalRequirement(BaseModel):
    id: str = Field(description="Unique requirement ID, for example FR-1")
    title: str = Field(description="Short and clear requirement title")
    description: str = Field(description="Detailed explanation of the required feature")
    priority: Literal["Must Have", "Should Have", "Could Have"] = Field(
        description="Priority level: Must Have, Should Have, or Could Have"
    )
    status: Literal["Confirmed", "Proposed"] = Field(
        description="Requirement status: Confirmed or Proposed"
    )
    source: Literal["Problem Statement", "AI Suggestion"] = Field(
        description="Requirement source: Problem Statement or AI Suggestion"
    )


# Defines each non-functional requirement and tracks whether it is confirmed or proposed.
class NonFunctionalRequirement(BaseModel):
    id: str = Field(description="Unique requirement ID, for example NFR-1")
    title: str = Field(description="Short and clear requirement title")
    description: str = Field(
        description="Detailed explanation of the quality attribute or system constraint"
    )
    status: Literal["Confirmed", "Proposed"] = Field(
        description="Requirement status: Confirmed or Proposed"
    )
    source: Literal["Problem Statement", "AI Suggestion"] = Field(
        description="Requirement source: Problem Statement or AI Suggestion"
    )



# Defines the complete structure of the Product Requirements Document.
class PRD(BaseModel):
    # Explains what the product is, why it is needed, and what problem it solves.
    overview: str = Field(description="Product overview, purpose, and problem being solved")

    # Lists the main outcomes the product is expected to achieve.
    goals: List[str] = Field(description="Main goals and expected outcomes of the product")

    # Identifies the people or groups who will use the product.
    target_users: List[str] = Field(description="Intended users and their needs")

    # Defines measurable indicators used to evaluate product success.
    success_metrics: List[str] = Field(description="Measurable indicators of product success")

    # Stores the features the product must provide.
    functional_requirements: List[FunctionalRequirement] = Field(
        description="Required product features and their priorities"
    )

    # Stores system quality requirements and technical constraints.
    non_functional_requirements: List[NonFunctionalRequirement] = Field(
        description="System quality attributes and technical constraints"
    )

    # Lists features or responsibilities excluded from the product scope.
    out_of_scope: List[str] = Field(
        description="Features and responsibilities excluded from the product scope"
    )

    # Records conditions assumed to be true during requirement analysis.
    assumptions: List[str] = Field(
        description="Assumptions made during product requirement analysis"
    )

    # Stores questions that still need clarification from stakeholders.
    open_questions: List[str] = Field(
        default_factory=list,
        description="Unresolved questions requiring further clarification"
    )

    # Treats an explicit null from the model as "no open questions".
    # open_questions is optional, so a model that emits null for an empty list
    # must not cause an otherwise valid PRD to fail parsing.
    @field_validator("open_questions", mode="before")
    @classmethod
    def _treat_null_open_questions_as_empty(cls, value):
        if value is None:
            return []
        return value

    # Checks that functional and non-functional requirements have unique IDs.
    # This prevents requirements from accidentally sharing the same identifier.
    @model_validator(mode="after")
    def validate_unique_requirement_ids(self):
        requirement_ids = [
            requirement.id
            for requirement in (
                self.functional_requirements + self.non_functional_requirements
            )
        ]

        if len(requirement_ids) != len(set(requirement_ids)):
            raise ValueError("Requirement IDs must be unique across the PRD.")

        return self
