from backend.scraper.sources.llm_assisted import _queries


def test_llm_queries_accepts_json_array_and_deduplicates():
    assert _queries("product manager", '["product manager", "Product Manager", "technical product manager"]') == [
        "product manager", "technical product manager"
    ]


def test_llm_queries_falls_back_to_original_intent():
    assert _queries("data analyst", "not json") == ["data analyst"]
