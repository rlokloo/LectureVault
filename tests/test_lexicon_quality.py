from lecturevault.db.models import CourseLexiconTerm
from lecturevault.lexicon.quality import STTTermQualityGate, morphology_family


def _term(name: str, term_type: str = "TERM", score: float = 8.0, occ: int = 4, resources: int = 2):
    return CourseLexiconTerm(
        term_pk="t",
        build_pk="b",
        course_pk="c",
        canonical_term=name,
        normalized_term=name.lower(),
        term_type=term_type,
        score=score,
        occurrence_count=occ,
        resource_count=resources,
        visual_support_count=0,
        status="ACTIVE",
        created_at="now",
    )


def test_stt_quality_gate_filters_generic_and_suspicious_terms():
    gate = STTTermQualityGate()
    assert not gate.evaluate(_term("assignment")).eligible
    assert not gate.evaluate(_term("NO", "ACRONYM")).eligible
    assert not gate.evaluate(_term("components Trend", "PHRASE")).eligible
    assert not gate.evaluate(_term("Australian", resources=1)).eligible
    assert gate.evaluate(_term("Autocorrelation Function", "PHRASE")).eligible
    assert gate.evaluate(_term("OLS", "ACRONYM", resources=1, occ=2)).eligible


def test_morphology_family_deduplicates_simple_plurals():
    assert morphology_family("residual") == morphology_family("residuals")
    assert morphology_family("assignment") == morphology_family("assignments")
