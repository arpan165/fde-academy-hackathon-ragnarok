from pathlib import Path

from app.rag.ingest import IngestionConfig, ingest_data_room
from app.rag.models import RetrievalQuery
from app.rag.retrieval import HybridRetriever


ROOT = Path(__file__).parents[1]


def test_ingestion_excludes_archive_by_default():
    chunks = ingest_data_room(IngestionConfig(ROOT / "data"))
    assert not any("_archive" in chunk.metadata.source_path for chunk in chunks)


def test_ingestion_preserves_provenance_and_sheet_metadata():
    chunks = ingest_data_room(IngestionConfig(ROOT / "data"))
    assert chunks
    assert all(chunk.metadata.source_file for chunk in chunks)
    assert all(chunk.metadata.parent_id for chunk in chunks)


def test_retrieval_excludes_foreign_and_under_review_sources():
    chunks = ingest_data_room(IngestionConfig(ROOT / "data"))
    results = HybridRetriever(chunks).search(RetrievalQuery("customer update frequency"), top_k=20)
    assert results
    assert all(result.chunk.metadata.status not in {"foreign", "under_review"} for result in results)


def test_retrieval_can_filter_to_policy_documents():
    chunks = ingest_data_room(IngestionConfig(ROOT / "data"))
    results = HybridRetriever(chunks).search(
        RetrievalQuery("reporting deadline", document_roles=("policy_wording",)), top_k=5
    )
    assert results
    assert all(result.chunk.metadata.document_role == "policy_wording" for result in results)


def test_media_sources_are_not_silently_dropped():
    chunks = ingest_data_room(IngestionConfig(ROOT / "data"))
    media = [chunk for chunk in chunks if chunk.metadata.source_file.endswith((".wav", ".png", ".jpg"))]
    assert media
    assert all(chunk.metadata.extraction_method for chunk in media)
