from typing import List, Literal, Optional
from pydantic import BaseModel, Field, field_validator


class UserStory(BaseModel):
    """A single user story in the product backlog."""
    id: str = Field(description="Unique story ID, e.g., 'US-1'")
    epic_id: Optional[str] = Field(default=None, description="Optional epic ID this story belongs to")
    title: str = Field(description="Short, clear story title")
    description: str = Field(
        description="User story in format: 'As a <role>, I want <action>, so that <benefit>'"
    )
    acceptance_criteria: List[str] = Field(
        default_factory=list,
        description="List of testable acceptance criteria (Given/When/Then format preferred)"
    )
    definition_of_done: List[str] = Field(
        default_factory=list,
        description="Definition of Done criteria for this story"
    )
    priority: Literal["Must Have", "Should Have", "Could Have"] = Field(
        description="Priority level: Must Have, Should Have, or Could Have"
    )
    story_points: Optional[int] = Field(
        default=None,
        description="Story points estimate (Fibonacci: 1, 2, 3, 5, 8, 13, 21)"
    )
    status: Literal["Backlog", "Ready", "In Progress", "Done"] = Field(
        default="Backlog",
        description="Current status of the story"
    )
    related_prd_requirements: List[str] = Field(
        default_factory=list,
        description="List of PRD requirement IDs (FR-*, NFR-*) this story addresses"
    )
    related_stack_components: List[str] = Field(
        default_factory=list,
        description="List of approved TechnologyStack component_ids this story depends on"
    )
    dependencies: List[str] = Field(
        default_factory=list,
        description="List of story IDs (US-*) this story depends on"
    )
    source: Literal["PRD", "Technical"] = Field(
        default="PRD",
        description="Source of the story: PRD-derived or Technical necessity"
    )
    uncertainty_notes: Optional[str] = Field(
        default=None,
        description="Notes about unresolved PRD open questions affecting this story"
    )

    @field_validator("id")
    @classmethod
    def validate_id(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("Story ID cannot be empty")
        return v.strip()

    @field_validator("title")
    @classmethod
    def validate_title(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("Story title cannot be empty")
        return v.strip()

    @field_validator("description")
    @classmethod
    def validate_description(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("Story description cannot be empty")
        return v.strip()

    @field_validator("acceptance_criteria")
    @classmethod
    def validate_acceptance_criteria(cls, v: List[str]) -> List[str]:
        if not v:
            raise ValueError("Acceptance criteria cannot be empty")
        for i, criterion in enumerate(v):
            if not criterion or not criterion.strip():
                raise ValueError(f"Acceptance criterion {i+1} cannot be empty")
        return [c.strip() for c in v]

    @field_validator("definition_of_done")
    @classmethod
    def validate_definition_of_done(cls, v: List[str]) -> List[str]:
        if not v:
            raise ValueError("Definition of Done cannot be empty")
        for i, criterion in enumerate(v):
            if not criterion or not criterion.strip():
                raise ValueError(f"Definition of Done item {i+1} cannot be empty")
        return [c.strip() for c in v]

    @field_validator("story_points")
    @classmethod
    def validate_story_points(cls, v: Optional[int]) -> Optional[int]:
        if v is not None:
            valid_points = {1, 2, 3, 5, 8, 13, 21}
            if v not in valid_points:
                raise ValueError(f"Story points must be a Fibonacci number: {valid_points}")
        return v

    @field_validator("dependencies")
    @classmethod
    def validate_dependencies(cls, v: List[str]) -> List[str]:
        for dep in v:
            if not dep or not dep.strip():
                raise ValueError("Dependency ID cannot be empty")
        return [d.strip() for d in v]


class Epic(BaseModel):
    """An epic grouping related user stories."""
    id: str = Field(description="Unique epic ID, e.g., 'EPIC-1'")
    title: str = Field(description="Epic title")
    description: str = Field(description="Epic description")
    story_ids: List[str] = Field(
        default_factory=list,
        description="List of story IDs (US-*) belonging to this epic"
    )

    @field_validator("id")
    @classmethod
    def validate_id(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("Epic ID cannot be empty")
        return v.strip()

    @field_validator("title")
    @classmethod
    def validate_title(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("Epic title cannot be empty")
        return v.strip()


class RequirementCoverageItem(BaseModel):
    """Coverage status for a single PRD requirement."""
    id: str = Field(description="PRD requirement ID (FR-* or NFR-*)")
    title: str = Field(description="Requirement title")
    requirement_type: str = Field(description="Requirement type: 'FR' or 'NFR'")
    status: str = Field(description="Requirement status: 'Confirmed' or 'Proposed'")
    covered: bool = Field(description="Whether at least one story addresses this requirement")
    story_ids: List[str] = Field(default_factory=list, description="Story IDs addressing this requirement")


class BacklogCoverageReport(BaseModel):
    """Structured coverage report showing requirement mapping to stories."""
    total_requirements: int = Field(description="Total number of PRD requirements evaluated")
    covered_requirements: int = Field(description="Number of PRD requirements covered by stories")
    coverage_percentage: float = Field(default=0.0, description="Percentage of requirements covered")
    requirements: List[RequirementCoverageItem] = Field(
        default_factory=list,
        description="Detailed requirement-to-story coverage items"
    )
    # Confirmed-only breakdown — populated by the system, not by the LLM.
    confirmed_total: int = Field(
        default=0,
        description="Number of Confirmed PRD requirements evaluated"
    )
    confirmed_covered: int = Field(
        default=0,
        description="Number of Confirmed PRD requirements covered by at least one story"
    )
    confirmed_coverage_percentage: float = Field(
        default=0.0,
        description="Coverage percentage for Confirmed requirements only"
    )
    # Proposed/deferred breakdown — informational, not a hard coverage target.
    proposed_total: int = Field(
        default=0,
        description="Number of Proposed PRD requirements evaluated"
    )
    proposed_covered: int = Field(
        default=0,
        description="Number of Proposed PRD requirements covered by at least one story"
    )


class ProductBacklog(BaseModel):
    """Complete product backlog generated from PRD and approved technology stack."""
    backlog_id: str = Field(description="Unique identifier for this backlog")
    prd_id: Optional[str] = Field(default=None, description="Reference to the PRD this backlog is for")
    stack_id: Optional[str] = Field(default=None, description="Reference to the TechnologyStack this backlog is for")
    stories: List[UserStory] = Field(description="List of user stories in the backlog")
    epics: List[Epic] = Field(default_factory=list, description="Optional epic groupings")
    generated_at: str = Field(description="ISO timestamp when this backlog was generated")
    notes: Optional[str] = Field(default=None, description="Additional notes or context")
    coverage_report: Optional[BacklogCoverageReport] = Field(
        default=None,
        description="Requirement coverage analysis; set to null in model output and computed deterministically by the system"
    )

    @field_validator("stories")
    @classmethod
    def validate_unique_story_ids(cls, v: List[UserStory]) -> List[UserStory]:
        ids = [s.id for s in v]
        if len(ids) != len(set(ids)):
            raise ValueError("Story IDs must be unique within the backlog")
        return v

    @field_validator("stories")
    @classmethod
    def validate_at_least_one_story(cls, v: List[UserStory]) -> List[UserStory]:
        if not v:
            raise ValueError("Product backlog must contain at least one user story")
        return v

    @field_validator("epics")
    @classmethod
    def validate_unique_epic_ids(cls, v: List[Epic]) -> List[Epic]:
        ids = [e.id for e in v]
        if len(ids) != len(set(ids)):
            raise ValueError("Epic IDs must be unique within the backlog")
        return v


class StoryValidationResult(BaseModel):
    """Result of validating a ProductBacklog against PRD and TechnologyStack."""
    is_valid: bool = Field(description="Whether the backlog passes all validation checks")
    errors: List[str] = Field(default_factory=list, description="Hard validation errors (must fix)")
    warnings: List[str] = Field(default_factory=list, description="Warnings (should review)")
    coverage_report: Optional[BacklogCoverageReport] = Field(default=None, description="PRD requirement coverage analysis")
    missing_requirements: List[str] = Field(default_factory=list, description="Confirmed PRD requirements with no stories")
    orphan_stories: List[str] = Field(default_factory=list, description="Stories without valid PRD requirement links")
    invalid_dependencies: List[str] = Field(default_factory=list, description="Stories with invalid dependency references")
    circular_dependencies: List[List[str]] = Field(default_factory=list, description="Circular dependency chains detected")
    unapproved_stack_references: List[str] = Field(default_factory=list, description="Stories referencing non-approved stack components")
    stories_without_acceptance_criteria: List[str] = Field(default_factory=list, description="Stories missing acceptance criteria")
    stories_without_definition_of_done: List[str] = Field(default_factory=list, description="Stories missing Definition of Done")
    unresolved_prd_questions: List[str] = Field(default_factory=list, description="PRD open questions flagged for stakeholder review")