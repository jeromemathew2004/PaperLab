"""Papers and their chunks, as a client sees them."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from core.db import models

__all__ = [
    "ChunkResponse",
    "PaperResponse",
    "PaperSummaryResponse",
    "ReindexRequest",
    "UploadResponse",
]


class PaperSummaryResponse(BaseModel):
    """A paper in a list: enough to identify and choose it, no more.

    The abstract is deliberately absent. A page of twenty papers with abstracts
    is most of a megabyte of text nobody reads in a list, and the detail
    endpoint is one request away.
    """

    id: uuid.UUID
    checksum: str = Field(description="SHA-256 of the file. The corpus filter a query takes.")
    title: str | None = Field(description="None when extraction found none. Not guessed.")
    authors: list[str]
    year: int | None
    status: models.PaperStatus = Field(
        description="processing while a worker is indexing it; ready once its vectors "
        "exist; failed if indexing did not finish. Only ready papers are searchable."
    )
    page_count: int
    created_at: datetime | None

    @classmethod
    def from_domain(cls, paper: models.Paper) -> PaperSummaryResponse:
        """Build from a ``paper`` row, inside its session."""
        return cls(
            id=paper.id,
            checksum=paper.checksum,
            title=paper.title,
            authors=list(paper.authors),
            year=paper.year,
            status=paper.status,
            page_count=paper.page_count,
            created_at=paper.created_at,
        )


class PaperResponse(PaperSummaryResponse):
    """One paper in full."""

    abstract: str | None
    doi: str | None
    keywords: list[str]
    chunk_count: int = Field(description="Chunks indexed. Zero while still processing.")

    @classmethod
    def from_paper(cls, paper: models.Paper, *, chunk_count: int) -> PaperResponse:
        """Build from a ``paper`` row and its chunk count, inside its session."""
        return cls(
            id=paper.id,
            checksum=paper.checksum,
            title=paper.title,
            authors=list(paper.authors),
            year=paper.year,
            status=paper.status,
            page_count=paper.page_count,
            created_at=paper.created_at,
            abstract=paper.abstract,
            doi=paper.doi,
            keywords=list(paper.keywords),
            chunk_count=chunk_count,
        )


class ChunkResponse(BaseModel):
    """One indexed span of a paper, with the provenance a citation needs."""

    id: str
    index: int = Field(description="0-based position in reading order.")
    text: str
    page_number: int
    section: str
    section_title: str

    @classmethod
    def from_domain(cls, chunk: models.Chunk) -> ChunkResponse:
        """Build from a ``chunk`` row, inside its session."""
        return cls(
            id=chunk.id,
            index=chunk.chunk_index,
            text=chunk.text,
            page_number=chunk.page_number,
            section=chunk.section.value,
            section_title=chunk.section_title,
        )


class UploadResponse(BaseModel):
    """What an accepted upload returns: a job to poll, not a paper.

    202 rather than 201, and a job id rather than a paper id, because the paper
    does not exist yet -- parsing, chunking and embedding happen in a worker.
    Returning a paper id here would name a row that a failed ingestion never
    creates.
    """

    job_id: uuid.UUID
    status: models.JobStatus
    filename: str
    checksum: str = Field(description="SHA-256 of the uploaded bytes, computed at the door.")
    duplicate: bool = Field(
        default=False,
        description="True when a paper with this checksum is already indexed. The upload "
        "is still accepted and the job still runs; ingestion resolves it to the existing "
        "paper rather than duplicating it.",
    )


class ReindexRequest(BaseModel):
    """What kind of reindex to run. An empty body is valid and means a refresh."""

    model_config = ConfigDict(extra="forbid")

    embedding_model: str | None = Field(
        default=None,
        description="A registered embedder name to migrate this paper's chunks to, without "
        "re-parsing the PDF or touching its current collection. Unset instead re-parses the "
        "paper's stored PDF and rebuilds its metadata, chunks and vectors under the "
        "currently configured embedding model -- how a paper ingested before a parser fix "
        "gets its metadata corrected.",
    )
