from fastapi import APIRouter, Depends, HTTPException, Response, status
from starlette.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependecies import get_current_user
from app.db.db import get_db
from app.db.queries.documents import get_document_owner_id, list_documents_page
from app.schemas.common import Page, PageParams, make_page
from app.schemas.s3 import (
    DocumentResponse,
    UploadUrlRequest,
    UpdatePasswordRequest,
    UploadUrlResponse,
    VerifyUploadRequest,
)
from app.db.queries.documents import get_document_by_id
from app.services.s3_service import unlocked_pdf_bytes
from app.services.document_service import (
    process_by_id,
    resume_if_orphaned,
    cancel_extraction,
    start_extraction,
    should_extract,
    start_upload,
    update_password,
    verify_upload as verify_upload_service,
)

router = APIRouter(
    prefix="/documents",
    tags=["Documents"],
)


async def _owner_id(db: AsyncSession, current_user, document_id: str) -> str:
    """Admins may act on any document; others only on their own."""
    if current_user.is_admin:
        owner = await get_document_owner_id(db, document_id)
        if owner:
            return owner
    return str(current_user.id)


@router.get("", response_model=Page[DocumentResponse])
async def list_my_documents(
    params: PageParams = Depends(),
    q: str | None = None,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # admins see every document; everyone else only their own uploads
    owner = None if current_user.is_admin else str(current_user.id)
    items, total = await list_documents_page(
        db, owner, params.per_page, params.offset, q
    )
    resume_if_orphaned(items)
    return make_page(items, params, total)


@router.post("/upload-url", response_model=UploadUrlResponse)
async def create_upload_url(
    payload: UploadUrlRequest,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await start_upload(db, str(current_user.id), payload.filename, payload.password)


@router.post("/verify", response_model=DocumentResponse)
async def verify_upload(
    payload: VerifyUploadRequest,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        document = await verify_upload_service(db, str(current_user.id), payload.key)
        if should_extract(document):
            start_extraction(document.id)
        return document
    except ValueError as exc:
        msg = str(exc)
        if msg == "Invalid document ownership":
            code = status.HTTP_403_FORBIDDEN
        elif msg == "Uploaded document not found":
            code = status.HTTP_404_NOT_FOUND
        else:
            code = status.HTTP_400_BAD_REQUEST
        raise HTTPException(status_code=code, detail=msg)


@router.patch("/{document_id}/password", response_model=DocumentResponse)
async def change_document_password(
    document_id: str,
    payload: UpdatePasswordRequest,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        document = await update_password(
            db, await _owner_id(db, current_user, document_id), document_id, payload.password
        )
        # a corrected password unlocks extraction
        if document.password_valid is not False and document.status != "processed":
            start_extraction(document.id)
        return document
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.post("/{document_id}/process", response_model=DocumentResponse)
async def process_document_endpoint(
    document_id: str,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        document = await process_by_id(
            db, await _owner_id(db, current_user, document_id), document_id
        )
        start_extraction(document.id)
        return document
    except ValueError as exc:
        msg = str(exc)
        code = (
            status.HTTP_404_NOT_FOUND
            if msg == "Uploaded document not found"
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=code, detail=msg)


@router.post("/{document_id}/cancel", response_model=DocumentResponse)
async def cancel_extraction_endpoint(
    document_id: str,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        return await cancel_extraction(
            db, await _owner_id(db, current_user, document_id), document_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


@router.get("/{document_id}/download")
async def download_unlocked_document(
    document_id: str,
    current_user=Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """The original CAS PDF with its password removed."""
    document = await get_document_by_id(
        db, await _owner_id(db, current_user, document_id), document_id
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    try:
        data = await run_in_threadpool(
            unlocked_pdf_bytes, document.s3_key, document.password
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))
    name = (document.original_filename or f"{document.id}.pdf").replace('"', "")
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
