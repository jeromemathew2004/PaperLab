"""The papers endpoints: upload, browse, inspect, delete.

Upload is where most of the risk is, because it is the only endpoint that
accepts a file from outside and puts it on a filesystem. The tests that matter
there are the refusals -- oversized, empty, not a PDF, a filename that is a path
-- and the one about ordering: nothing may be left on disk by a rejected upload.
"""

from __future__ import annotations

import uuid

import pytest

from core.db import models
from tests.unit.api.conftest import CHECKSUM, Harness, make_chunk_row, make_paper

PDF_BYTES = b"%PDF-1.4\n" + b"x" * 512
OVERSIZED = b"%PDF-1.4\n" + b"x" * (2 * 1024 * 1024)
"""Over the harness's 1 MB limit, and a valid PDF header -- so a rejection can
only be the size check rather than the magic-bytes check."""


def upload(harness: Harness, content: bytes, filename: str = "paper.pdf") -> object:
    return harness.client.post(
        "/v1/papers/upload",
        files={"file": (filename, content, "application/pdf")},
    )


class TestUpload:
    def test_accepts_a_pdf_and_returns_a_job(self, harness: Harness) -> None:
        """202 and a job id, not 201 and a paper: the paper does not exist yet."""
        response = upload(harness, PDF_BYTES)

        assert response.status_code == 202  # type: ignore[attr-defined]
        body = response.json()  # type: ignore[attr-defined]
        assert body["status"] == "queued"
        assert body["filename"] == "paper.pdf"
        assert len(body["checksum"]) == 64

    def test_queues_an_ingest_job_for_the_stored_file(self, harness: Harness) -> None:
        response = upload(harness, PDF_BYTES)
        checksum = response.json()["checksum"]  # type: ignore[attr-defined]

        job_type, function_path, args = harness.jobs.enqueued[0]
        assert job_type is models.JobType.INGEST
        assert function_path == "core.tasks.ingest_paper"
        assert str(args[0]).endswith(f"{checksum}.pdf")

    def test_writes_the_file_under_its_checksum(self, harness: Harness) -> None:
        """An uploaded name is attacker-controlled; a checksum is not."""
        checksum = upload(harness, PDF_BYTES).json()["checksum"]  # type: ignore[attr-defined]

        assert (harness.settings.upload_dir / f"{checksum}.pdf").read_bytes() == PDF_BYTES

    def test_a_path_in_the_filename_does_not_escape_the_upload_directory(
        self, harness: Harness
    ) -> None:
        response = upload(harness, PDF_BYTES, filename="../../etc/passwd.pdf")

        assert response.status_code == 202  # type: ignore[attr-defined]
        assert response.json()["filename"] == "passwd.pdf"  # type: ignore[attr-defined]
        written = list(harness.settings.upload_dir.iterdir())
        assert all(path.parent == harness.settings.upload_dir for path in written)

    def test_reports_a_paper_it_has_already_indexed(self, harness: Harness) -> None:
        response = upload(harness, PDF_BYTES)
        checksum = response.json()["checksum"]  # type: ignore[attr-defined]
        harness.uow.papers.papers.append(make_paper(checksum=checksum))

        again = upload(harness, PDF_BYTES)

        assert again.json()["duplicate"] is True  # type: ignore[attr-defined]

    def test_refuses_a_file_that_is_not_a_pdf(self, harness: Harness) -> None:
        response = upload(harness, b"just some text", filename="notes.pdf")

        assert response.status_code == 422  # type: ignore[attr-defined]
        assert response.json()["error"]["code"] == "validation_failed"  # type: ignore[attr-defined]

    def test_refuses_an_empty_file(self, harness: Harness) -> None:
        assert upload(harness, b"").status_code == 422  # type: ignore[attr-defined]

    def test_refuses_a_file_over_the_limit(self, harness: Harness) -> None:
        response = upload(harness, OVERSIZED)

        assert response.status_code == 422  # type: ignore[attr-defined]
        assert "limit" in response.json()["error"]["message"]  # type: ignore[attr-defined]

    @pytest.mark.parametrize(
        "content",
        [
            pytest.param(b"not a pdf", id="not-a-pdf"),
            pytest.param(b"", id="empty"),
            # Explicit ids: a 2 MB literal otherwise becomes a 2 MB test id,
            # which is both unreadable and too long for pytest to pass along.
            pytest.param(OVERSIZED, id="oversized"),
        ],
    )
    def test_a_refused_upload_leaves_nothing_on_disk(
        self, harness: Harness, content: bytes
    ) -> None:
        """Otherwise a rejected upload is still a way to fill the disk."""
        upload(harness, content)

        assert list(harness.settings.upload_dir.iterdir()) == []

    def test_a_refused_upload_queues_nothing(self, harness: Harness) -> None:
        upload(harness, b"not a pdf")

        assert harness.jobs.enqueued == []


class TestList:
    def test_returns_a_page_with_a_total(self, harness: Harness) -> None:
        harness.uow.papers.papers.extend(make_paper(checksum=f"{i:064d}") for i in range(3))

        body = harness.client.get("/v1/papers").json()

        assert len(body["items"]) == 3
        assert body["total"] == 3
        assert body["offset"] == 0

    def test_honours_limit_and_offset(self, harness: Harness) -> None:
        harness.uow.papers.papers.extend(make_paper(checksum=f"{i:064d}") for i in range(5))

        body = harness.client.get("/v1/papers?limit=2&offset=1").json()

        assert len(body["items"]) == 2
        assert body["total"] == 5

    def test_clamps_an_oversized_page_request(self, harness: Harness) -> None:
        """Clamped rather than refused: a client asking for 500 wants as many as it can have."""
        body = harness.client.get("/v1/papers?limit=100000").json()

        assert body["limit"] == harness.settings.max_page_size

    def test_omits_the_abstract_from_the_list(self, harness: Harness) -> None:
        harness.uow.papers.papers.append(make_paper())

        item = harness.client.get("/v1/papers").json()["items"][0]

        assert "abstract" not in item
        assert item["title"] == "Attention Is All You Need"

    def test_an_empty_corpus_is_an_empty_page_not_an_error(self, harness: Harness) -> None:
        body = harness.client.get("/v1/papers").json()

        assert body == {"items": [], "total": 0, "limit": 20, "offset": 0}


class TestGet:
    def test_returns_the_full_record(self, harness: Harness) -> None:
        paper = make_paper()
        harness.uow.papers.papers.append(paper)
        harness.uow.chunks.chunks.extend(make_chunk_row(paper.id, i) for i in range(4))

        body = harness.client.get(f"/v1/papers/{paper.id}").json()

        assert body["abstract"] == "An abstract."
        assert body["chunk_count"] == 4
        assert body["status"] == "ready"

    def test_an_unknown_id_is_a_404(self, harness: Harness) -> None:
        response = harness.client.get(f"/v1/papers/{uuid.uuid4()}")

        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"

    def test_a_malformed_id_is_a_422_not_a_500(self, harness: Harness) -> None:
        assert harness.client.get("/v1/papers/not-a-uuid").status_code == 422


class TestChunks:
    def test_returns_them_in_reading_order(self, harness: Harness) -> None:
        paper = make_paper()
        harness.uow.papers.papers.append(paper)
        harness.uow.chunks.chunks.extend(make_chunk_row(paper.id, i) for i in range(3))

        items = harness.client.get(f"/v1/papers/{paper.id}/chunks").json()["items"]

        assert [item["index"] for item in items] == [0, 1, 2]

    def test_is_paged(self, harness: Harness) -> None:
        paper = make_paper()
        harness.uow.papers.papers.append(paper)
        harness.uow.chunks.chunks.extend(make_chunk_row(paper.id, i) for i in range(10))

        body = harness.client.get(f"/v1/papers/{paper.id}/chunks?limit=3").json()

        assert len(body["items"]) == 3
        assert body["total"] == 10

    def test_an_unknown_paper_is_a_404_not_an_empty_page(self, harness: Harness) -> None:
        """An empty page would say the paper exists and has no chunks."""
        response = harness.client.get(f"/v1/papers/{uuid.uuid4()}/chunks")

        assert response.status_code == 404


class TestFile:
    def test_serves_the_stored_pdf(self, harness: Harness) -> None:
        harness.settings.upload_dir.mkdir(parents=True, exist_ok=True)
        stored = harness.settings.upload_dir / f"{CHECKSUM}.pdf"
        stored.write_bytes(PDF_BYTES)
        paper = make_paper(storage_path=str(stored))
        harness.uow.papers.papers.append(paper)

        response = harness.client.get(f"/v1/papers/{paper.id}/file")

        assert response.status_code == 200
        assert response.headers["content-type"] == "application/pdf"
        assert response.content == PDF_BYTES

    def test_names_the_download_after_the_title(self, harness: Harness) -> None:
        harness.settings.upload_dir.mkdir(parents=True, exist_ok=True)
        stored = harness.settings.upload_dir / f"{CHECKSUM}.pdf"
        stored.write_bytes(PDF_BYTES)
        paper = make_paper(storage_path=str(stored), title="Attention Is All You Need")
        harness.uow.papers.papers.append(paper)

        response = harness.client.get(f"/v1/papers/{paper.id}/file")

        disposition = response.headers["content-disposition"]
        assert disposition.startswith("inline")
        assert "Attention%20Is%20All%20You%20Need.pdf" in disposition

    def test_an_unknown_id_is_a_404(self, harness: Harness) -> None:
        response = harness.client.get(f"/v1/papers/{uuid.uuid4()}/file")

        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"

    def test_a_file_missing_from_disk_is_a_404_not_a_500(self, harness: Harness) -> None:
        """The default fixture's storage_path points at nothing on disk --
        exactly the state a paper whose upload directory was wiped would be
        in."""
        paper = make_paper()
        harness.uow.papers.papers.append(paper)

        response = harness.client.get(f"/v1/papers/{paper.id}/file")

        assert response.status_code == 404


class TestReindex:
    def test_is_accepted_and_queued(self, harness: Harness) -> None:
        paper = make_paper()
        harness.uow.papers.papers.append(paper)

        response = harness.client.post(f"/v1/papers/{paper.id}/reindex")

        assert response.status_code == 202
        assert response.json()["status"] == "queued"
        assert response.json()["type"] == "reindex"

    def test_an_empty_body_queues_a_refresh(self, harness: Harness) -> None:
        paper = make_paper()
        harness.uow.papers.papers.append(paper)

        harness.client.post(f"/v1/papers/{paper.id}/reindex")

        job_type, function_path, args = harness.jobs.enqueued[0]
        assert job_type is models.JobType.REINDEX
        assert function_path == "core.tasks.reindex_paper"
        assert args == (str(paper.id), None)

    def test_an_embedding_model_queues_a_migration(self, harness: Harness) -> None:
        paper = make_paper()
        harness.uow.papers.papers.append(paper)

        response = harness.client.post(
            f"/v1/papers/{paper.id}/reindex", json={"embedding_model": "e5-base"}
        )

        assert response.status_code == 202
        _, _, args = harness.jobs.enqueued[0]
        assert args == (str(paper.id), "e5-base")

    def test_the_job_detail_names_what_was_asked(self, harness: Harness) -> None:
        paper = make_paper()
        harness.uow.papers.papers.append(paper)

        body = harness.client.post(
            f"/v1/papers/{paper.id}/reindex", json={"embedding_model": "e5-base"}
        ).json()

        assert body["detail"] == {
            "kind": "reindex",
            "paper_id": str(paper.id),
            "embedding_model": "e5-base",
        }

    def test_an_unknown_id_is_a_404(self, harness: Harness) -> None:
        response = harness.client.post(f"/v1/papers/{uuid.uuid4()}/reindex")

        assert response.status_code == 404

    def test_an_unknown_id_queues_nothing(self, harness: Harness) -> None:
        harness.client.post(f"/v1/papers/{uuid.uuid4()}/reindex")

        assert harness.jobs.enqueued == []

    def test_an_unknown_field_is_refused(self, harness: Harness) -> None:
        paper = make_paper()
        harness.uow.papers.papers.append(paper)

        response = harness.client.post(
            f"/v1/papers/{paper.id}/reindex", json={"embedding_modle": "e5-base"}
        )

        assert response.status_code == 422


class TestDelete:
    def test_removes_the_paper_and_its_vectors(self, harness: Harness) -> None:
        paper = make_paper()
        harness.uow.papers.papers.append(paper)

        response = harness.client.delete(f"/v1/papers/{paper.id}")

        assert response.status_code == 204
        assert harness.uow.papers.deleted == [paper.id]
        assert harness.vector_store.deleted == [CHECKSUM]

    def test_an_unknown_id_is_a_404(self, harness: Harness) -> None:
        assert harness.client.delete(f"/v1/papers/{uuid.uuid4()}").status_code == 404

    def test_an_unknown_id_touches_neither_store(self, harness: Harness) -> None:
        harness.client.delete(f"/v1/papers/{uuid.uuid4()}")

        assert harness.vector_store.deleted == []
