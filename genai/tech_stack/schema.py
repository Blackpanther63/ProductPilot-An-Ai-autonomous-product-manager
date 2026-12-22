from typing import List, Literal, Optional
from pydantic import BaseModel, Field, field_validator, model_validator


class StackComponent(BaseModel):
    """A single technology recommendation for a stack component."""
    component_id: str = Field(description="Unique identifier for this component, e.g., 'frontend', 'backend', 'database'")
    component_name: str = Field(description="Human-readable component name, e.g., 'Frontend Framework'")
    recommended_technology: str = Field(description="Recommended technology name, e.g., 'React', 'PostgreSQL'")
    version: Optional[str] = Field(default=None, description="Recommended version or version constraint, if applicable")
    reason: str = Field(description="Reason for this recommendation, tied to PRD requirements")
    related_prd_requirements: List[str] = Field(
        default_factory=list,
        description="List of PRD requirement IDs (FR-*, NFR-*) this recommendation addresses"
    )
    key_tradeoffs: List[str] = Field(
        default_factory=list,
        description="Key trade-offs or considerations for this choice"
    )
    alternatives: List[str] = Field(
        default_factory=list,
        description="Alternative technologies that were considered but not recommended"
    )
    status: Literal["Proposed", "Approved", "Rejected"] = Field(
        default="Proposed",
        description="Decision status: Proposed (awaiting review), Approved, or Rejected"
    )
    rejection_feedback: Optional[str] = Field(
        default=None,
        description="Feedback explaining why this component was rejected, if applicable"
    )

    @field_validator("component_id")
    @classmethod
    def validate_component_id(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("component_id cannot be empty")
        return v.strip()

    @field_validator("recommended_technology")
    @classmethod
    def validate_recommended_technology(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("recommended_technology cannot be empty")
        return v.strip()


class ProjectConstraints(BaseModel):
    """Optional project constraints that influence stack recommendations."""
    budget: Optional[str] = Field(default=None, description="Budget range or constraint, e.g., 'Low', 'Medium', 'High', or '$10k-$50k'")
    timeline: Optional[str] = Field(default=None, description="Project timeline, e.g., '3 months', '6 months', 'ASAP'")
    team_skills: Optional[List[str]] = Field(
        default_factory=list,
        description="Team's existing skills and experience, e.g., ['React', 'Python', 'AWS']"
    )
    existing_infrastructure: Optional[List[str]] = Field(
        default_factory=list,
        description="Existing infrastructure or platforms to consider, e.g., ['AWS', 'Kubernetes']"
    )
    compliance_requirements: Optional[List[str]] = Field(
        default_factory=list,
        description="Compliance or regulatory requirements, e.g., ['HIPAA', 'GDPR', 'SOC2']"
    )
    deployment_target: Optional[str] = Field(
        default=None,
        description="Target deployment environment, e.g., 'cloud', 'on-premise', 'hybrid'"
    )


class TechnologyStack(BaseModel):
    """Complete technology stack recommendation for a PRD."""
    stack_id: str = Field(description="Unique identifier for this stack recommendation")
    prd_id: Optional[str] = Field(default=None, description="Reference to the PRD this stack is for")
    components: List[StackComponent] = Field(
        description="List of technology recommendations for relevant stack components"
    )
    project_constraints: Optional[ProjectConstraints] = Field(
        default=None,
        description="Project constraints that influenced the recommendations"
    )
    generated_at: str = Field(description="ISO timestamp when this stack was generated")
    notes: Optional[str] = Field(default=None, description="Additional notes or context about the stack")

    @field_validator("components")
    @classmethod
    def validate_unique_component_ids(cls, v: List[StackComponent]) -> List[StackComponent]:
        ids = [c.component_id for c in v]
        if len(ids) != len(set(ids)):
            raise ValueError("Component IDs must be unique within the technology stack")
        return v

    @field_validator("components")
    @classmethod
    def validate_at_least_one_component(cls, v: List[StackComponent]) -> List[StackComponent]:
        if not v:
            raise ValueError("Technology stack must contain at least one component")
        return v


class ComponentDecision(BaseModel):
    """Input for approving or rejecting a stack component."""
    component_id: str = Field(description="ID of the component being decided on")
    action: Literal["approve", "reject"] = Field(description="Action to take: 'approve' or 'reject'")
    feedback: Optional[str] = Field(
        default=None,
        description="Feedback required when rejecting; optional when approving"
    )


class StackRegenerationRequest(BaseModel):
    """Request to regenerate a rejected component while preserving approved ones."""
    current_stack: TechnologyStack = Field(description="Current technology stack with decisions")
    component_to_regenerate: str = Field(description="Component ID to regenerate")
    rejection_feedback: str = Field(description="Feedback from rejection to address in regeneration")
    project_constraints: Optional[ProjectConstraints] = Field(
        default=None,
        description="Project constraints (carried forward from original request)"
    )