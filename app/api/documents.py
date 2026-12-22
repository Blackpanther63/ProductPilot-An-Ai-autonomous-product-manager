from fastapi import APIRouter, HTTPException
from mongoengine.errors import DoesNotExist, ValidationError

from app.db.models import RawDocument
from app.models.schemas import (
    DocumentCreate,
    DocumentRead,
    DocumentResponse,
    DocumentStatusUpdate,
)
from app.services.analysis_service import analyze_document


router = APIRouter(
    prefix="/documents",
    tags=["Documents"],
)


@router.post(
    "",
    response_model=DocumentResponse,
    status_code=201,
)
def create_document(document: DocumentCreate):
    stored_document = RawDocument(
        source_type=document.source_type,
        text=document.text,
    )

    stored_document.save()

    return {
        "id": str(stored_document.id),
        "status": stored_document.status,
    }


@router.get(
    "",
    response_model=list[DocumentRead],
)
def list_documents():
    stored_documents = RawDocument.objects()

    return [
        {
            "id": str(document.id),
            "source_type": document.source_type,
            "text": document.text,
            "status": document.status,
        }
        for document in stored_documents
    ]


@router.get(
    "/{document_id}",
    response_model=DocumentRead,
)
def get_document(document_id: str):
    try:
        document = RawDocument.objects.get(id=document_id)

    except (DoesNotExist, ValidationError):
        raise HTTPException(
            status_code=404,
            detail="Document not found",
        )

    return {
        "id": str(document.id),
        "source_type": document.source_type,
        "text": document.text,
        "status": document.status,
    }


@router.patch(
    "/{document_id}",
    response_model=DocumentRead,
)
def update_document_status(
    document_id: str,
    update: DocumentStatusUpdate,
):
    try:
        document = RawDocument.objects.get(id=document_id)

    except (DoesNotExist, ValidationError):
        raise HTTPException(
            status_code=404,
            detail="Document not found",
        )

    document.status = update.status
    document.save()

    return {
        "id": str(document.id),
        "source_type": document.source_type,
        "text": document.text,
        "status": document.status,
    }


@router.post(
    "/{document_id}/analyze",
    response_model=DocumentResponse,
)
def analyze_document_endpoint(document_id: str):
    try:
        document = RawDocument.objects.get(id=document_id)

    except (DoesNotExist, ValidationError):
        raise HTTPException(
            status_code=404,
            detail="Document not found",
        )

    analyze_document(document)

    return {
        "id": str(document.id),
        "status": document.status,
    }
