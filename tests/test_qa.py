from contextvault.qa import invalid_citations


def test_invalid_citations_reports_out_of_range_markers() -> None:
    assert invalid_citations("Evidence [1] and [3], but [0] and [8].", 3) == [0, 8]


def test_invalid_citations_accepts_valid_markers_and_duplicates() -> None:
    assert invalid_citations("Both [1] and [2], again [1].", 2) == []


def test_invalid_citations_ignores_non_numeric_brackets() -> None:
    assert invalid_citations("Literal [source] and [abc] markers.", 2) == []


def test_invalid_citations_with_no_retrieved_excerpts() -> None:
    assert invalid_citations("No evidence [1].", 0) == [1]
