from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Iterable

from lecturevault.db.models import CourseLexiconAlias, CourseLexiconEvidence, CourseLexiconTerm
from .extract import normalize_term
from .acronyms import aligned_long_form, definition_candidates, is_acronym_shape

QUALITY_POLICY_VERSION = "stage611-quality-v3"

# Words that may legitimately belong to the broad course corpus but are poor
# acoustic-bias hints because they are generic administrative / discourse terms.
_GENERIC_STT_TERMS = {
    "assignment", "assignments", "component", "components", "participant", "participants",
    "participation", "presentation", "presentations", "understanding", "understand",
    "historical", "technique", "techniques", "example", "examples", "final", "team",
    "chapter", "lecture", "slide", "note", "notes", "week", "lab", "homework",
}

# Legacy layout exclusions remain narrow; all other uppercase candidates must
# pass positive validation rather than an ever-growing ordinary-word blacklist.
_SUSPICIOUS_ACRONYMS = {
    "NO", "FINAL", "TEAM", "SERIES", "PART", "WEEK", "LAB", "DATA", "TIME", "NOTE",
}

_GENERIC_LEADING_WORDS = {
    "component", "components", "assignment", "assignments", "participant", "participants",
    "presentation", "presentations", "understanding", "historical",
}

_SINGLE_TERM_ALLOW = {
    "stationarity", "stationary", "nonstationary", "autocorrelation", "autocovariance",
    "correlation", "covariance", "variance", "residual", "residuals", "trend", "seasonality",
    "forecast", "forecasting", "prediction", "estimation", "regression", "smoothing",
    "decomposition", "differencing", "difference", "lag", "lags", "likelihood", "outlier",
    "outliers", "heteroscedasticity", "heteroskedasticity", "homoscedasticity", "frequency",
    "periodicity", "statistics", "probability", "parameter", "parameters", "innovation",
    "innovations", "정상성", "시계열", "자기상관", "자기공분산", "회귀", "잔차", "추세",
    "계절성", "예측", "차분", "시차", "분산", "공분산", "상관",
}


# Domain vocabulary, not inferred long-form relationships. These strings still
# have to be observed in source text. ML/LMS/EOD deliberately require written
# context or explicit per-course review; they are not permanently blacklisted.
_DOMAIN_ACRONYMS = frozenset({
    "ACF", "PACF", "AR", "MA", "ARMA", "ARIMA", "ARIMAX", "SARIMA", "SARIMAX",
    "ARCH", "GARCH", "VAR", "VECM", "OLS", "GLS", "WLS", "MLE", "MSE", "RMSE",
    "MAE", "MAPE", "SMAPE", "AIC", "AICC", "BIC", "HQIC", "ADF", "KPSS", "FFT",
    "DFT", "STL", "ETS",
})


def is_known_domain_acronym(value: str) -> bool:
    """Return whether ``value`` is an already-known technical acronym surface.

    Stage 7 uses this only as a *protection* rule: a valid-looking known acronym
    such as MAE must not be rewritten to a nearby acronym merely because edit
    distance is small.  It does not create aliases or grant lecture relevance.
    """
    return str(value).strip().upper() in _DOMAIN_ACRONYMS
_SAFE_PLURALS = {
    plural: singular for singular, plural in (
        ("residual", "residuals"), ("parameter", "parameters"),
        ("innovation", "innovations"), ("forecast", "forecasts"), ("lag", "lags"),
        ("model", "models"), ("function", "functions"), ("test", "tests"),
        ("error", "errors"), ("root", "roots"), ("coefficient", "coefficients"),
        ("estimator", "estimators"), ("outlier", "outliers"),
        ("assignment", "assignments"), ("distribution", "distributions"),
        ("interval", "intervals"), ("window", "windows"), ("filter", "filters"),
        ("method", "methods"), ("algorithm", "algorithms"),
    )
}
_FRAGMENT_LEADERS = {
    "any", "some", "each", "every", "this", "that", "these", "those", "such", "both",
    # Assignment / prose imperatives that create sentence fragments rather than acoustic terms.
    "compute", "write", "create", "perform", "make", "implement", "calculate", "return", "plot",
}


def morphology_family(text: str) -> str:
    # No general trailing-s stemmer: bias, series, analysis and statistics must
    # not be damaged; least squares and unrelated concepts stay distinct.
    return " ".join(_SAFE_PLURALS.get(t, t) for t in normalize_term(text).split())


def _malformed_phrase(normalized: str) -> bool:
    if re.match(r"^(?:s\s+|part\s*\d+\b)", normalized):
        return True
    tokens = normalized.split()
    if len(tokens) >= 2 and tokens[0] in (_GENERIC_LEADING_WORDS | _FRAGMENT_LEADERS):
        return True
    return len(tokens) >= 2 and "s" in tokens[:-1]


@dataclass(frozen=True)
class STTEligibility:
    eligible: bool
    family_key: str
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class AliasEligibility:
    alias: str
    eligible: bool
    reason: str


class STTTermQualityGate:
    """Keep broad candidates auditable; select stricter acoustic hints.

    Review settings are local to a course. A review grants eligibility, not a
    fabricated alias definition, a professor claim, or automatic transcription.
    """
    def __init__(self, *, reviewed_terms: Iterable[str] = (),
                 reviewed_acronyms: Iterable[str] = (), blocked_terms: Iterable[str] = ()):
        self.reviewed_terms = frozenset(normalize_term(t) for t in reviewed_terms)
        self.reviewed_acronyms = frozenset(str(t).strip().upper() for t in reviewed_acronyms)
        self.blocked_terms = frozenset(normalize_term(t) for t in blocked_terms)

    def policy_signature(self) -> dict:
        return {
            "version": QUALITY_POLICY_VERSION,
            "reviewed_terms": sorted(self.reviewed_terms),
            "reviewed_acronyms": sorted(self.reviewed_acronyms),
            "blocked_terms": sorted(self.blocked_terms),
        }

    def validate_alias(self, canonical: str, alias: str, source_texts: Iterable[str]) -> AliasEligibility:
        normalized = normalize_term(alias)
        if normalized in self.blocked_terms or not self.alias_eligible(alias):
            return AliasEligibility(alias, False, "alias_surface_rejected")
        if morphology_family(alias) == morphology_family(canonical):
            return AliasEligibility(alias, True, "safe_surface_variant")
        if not is_acronym_shape(alias):
            return AliasEligibility(alias, False, "unverified_non_acronym_alias")
        aligned = aligned_long_form(alias, canonical)
        if not aligned or normalize_term(aligned) != normalize_term(canonical):
            return AliasEligibility(alias, False, "short_long_alignment_failed")
        for text in source_texts:
            for definition in definition_candidates(text):
                if (definition.short_form == alias and definition.long_form
                        and normalize_term(definition.long_form) == normalize_term(canonical)):
                    return AliasEligibility(alias, True, "aligned_written_definition")
        return AliasEligibility(alias, False, "missing_written_definition_evidence")

    def evaluate(self, term: CourseLexiconTerm,
                 aliases: Iterable[CourseLexiconAlias] = (),
                 evidence: Iterable[CourseLexiconEvidence] = (),
                 *, validated_aliases: tuple[str, ...] | None = None) -> STTEligibility:
        normalized = normalize_term(term.canonical_term)
        family = morphology_family(term.canonical_term)
        evidence = tuple(evidence)
        reasons: list[str] = []
        def reject(reason: str) -> STTEligibility:
            return STTEligibility(False, family, (reason,))
        if term.status != "ACTIVE":
            return reject("inactive_term")
        if not normalized or normalized in self.blocked_terms:
            return reject("course_policy_blocked")
        if term.term_type == "CODE_IDENTIFIER":
            return reject("code_identifier_not_acoustic_hint")
        if term.resource_count < 1 or term.occurrence_count < 1:
            return reject("no_resource_text_support")
        if validated_aliases is None:
            texts = [ev.matched_text for ev in evidence if ev.source_type == "RESOURCE_BLOCK"]
            validated_aliases = tuple(a.alias for a in aliases
                                      if self.validate_alias(term.canonical_term, a.alias, texts).eligible)
        raw = term.canonical_term.strip()
        reviewed = normalized in self.reviewed_terms or raw.upper() in self.reviewed_acronyms
        if reviewed:
            reasons.append("course_reviewed_term")
        elif normalized in _GENERIC_STT_TERMS:
            return reject("generic_term")
        elif _malformed_phrase(normalized):
            return reject("malformed_phrase")
        elif term.term_type == "ACRONYM" or is_acronym_shape(raw):
            if raw.upper() in _SUSPICIOUS_ACRONYMS:
                return reject("layout_or_ordinary_uppercase")
            if raw.upper() in _DOMAIN_ACRONYMS:
                reasons.append("domain_acronym_observed")
            elif normalized in _SINGLE_TERM_ALLOW:
                reasons.append("domain_term_uppercase_not_acronym")
            else:
                return reject("unverified_acronym_requires_context_or_review")
        else:
            if term.score < 5.0:
                return reject("low_score")
            if term.occurrence_count < 2 and term.resource_count < 2 and not validated_aliases:
                return reject("weak_support")
            if " " not in normalized and normalized not in _SINGLE_TERM_ALLOW and not validated_aliases:
                return reject("unreviewed_single_word_or_entity")
            reasons.append("grounded_term")
        if term.resource_count >= 2:
            reasons.append("multi_resource")
        if any(is_acronym_shape(alias) for alias in validated_aliases):
            reasons.append("validated_acronym_alias")
        if any(ev.source_type == "VISUAL_ANALYSIS" for ev in evidence):
            reasons.append("visual_support")
        return STTEligibility(True, family, tuple(dict.fromkeys(reasons)))

    @staticmethod
    def alias_eligible(alias: str) -> bool:
        normalized = normalize_term(alias)
        return bool(normalized and normalized not in _GENERIC_STT_TERMS
                    and alias.strip() not in _SUSPICIOUS_ACRONYMS
                    and not _malformed_phrase(normalized))
