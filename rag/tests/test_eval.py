import pytest

from rag.app.store import split_text
from rag.eval.evaluate import percentile, score_case


def test_split_text_preserves_overlap_and_normalizes_whitespace():
    chunks = split_text("abcd efgh ijkl", size=8, overlap=3)

    assert chunks == ["abcd efg", "efgh ijk", "ijkl"]


def test_split_text_rejects_invalid_overlap():
    with pytest.raises(ValueError, match="overlap smaller than size"):
        split_text("content", size=4, overlap=4)


def test_score_case_measures_gold_retrieval_and_answer_terms():
    case = {
        "gold_document_id": "gold",
        "expected_terms": ["pgvector", "full-text"],
    }

    hit, accuracy = score_case(
        case,
        [{"document_id": "gold"}],
        "Uses pgvector with PostgreSQL full-text ranking.",
    )

    assert hit is True
    assert accuracy == 1.0


def test_percentile_uses_nearest_rank_for_latency_samples():
    assert percentile([30.0, 10.0, 20.0], 0.95) == 30.0
    with pytest.raises(ValueError, match="at least one observation"):
        percentile([], 0.5)
