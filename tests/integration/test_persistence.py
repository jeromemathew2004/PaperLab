"""Integration tests for the PostgreSQL layer, against a real server.

These cover what the unit tests deliberately cannot: that the migration builds a
schema the models agree with, that Postgres-native types (JSONB, the native
enum, TIMESTAMPTZ) round-trip, and that the constraints actually fire.

Excluded from the default run; CI runs them against a Postgres service
container.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from core.chunking.chunk import Chunk, make_chunk_id
from core.db import models
from core.db.repositories import ChunkRepository, IndexVersionRepository, PaperRepository
from core.db.session import session_scope
from core.parser.document import Document, Page, PaperMetadata, Section, SectionKind, TextBlock

pytestmark = [pytest.mark.integration, pytest.mark.postgres]

CHECKSUM_A = "a" * 64
CHECKSUM_B = "b" * 64


def make_document(checksum: str = CHECKSUM_A) -> Document:
    block = TextBlock(text="alpha methods text", page_number=1)
    return Document(
        checksum=checksum,
        source_path=Path("paper.pdf"),
        pages=(Page(number=1, text="alpha methods text"),),
        sections=(Section(kind=SectionKind.METHODOLOGY, title="Methods", blocks=(block,)),),
        metadata=PaperMetadata(
            title="Attention Is All You Need",
            authors=("Vaswani", "Shazeer"),
            keywords=("attention", "transformer"),
            abstract="An abstract.",
            year=2017,
            doi="10.1000/xyz",
        ),
    )


def make_chunks(checksum: str = CHECKSUM_A, count: int = 3) -> tuple[Chunk, ...]:
    return tuple(
        Chunk(
            id=make_chunk_id(checksum, i),
            document_checksum=checksum,
            index=i,
            text=f"chunk text {i}",
            page_number=i + 1,
            section=SectionKind.METHODOLOGY,
            section_title="Methods",
        )
        for i in range(count)
    )


def _schema_type_check_constraints() -> frozenset[str]:
    """Names of CHECK constraints SQLAlchemy generates from a ``SchemaType``.

    ``Chunk.section`` is an ``Enum(native_enum=False, create_constraint=True)``,
    so its CHECK is attached behind a ``_create_rule`` -- a guard SQLAlchemy
    evaluates only while emitting DDL, since a backend using a native enum type
    must not also get the constraint. Alembic's check-constraint autogenerate
    plugin (new in 1.19) skips rule-guarded constraints when reading metadata,
    but reflection still finds them in the database, so it reports a constraint
    that is present and correct on *both* sides as one to be dropped.

    Collected from the metadata rather than hard-coded, so the exemption tracks
    the models instead of becoming a stale literal.
    """
    return frozenset(
        constraint.name
        for table in models.Base.metadata.tables.values()
        for constraint in table.constraints
        # An unnamed constraint's `name` is SQLAlchemy's `_NoneName` sentinel
        # rather than a string, so this narrows as well as filters.
        if isinstance(constraint.name, str)
        and getattr(constraint, "_create_rule", None) is not None
    )


class TestMigrationMatchesModels:
    def test_no_drift_between_migration_and_models(self, postgres_engine: Engine) -> None:
        """The initial migration was hand-written; this is what keeps it honest.

        Autogenerate against the migrated database must find nothing to change.
        Any diff means the models and the migration have parted ways.

        The one exemption is the enum-generated CHECK described in
        :func:`_schema_type_check_constraints`, which autogenerate cannot see on
        the metadata side. Nothing is lost by exempting it: that the constraint
        exists *and fires* is asserted behaviourally by
        :meth:`TestChunkRepository.test_section_must_be_a_known_kind`, which is
        the stronger check anyway.
        """
        exempt = _schema_type_check_constraints()
        with postgres_engine.connect() as connection:
            context = MigrationContext.configure(
                connection, opts={"compare_type": True, "target_metadata": models.Base.metadata}
            )
            diff = compare_metadata(context, models.Base.metadata)

        drift = [
            entry
            for entry in diff
            if not (
                isinstance(entry, tuple)
                and len(entry) == 2
                and entry[0] == "remove_constraint"
                and getattr(entry[1], "name", None) in exempt
            )
        ]
        assert drift == [], f"models and migration have drifted: {drift}"

    def test_the_drift_exemption_stays_narrow(self) -> None:
        """Guards the exemption above from quietly widening.

        Reads the models only, so a failure points at a schema change rather
        than at the database. If a second ``SchemaType``-generated constraint
        appears, this fails so the exemption is a decision rather than a default.
        """
        assert _schema_type_check_constraints() == frozenset({"ck_chunk_section"})

    def test_status_enum_uses_lowercase_values(self, postgres_engine: Engine) -> None:
        """SQLAlchemy would otherwise store member names ('PROCESSING')."""
        with postgres_engine.connect() as connection:
            labels = connection.execute(
                text(
                    "SELECT e.enumlabel FROM pg_enum e "
                    "JOIN pg_type t ON t.oid = e.enumtypid WHERE t.typname = 'paper_status' "
                    "ORDER BY e.enumsortorder"
                )
            ).scalars()
        assert list(labels) == ["processing", "ready", "failed"]


class TestPaperRepository:
    def test_create_and_read_back(self, session_factory: sessionmaker[Session]) -> None:
        with session_scope(session_factory) as session:
            paper = PaperRepository(session).create(make_document(), storage_path="/tmp/p.pdf")
            paper_id = paper.id

        with session_scope(session_factory) as session:
            stored = PaperRepository(session).get(paper_id)
            assert stored is not None
            assert stored.title == "Attention Is All You Need"
            assert stored.authors == ["Vaswani", "Shazeer"], "JSONB list round-trip"
            assert stored.keywords == ["attention", "transformer"]
            assert stored.year == 2017
            assert stored.doi == "10.1000/xyz"
            assert stored.status is models.PaperStatus.PROCESSING
            assert stored.created_at.tzinfo is not None, "TIMESTAMPTZ must be tz-aware"

    def test_lookup_by_checksum(self, session_factory: sessionmaker[Session]) -> None:
        with session_scope(session_factory) as session:
            PaperRepository(session).create(make_document(), storage_path="/tmp/p.pdf")

        with session_scope(session_factory) as session:
            found = PaperRepository(session).get_by_checksum(CHECKSUM_A)
            assert found is not None
            assert PaperRepository(session).get_by_checksum(CHECKSUM_B) is None

    def test_checksum_is_unique(self, session_factory: sessionmaker[Session]) -> None:
        """The dedup rule is enforced by the database, not only by application code."""
        with session_scope(session_factory) as session:
            PaperRepository(session).create(make_document(), storage_path="/tmp/a.pdf")

        with pytest.raises(IntegrityError), session_scope(session_factory) as session:
            PaperRepository(session).create(make_document(), storage_path="/tmp/b.pdf")

    def test_metadata_may_be_entirely_absent(self, session_factory: sessionmaker[Session]) -> None:
        """Extraction is heuristic; a paper with no detectable metadata is still valid."""
        document = Document(
            checksum=CHECKSUM_B,
            source_path=Path("bare.pdf"),
            pages=(Page(number=1, text="text"),),
            metadata=PaperMetadata(),
        )
        with session_scope(session_factory) as session:
            paper = PaperRepository(session).create(document, storage_path="/tmp/bare.pdf")
            paper_id = paper.id

        with session_scope(session_factory) as session:
            stored = PaperRepository(session).get(paper_id)
            assert stored is not None
            assert stored.title is None
            assert stored.authors == []

    def test_status_transitions_persist(self, session_factory: sessionmaker[Session]) -> None:
        with session_scope(session_factory) as session:
            papers = PaperRepository(session)
            paper = papers.create(make_document(), storage_path="/tmp/p.pdf")
            papers.set_status(paper, models.PaperStatus.READY)
            paper_id = paper.id

        with session_scope(session_factory) as session:
            stored = PaperRepository(session).get(paper_id)
            assert stored is not None
            assert stored.status is models.PaperStatus.READY

    def test_delete_returns_false_for_unknown_id(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        with session_scope(session_factory) as session:
            assert PaperRepository(session).delete(uuid.uuid4()) is False


class TestChunkRepository:
    def test_stores_and_orders_by_index(self, session_factory: sessionmaker[Session]) -> None:
        with session_scope(session_factory) as session:
            paper = PaperRepository(session).create(make_document(), storage_path="/tmp/p.pdf")
            written = ChunkRepository(session).replace_for_paper(paper.id, make_chunks())
            paper_id = paper.id
        assert written == 3

        with session_scope(session_factory) as session:
            stored = ChunkRepository(session).list_for_paper(paper_id)
            assert [c.chunk_index for c in stored] == [0, 1, 2]
            assert stored[0].section is SectionKind.METHODOLOGY, "enum round-trip"
            assert stored[0].id == make_chunk_id(CHECKSUM_A, 0), "deterministic id is the PK"

    def test_replace_removes_surplus_chunks(self, session_factory: sessionmaker[Session]) -> None:
        """Re-chunking to fewer chunks must not leave orphans behind."""
        with session_scope(session_factory) as session:
            paper = PaperRepository(session).create(make_document(), storage_path="/tmp/p.pdf")
            ChunkRepository(session).replace_for_paper(paper.id, make_chunks(count=5))
            paper_id = paper.id

        with session_scope(session_factory) as session:
            ChunkRepository(session).replace_for_paper(paper_id, make_chunks(count=2))

        with session_scope(session_factory) as session:
            assert ChunkRepository(session).count_for_paper(paper_id) == 2

    def test_deleting_a_paper_cascades_to_chunks(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        with session_scope(session_factory) as session:
            paper = PaperRepository(session).create(make_document(), storage_path="/tmp/p.pdf")
            ChunkRepository(session).replace_for_paper(paper.id, make_chunks())
            paper_id = paper.id

        with session_scope(session_factory) as session:
            assert PaperRepository(session).delete(paper_id) is True

        with session_scope(session_factory) as session:
            assert ChunkRepository(session).count_for_paper(paper_id) == 0

    def test_page_number_must_be_positive(self, session_factory: sessionmaker[Session]) -> None:
        """The CHECK constraint backs up the domain rule that pages are 1-indexed."""
        with session_scope(session_factory) as session:
            paper = PaperRepository(session).create(make_document(), storage_path="/tmp/p.pdf")
            paper_id = paper.id

        with pytest.raises(DBAPIError), session_scope(session_factory) as session:
            session.add(
                models.Chunk(
                    id="bad-0000",
                    paper_id=paper_id,
                    chunk_index=0,
                    text="t",
                    page_number=0,
                    section=SectionKind.OTHER,
                    section_title="",
                )
            )

    def test_section_must_be_a_known_kind(self, session_factory: sessionmaker[Session]) -> None:
        with session_scope(session_factory) as session:
            paper = PaperRepository(session).create(make_document(), storage_path="/tmp/p.pdf")
            paper_id = paper.id

        with pytest.raises(DBAPIError), session_scope(session_factory) as session:
            session.execute(
                text(
                    "INSERT INTO chunk (id, paper_id, chunk_index, text, page_number, "
                    "section, section_title) VALUES "
                    "('x-0000', :pid, 0, 't', 1, 'not_a_section', '')"
                ),
                {"pid": paper_id},
            )


class TestCorpusLoading:
    """What the in-memory lexical index reads, in real SQL.

    The join and the status filter are the parts a fake repository cannot check,
    and both are load-bearing: the join supplies the checksum a citation needs,
    and the filter is what keeps the lexical and dense halves of a hybrid query
    looking at the same set of papers.
    """

    def test_loads_every_ready_chunk_with_its_papers_checksum(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        with session_scope(session_factory) as session:
            paper = PaperRepository(session).create(make_document(), storage_path="/tmp/p.pdf")
            PaperRepository(session).set_status(paper, models.PaperStatus.READY)
            ChunkRepository(session).replace_for_paper(paper.id, make_chunks(count=3))

        with session_scope(session_factory) as session:
            corpus = ChunkRepository(session).list_corpus()

        assert len(corpus) == 3
        assert {chunk.document_checksum for chunk in corpus} == {CHECKSUM_A}
        assert [chunk.index for chunk in corpus] == [0, 1, 2], "deterministic order"
        assert corpus[0].section is SectionKind.METHODOLOGY, "enum survives the join"

    def test_excludes_a_paper_still_being_ingested(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """It has chunk rows but no vectors yet. Indexing its text lexically
        would let a hybrid query rank a passage dense retrieval cannot find."""
        with session_scope(session_factory) as session:
            papers = PaperRepository(session)
            ready = papers.create(make_document(CHECKSUM_A), storage_path="/tmp/a.pdf")
            papers.set_status(ready, models.PaperStatus.READY)
            ChunkRepository(session).replace_for_paper(ready.id, make_chunks(CHECKSUM_A, 2))

            processing = papers.create(make_document(CHECKSUM_B), storage_path="/tmp/b.pdf")
            ChunkRepository(session).replace_for_paper(processing.id, make_chunks(CHECKSUM_B, 4))

        with session_scope(session_factory) as session:
            corpus = ChunkRepository(session).list_corpus()

        assert {chunk.document_checksum for chunk in corpus} == {CHECKSUM_A}

    def test_an_empty_corpus_is_empty_rather_than_an_error(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        with session_scope(session_factory) as session:
            assert ChunkRepository(session).list_corpus() == []
            assert ChunkRepository(session).corpus_fingerprint() == (0, "None")

    def test_the_fingerprint_moves_when_a_paper_is_added(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        with session_scope(session_factory) as session:
            paper = PaperRepository(session).create(make_document(), storage_path="/tmp/p.pdf")
            PaperRepository(session).set_status(paper, models.PaperStatus.READY)
            ChunkRepository(session).replace_for_paper(paper.id, make_chunks(count=2))

        with session_scope(session_factory) as session:
            before = ChunkRepository(session).corpus_fingerprint()

        with session_scope(session_factory) as session:
            other = PaperRepository(session).create(
                make_document(CHECKSUM_B), storage_path="/tmp/b.pdf"
            )
            PaperRepository(session).set_status(other, models.PaperStatus.READY)
            ChunkRepository(session).replace_for_paper(other.id, make_chunks(CHECKSUM_B, 3))

        with session_scope(session_factory) as session:
            after = ChunkRepository(session).corpus_fingerprint()

        assert before[0] == 2
        assert after[0] == 5
        assert before != after

    def test_the_fingerprint_counts_only_ready_papers(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """It must agree with list_corpus exactly, or it reports "unchanged"
        about a corpus that is not."""
        with session_scope(session_factory) as session:
            processing = PaperRepository(session).create(make_document(), storage_path="/tmp/p.pdf")
            ChunkRepository(session).replace_for_paper(processing.id, make_chunks(count=4))

        with session_scope(session_factory) as session:
            count, _ = ChunkRepository(session).corpus_fingerprint()
            assert count == len(ChunkRepository(session).list_corpus()) == 0

    def test_the_fingerprint_moves_when_a_paper_becomes_ready(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """The transition ingestion actually makes: chunks written, then ready."""
        with session_scope(session_factory) as session:
            paper = PaperRepository(session).create(make_document(), storage_path="/tmp/p.pdf")
            ChunkRepository(session).replace_for_paper(paper.id, make_chunks(count=3))
            paper_id = paper.id

        with session_scope(session_factory) as session:
            before = ChunkRepository(session).corpus_fingerprint()

        with session_scope(session_factory) as session:
            papers = PaperRepository(session)
            papers.set_status(papers.get(paper_id), models.PaperStatus.READY)  # type: ignore[arg-type]

        with session_scope(session_factory) as session:
            after = ChunkRepository(session).corpus_fingerprint()

        assert before == (0, "None")
        assert after[0] == 3


class TestIndexVersionRepository:
    def test_get_or_create_is_idempotent(self, session_factory: sessionmaker[Session]) -> None:
        kwargs = {
            "collection_name": "bge-small::v1",
            "embedding_model": "bge-small",
            "embedding_model_id": "BAAI/bge-small-en-v1.5",
            "version": "v1",
            "dimension": 384,
        }
        with session_scope(session_factory) as session:
            first = IndexVersionRepository(session).get_or_create(**kwargs)  # type: ignore[arg-type]
            first_id = first.id

        with session_scope(session_factory) as session:
            second = IndexVersionRepository(session).get_or_create(**kwargs)  # type: ignore[arg-type]
            assert second.id == first_id

    def test_stores_the_logical_collection_name(
        self, session_factory: sessionmaker[Session]
    ) -> None:
        """The '::' form, not Chroma's sanitized physical name."""
        with session_scope(session_factory) as session:
            row = IndexVersionRepository(session).get_or_create(
                collection_name="bge-small::v1",
                embedding_model="bge-small",
                embedding_model_id="BAAI/bge-small-en-v1.5",
                version="v1",
                dimension=384,
            )
            assert row.collection_name == "bge-small::v1"
