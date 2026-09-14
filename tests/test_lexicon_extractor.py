from lecturevault.lexicon.extract import TechnicalTermExtractor
from lecturevault.lexicon.models import LexiconSource


def test_extractor_builds_canonical_terms_aliases_and_visual_support():
    sources = [
        LexiconSource(
            source_type="RESOURCE_BLOCK",
            text=(
                "Autocorrelation Function (ACF) is important in time series analysis. "
                "The ACF summarizes serial dependence. Partial Autocorrelation Function (PACF) "
                "is also used. Stationarity and autocorrelation are core concepts."
            ),
            weight=1.0,
            resource_pk="r1",
            version_pk="v1",
            block_pk="b1",
            resource_type="LECTURE_SLIDE",
            resource_name="W1+2_intro.pptx",
            locator={"slide": 12},
        ),
        LexiconSource(
            source_type="RESOURCE_BLOCK",
            text="The autocorrelation function appears again. Stationarity is required for this process.",
            weight=1.0,
            resource_pk="r2",
            version_pk="v2",
            block_pk="b2",
            resource_type="LAB_PRACTICE",
            resource_name="Week02_lab.pptx",
            locator={"slide": 4},
        ),
        LexiconSource(
            source_type="VISUAL_ANALYSIS",
            text="The ACF plot shows gradually decaying autocorrelation across lags.",
            weight=1.8,
            resource_pk="r1",
            version_pk="v1",
            visual_pk="vis1",
            analysis_pk="ana1",
            resource_type="LECTURE_SLIDE",
            resource_name="W1+2_intro.pptx",
            locator={"slide": 13},
        ),
    ]
    terms = TechnicalTermExtractor(min_score=3.5, min_occurrences=1).extract(sources)
    acf = next(term for term in terms if term.canonical_term.lower() == "autocorrelation function")
    assert "ACF" in acf.aliases
    assert acf.resource_count == 2
    assert acf.visual_support_count == 1
    assert acf.score > 5
    assert any(term.canonical_term.lower() == "stationarity" for term in terms)


def test_extractor_does_not_promote_obvious_admin_or_layout_noise():
    source = LexiconSource(
        source_type="RESOURCE_BLOCK",
        text=(
            "Assignment assignment assignments. Participant participation presentation. "
            "FINAL TEAM SERIES NO. Autocorrelation autocorrelation and forecasting forecasting."
        ),
        weight=1.0,
        resource_pk="r1",
        version_pk="v1",
        block_pk="b1",
        resource_type="LECTURE_SLIDE",
        resource_name="slide.pptx",
        locator={"slide": 1},
    )
    terms = TechnicalTermExtractor(min_score=1.0, min_occurrences=1).extract([source])
    names = {term.canonical_term.casefold() for term in terms}
    assert "assignment" not in names
    assert "assignments" not in names
    assert "participant" not in names
    assert "participation" not in names
    assert "presentation" not in names
    assert "final" not in names
    assert "team" not in names
    assert "series" not in names
    assert "no" not in names
    assert "autocorrelation" in names
    assert "forecasting" in names
