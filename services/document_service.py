import asyncio
from datetime import datetime

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.db import SessionLocal
from app.db.queries.cas import mark_processing
from app.db.schema import Document

from app.db.queries.documents import (
    create_document,
    get_document_by_id,
    get_document_by_key,
    list_documents,
)
from app.services.cas_service import process_document
from app.services.s3_service import (
    check_pdf_password,
    generate_upload_url,
    verify_uploaded_pdf,
)


async def start_upload(
    db: AsyncSession,
    credential_id: str,
    filename: str | None,
    password: str | None = None,
):
    # boto3 is synchronous; keep it off the event loop
    upload = await run_in_threadpool(generate_upload_url, credential_id)

    await create_document(
        db=db,
        document_id=upload["document_id"],
        credential_id=credential_id,
        s3_key=upload["key"],
        original_filename=(filename or None) and filename[:255],
        password=password or None,
    )
    await db.commit()

    return upload


async def verify_upload(db: AsyncSession, credential_id: str, key: str):
    document = await get_document_by_key(db, credential_id, key)
    if document is None:
        raise ValueError("Uploaded document not found")

    try:
        info = await run_in_threadpool(verify_uploaded_pdf, credential_id, key)
    except ValueError as exc:
        if str(exc) != "Uploaded document not found":
            document.status = "failed"
            document.error_message = str(exc)[:500]
            await db.commit()
        raise

    # a wrong password never blocks the upload; it only flags the document
    document.password_valid = await run_in_threadpool(
        check_pdf_password, document.s3_key, document.password
    )
    document.status = "verified"
    document.size_bytes = info["size"]
    document.content_type = info["content_type"]
    document.verified_at = datetime.now()
    document.error_message = None
    await db.commit()

    # extraction runs in the background (see run_extraction_background)
    return document


_TASKS: dict[str, asyncio.Task] = {}


async def run_extraction_background(document_id: str) -> None:
    """Background task: extract with its own DB session (the request's is closed)."""
    async with SessionLocal() as db:
        document = (
            await db.execute(select(Document).where(Document.id == document_id))
        ).scalar_one_or_none()
        if document is None:
            return
        try:
            await process_document(db, document)
        except asyncio.CancelledError:
            await db.rollback()  # drop any half-saved investors/holdings
            raise
        except Exception as exc:
            await db.rollback()
            document.status = "failed"
            document.error_message = f"Extraction failed: {exc}"[:500]
            await db.commit()


def start_extraction(document_id: str) -> None:
    """Run extraction as a cancellable task (see cancel_extraction)."""
    existing = _TASKS.get(document_id)
    if existing and not existing.done():
        return  # already running (e.g. resumed by a list call)
    task = asyncio.create_task(run_extraction_background(document_id))
    _TASKS[document_id] = task
    task.add_done_callback(lambda t: _TASKS.pop(document_id, None) if _TASKS.get(document_id) is t else None)


async def resume_interrupted_extractions() -> int:
    """On startup, restart documents left in "processing" by a killed server."""
    async with SessionLocal() as db:
        ids = (
            await db.execute(
                select(Document.id).where(Document.status == "processing")
            )
        ).scalars().all()
    for document_id in ids:     
        start_extraction(document_id)  # no-op if a task is already running
    return len(ids)


def resume_if_orphaned(documents) -> None:
    """Restart extraction for "processing" documents that have no live task."""
    for d in documents:
        if d.status == "processing":
            start_extraction(d.id)


async def cancel_extraction(db: AsyncSession, credential_id: str, document_id: str):
    document = await get_document_by_id(db, credential_id, document_id)
    if document is None:
        raise ValueError("Uploaded document not found")
    task = _TASKS.get(document_id)
    if task and not task.done():
        task.cancel()
        try:
            await task
        except BaseException:
            pass
    await db.refresh(document)
    if document.status == "processing":
        document.status = "verified"
        document.error_message = None
        await db.commit()
        await db.refresh(document)
    return document


def should_extract(document: Document) -> bool:
    return document.password_valid is not False and document.status in (
        "verified",
        "failed",
        "processing",
    )


async def update_password(
    db: AsyncSession, credential_id: str, document_id: str, password: str
):
    document = await get_document_by_id(db, credential_id, document_id)
    if document is None:
        raise ValueError("Uploaded document not found")

    document.password = password or None
    document.password_valid = await run_in_threadpool(
        check_pdf_password, document.s3_key, document.password
    )
    await db.commit()
    await db.refresh(document)
    return document


async def process_by_id(db: AsyncSession, credential_id: str, document_id: str):
    document = await get_document_by_id(db, credential_id, document_id)
    if document is None:
        raise ValueError("Uploaded document not found")
    if document.password_valid is False:
        raise ValueError("Fix the PDF password before processing")
    if document.status in ("pending", "processing"):
        raise ValueError("Document is not ready to process")

    # flip to "processing" now so the client sees it; the work runs in background
    mark_processing(document)
    await db.commit()
    await db.refresh(document)
    return document


async def get_documents(db: AsyncSession, credential_id: str):
    return await list_documents(db, credential_id)
