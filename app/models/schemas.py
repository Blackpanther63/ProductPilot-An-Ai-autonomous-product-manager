from typing import Literal

from pydantic import BaseModel, Field, model_validator

# This class describes the data required when someone wants to create a document.


class DocumentCreate(BaseModel):
    source_type: Literal["feedback", "survey", "competitor"]
    text: str = Field(min_length=1)

# This model represents what the API sends back after a document is created.


class DocumentResponse(BaseModel):
    id: str
    status: str


class DocumentRead(BaseModel):
    id: str
    source_type: Literal["feedback", "survey", "competitor"]
    text: str
    status: str


class DocumentStatusUpdate(BaseModel):
    status: Literal["pending", "processed"]


class AllInsights(BaseModel):
    sentiment: str
    themes: list[str]
    pain_points: list[str]
    feature_requests: list[str]
    competitor_mentions: list[str]
    summary: str


class InsightRead(BaseModel):
    id: str
    document_id: str
    sentiment: str
    themes: list[str]
    pain_points: list[str]
    feature_requests: list[str]
    competitor_mentions: list[str]
    summary: str


class ProblemStatementCreate(BaseModel):
    title: str = Field(
        min_length=1,
        max_length=200
    )

    text: str = Field(
        min_length=10,
    )


class ComponentReview(BaseModel):
    component: str

    decision: Literal[
        "approved",
        "rejected"
    ]

    comment: str | None = None

    @model_validator(mode="after")
    def check_rejection_comment(self):
        if self.decision == "rejected":
            if not self.comment or not self.comment.strip():
                raise ValueError(
                    "Please provide a comment when rejecting a technology."
                )

        return self


class TechStackReviewRequest(BaseModel):
    decisions: list[ComponentReview] = Field(
        min_length=1
    )


class TechStackReviewBody(TechStackReviewRequest):
    stack_id: str


class PRDIdRequest(BaseModel):
    prd_id: str