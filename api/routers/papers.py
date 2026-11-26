"""Papers: upload, browse, inspect, delete, reindex.

**Upload is asynchronous and returns 202.** Ingesting a paper means parsing it,
chunking it, embedding every chunk and writing two stores -- tens of seconds on
CPU, minutes on the first run while model weights download. Holding an HTTP
connection open for that is a timeout waiting to happen, so the request stores
the file, records a job, and hands the work to a worker.

**Delete removes the vectors too.** A paper deleted from Postgres whose vectors
survive in Chroma is the worst outcome available: retrieval still finds its
passages, the citation resolves to a chunk whose paper no longer exists, and the
user is shown evidence from a document they deleted. Postgres cascades the chunk
rows; the vector store is told separately, because the two cannot share a
transaction.

**Reindex is two different operations behind one job-based endpoint** -- see
:mod:`core.reindex` for why they are not one. Both are queued rather than run
inline, for the same reason upload is.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from fastapi.responses import FileResponse

from api.dependencies import ApiSettingsDep, JobServiceDep, UnitOfWorkDep, get_vector_store
from api.exceptions.handlers import NotFoundError
from api.schemas.common import Page
from api.schemas.jobs import JobResponse
from api.schemas.papers import (
    ChunkResponse,
    PaperResponse,
    PaperSummaryResponse,
    ReindexRequest,
    UploadResponse,
)
from api.services.papers import store_upload
from core.db import models
from core.retrieval.vector_store.base import VectorStore
from core.tasks import INGEST_TASK, REINDEX_TASK, ingest_detail, reindex_detail

__all__ = ["router"]

router = APIRouter(prefix="/papers", tags=["papers"])

_DEFAULT_REINDEX_REQUEST = ReindexRequest()
"""So an absent request body is a full refresh -- module-level rather than a
call in the signature's default, which ruff (B008) flags regardless of the
model being immutable in practice here."""


@router.post(
    "/upload",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=UploadResponse,
    summary="Upload a PDF for ingestion",
)
async def upload_paper(
    api_settings: ApiSettingsDep,
    jobs: JobServiceDep,
    unit_of_work: UnitOfWorkDep,
    file: Annotated[UploadFile, File(description="The PDF to ingest.")],
) -> UploadResponse:
    """Accept a PDF, store it, and queue it for indexing.

    Returns:
        The job to poll. A file whose checksum is already indexed is still
        accepted and still queued -- ingestion resolves it to the existing paper
        rather than duplicating it -- but the response says so, so a client can
        skip the poll.
    """
    stored = await store_upload(
        file,
        directory=api_settings.upload_dir,
        max_mb=api_settings.max_upload_mb,
    )
    with unit_of_work() as uow:
        duplicate = uow.papers.get_by_checksum(stored.checksum) is not None

    job = jobs.enqueue(
        models.JobType.INGEST,
        INGEST_TASK,
        str(stored.path),
        str(stored.path),
        detail=ingest_detail(stored.filename, stored.checksum),
    )
    return UploadResponse(
        job_id=job.id,
        status=job.status,
        filename=stored.filename,
        checksum=stored.checksum,
        duplicate=duplicate,
    )


@router.get("", response_model=Page[PaperSummaryResponse], summary="List papers")
def list_papers(
    api_settings: ApiSettingsDep,
    unit_of_work: UnitOfWorkDep,
    limit: int | None = Query(default=None, ge=1, description="Page size."),
    offset: int = Query(default=0, ge=0, description="Items to skip."),
) -> Page[PaperSummaryResponse]:
    """Return a page of papers, newest first."""
    size = _page_size(limit, api_settings.page_size, api_settings.max_page_size)
    with unit_of_work() as uow:
        papers = uow.papers.list(limit=size, offset=offset)
        return Page[PaperSummaryResponse](
            items=[PaperSummaryResponse.from_domain(paper) for paper in papers],
            total=uow.papers.count(),
            limit=size,
            offset=offset,
        )


@router.get("/{paper_id}", response_model=PaperResponse, summary="Get one paper")
def get_paper(paper_id: uuid.UUID, unit_of_work: UnitOfWorkDep) -> PaperResponse:
    """Return one paper in full, with its chunk count."""
    with unit_of_work() as uow:
        paper = uow.papers.get(paper_id)
        if paper is None:
            raise NotFoundError(f"No paper with id {paper_id}.")
        return PaperResponse.from_paper(paper, chunk_count=uow.chunks.count_for_paper(paper_id))


@router.get(
    "/{paper_id}/chunks",
    response_model=Page[ChunkResponse],
    summary="List a paper's indexed chunks",
)
def list_chunks(
    paper_id: uuid.UUID,
    api_settings: ApiSettingsDep,
    unit_of_work: UnitOfWorkDep,
    limit: int | None = Query(default=None, ge=1, description="Page size."),
    offset: int = Query(default=0, ge=0, description="Items to skip."),
) -> Page[ChunkResponse]:
    """Return a page of a paper's chunks, in reading order.

    Paged rather than whole: this is what retrieval searches over, and a
    200-page paper is thousands of chunks.
    """
    size = _page_size(limit, api_settings.page_size, api_settings.max_page_size)
    with unit_of_work() as uow:
        if uow.papers.get(paper_id) is None:
            raise NotFoundError(f"No paper with id {paper_id}.")
        chunks = uow.chunks.list_for_paper(paper_id, limit=size, offset=offset)
        return Page[ChunkResponse](
            items=[ChunkResponse.from_domain(chunk) for chunk in chunks],
            total=uow.chunks.count_for_paper(paper_id),
            limit=size,
            offset=offset,
        )


@router.get("/{paper_id}/file", summary="Download the paper's original PDF")
def get_paper_file(paper_id: uuid.UUID, unit_of_work: UnitOfWorkDep) -> FileResponse:
    """Return the PDF exactly as it was uploaded, from :attr:`Paper.storage_path`.

    Not gated on ``status``: the file is written before ingestion runs, so it
    exists (and is worth being able to view) even while a paper is still
    ``processing`` or ended up ``failed``.

    Raises:
        NotFoundError: If no paper exists with this id, or its stored file is
            missing from disk -- unexpected, but reported the same way rather
            than as a 500, since both mean "there is nothing to serve".
    """
    with unit_of_work() as uow:
        paper = uow.papers.get(paper_id)
        if paper is None:
            raise NotFoundError(f"No paper with id {paper_id}.")
        storage_path = paper.storage_path
        title = paper.title

    path = Path(storage_path)
    if not path.is_file():
        raise NotFoundError(f"Paper {paper_id}'s file is missing from storage.")

    safe_title = "".join(
        character for character in (title or "paper") if character.isprintable()
    ).strip()
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=f"{safe_title or 'paper'}.pdf",
        content_disposition_type="inline",
    )


@router.delete(
    "/{paper_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a paper and its vectors",
)
def delete_paper(
    paper_id: uuid.UUID,
    unit_of_work: UnitOfWorkDep,
    vector_store: Annotated[VectorStore, Depends(get_vector_store)],
) -> None:
    """Remove a paper from both stores.

    The vectors go first. Deleting the row first and then failing to delete the
    vectors would leave passages that retrieval still finds and no paper to
    attribute them to; failing in this order leaves a paper whose vectors are
    gone, which retrieval reports as "nothing found" -- visibly wrong rather
    than invisibly wrong, and repairable by re-ingesting.
    """
    with unit_of_work() as uow:
        paper = uow.papers.get(paper_id)
        if paper is None:
            raise NotFoundError(f"No paper with id {paper_id}.")
        checksum = paper.checksum

    vector_store.delete_document(checksum)
    with unit_of_work() as uow:
        uow.papers.delete(paper_id)


@router.post(
    "/{paper_id}/reindex",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobResponse,
    summary="Refresh a paper's index, or migrate it to a different embedding model",
)
def reindex_paper(
    paper_id: uuid.UUID,
    jobs: JobServiceDep,
    unit_of_work: UnitOfWorkDep,
    request: ReindexRequest = _DEFAULT_REINDEX_REQUEST,
) -> JobResponse:
    """Queue a reindex.

    With ``embedding_model`` unset (including an empty body): re-parses the
    paper's stored PDF and rebuilds its metadata, chunks and vectors under
    the currently configured embedding model -- how a paper ingested before
    a parser fix gets its metadata corrected. With ``embedding_model`` set:
    embeds the paper's existing chunks into that model's collection without
    touching its current one -- the operation ``system_design_document.md``
    §7 specifies for this endpoint.

    Raises:
        NotFoundError: If no paper exists with this id.
    """
    with unit_of_work() as uow:
        if uow.papers.get(paper_id) is None:
            raise NotFoundError(f"No paper with id {paper_id}.")

    job = jobs.enqueue(
        models.JobType.REINDEX,
        REINDEX_TASK,
        str(paper_id),
        request.embedding_model,
        detail=reindex_detail(str(paper_id), request.embedding_model),
    )
    return JobResponse.from_domain(job)


def _page_size(requested: int | None, default: int, maximum: int) -> int:
    """Clamp a requested page size, defaulting when none was asked for.

    Clamped rather than rejected: a client asking for 500 wants as many as it
    can have, and refusing the request outright serves nobody.
    """
    return min(requested if requested is not None else default, maximum)
