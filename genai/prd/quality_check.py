
import re
from typing import List, Optional, Union

from genai.prd.schema import PRD
from genai.prd.text_utils import normalize_prd_text


# Mapping of reliable word-based numbers to digit representations.
_WORD_NUMBER_REPLACEMENTS = [
    # Multipliers and compound numbers (longest matches first)
    (r"\b(?:a|one)\s+million\b", "1000000"),
    (r"\bten\s+thousand\b", "10000"),
    (r"\bfive\s+thousand\b", "5000"),
    (r"\btwo\s+thousand\b", "2000"),
    (r"\b(?:a|one)\s+thousand\b", "1000"),
    (r"\bnine\s+hundred\b", "900"),
    (r"\beight\s+hundred\b", "800"),
    (r"\bseven\s+hundred\b", "700"),
    (r"\bsix\s+hundred\b", "600"),
    (r"\bfive\s+hundred\b", "500"),
    (r"\bfour\s+hundred\b", "400"),
    (r"\bthree\s+hundred\b", "300"),
    (r"\btwo\s+hundred\b", "200"),
    (r"\b(?:a|one)\s+hundred\b", "100"),
    # Shorthand notation with 'k' (e.g. 10k -> 10000)
    (r"\b(\d+)\s*k\b", r"\g<1>000"),
    # Spelled-out percentages
    (r"\bninety[\s-]nine\s+point\s+nine\b", "99.9"),
    (r"\bninety[\s-]nine\s+point\s+five\b", "99.5"),
    (r"\bninety[\s-]nine\b", "99"),
    (r"\bninety[\s-]five\b", "95"),
    # Small single-digit words
    (r"\bone\b", "1"),
    (r"\btwo\b", "2"),
    (r"\bthree\b", "3"),
    (r"\bfour\b", "4"),
    (r"\bfive\b", "5"),
    (r"\bsix\b", "6"),
    (r"\bseven\b", "7"),
    (r"\beight\b", "8"),
    (r"\bnine\b", "9"),
    (r"\bten\b", "10"),
]


def _normalize_number_words(text: str) -> str:
    """
    Replace reliably recognizable word-based numbers with digits.

    Ambiguous or unreliably matched words are intentionally left unchanged
    so that conservative warnings are retained.
    """
    normalized = text
    for pattern, replacement in _WORD_NUMBER_REPLACEMENTS:
        normalized = re.sub(pattern, replacement, normalized, flags=re.IGNORECASE)
    return normalized


def _extract_numbers(text: str) -> List[str]:
    """
    Extract all numeric tokens from text as normalised strings.

    Captures integers, decimals, numbers with comma separators
    (e.g. "10,000" -> "10000"), shorthand numbers (e.g. "10k" -> "10000"),
    and reliable word-based numbers (e.g. "five hundred" -> "500").
    Strips trailing percent signs so "99.9%" and "99.9 percent" both normalise to "99.9".
    Returns an empty list when no numbers are present.
    """
    # Remove comma separators so "10,000" and "10000" compare equally.
    cleaned = text.replace(",", "")
    cleaned = _normalize_number_words(cleaned)
    # Match decimal or integer tokens.
    return re.findall(r"\d+(?:\.\d+)?", cleaned)


# Passive exclusion phrasing places the feature before the negation, for
# example "external payment processing is not required". The subject is
# limited to a few words so the clause cannot swallow a whole sentence.
_PASSIVE_EXCLUSION_PATTERN = re.compile(
    r"\b((?:[a-z][a-z0-9'-]*\s+){0,3}[a-z][a-z0-9'-]*)"
    r"\s+(?:is|are)\s+not\s+"
    r"(?:required|needed|supported|allowed|permitted|included|provided|"
    r"available|desired)\b"
)

# Clauses where features are explicitly deferred or set aside for discussion
# (e.g. "while user authentication, calendar integration, and cross-device synchronization require further discussion").
_DEFERRED_DISCUSSION_PATTERN = re.compile(
    # The leading "while"/"with" anchor normally opens the clause. When the
    # anchor falls back to ^/[.;], the captured list must not itself swallow a
    # "while"/"with" token (which would overrun into the previous sentence), so
    # those tokens are excluded from the loop class.
    r"(?:\b(?:while|with)\s+|(?:^|[.;])\s*)"
    r"((?:(?!while\b|with\b)[a-z0-9'-]+(?:\s*,\s*|\s+and\s+|\s+or\s+|\s+)){0,8}[a-z0-9'-]+)"
    r"\s+(?:require|requires|is\s+subject\s+to|are\s+subject\s+to|needs?)\s+"
    r"(?:further\s+discussion|further\s+review|stakeholder\s+discussion|stakeholder\s+review|later\s+discussion)\b",
    re.IGNORECASE,
)


# Resource, budget, or scheduling constraints (for example "no budget" or
# "without extra funding") describe non-functional constraints, not excluded
# product features. They must not be extracted as feature exclusions, because
# that would produce a spurious "missing from out_of_scope" warning.
_RESOURCE_CONSTRAINT_WORDS = {
    "budget", "budgets", "money", "cost", "costs", "funding", "funds", "fund",
    "resource", "resources", "capital", "investment", "finance", "financing",
    "cash", "revenue", "deadline", "deadlines", "schedule", "staff",
    "staffing", "manpower", "equipment", "hardware", "licence", "licences",
    "license", "licenses",
}

# Pronouns and relative clauses that can leak out of a broad deferral sentence
# (for example ", which require further discussion") and must never be treated
# as an excluded feature name.
_PHRASE_FRAGMENT_STOPWORDS = {
    "which", "that", "who", "whose", "what", "where", "this", "these", "those"
}

# Trailing relative-clause fragments (for example "reminders that" or a bare
# "which") that may remain after splitting a deferral list on commas or
# conjunctions. They are not feature names.
_TRAILING_FRAGMENT_PATTERN = re.compile(
    r"\s+(?:which|that|who|whose|this|these|those)\s*$", re.IGNORECASE
)

# Modifier words that can accompany a resource constraint without changing its
# meaning (for example "extra budget" or "additional funding").
_CONSTRAINT_MODIFIER_WORDS = {
    "the", "a", "an", "any", "extra", "additional", "more", "much", "enough",
    "sufficient", "new", "unlimited", "limited", "external", "internal",
}


def _is_resource_constraint_clause(clause: str) -> bool:
    """Return True when a clause names only a resource/budget constraint."""
    words = re.findall(r"[a-z]+", clause.lower())
    if not words or not any(w in _RESOURCE_CONSTRAINT_WORDS for w in words):
        return False
    return all(
        w in _RESOURCE_CONSTRAINT_WORDS or w in _CONSTRAINT_MODIFIER_WORDS
        for w in words
    )


def _extract_exclusion_clauses(text: str) -> List[str]:
    """
    Extract phrases describing explicitly excluded features from text.

    Matches clauses introduced by:
    - any negated modal, e.g. "does not include", "will not support", "cannot share"
    - negated contractions, e.g. "won't offer", "doesn't allow"
    - exclude / excluding
    - no (e.g. "no social sharing"); "no longer" is deliberately not treated
      as an exclusion because it usually negates a previous exclusion.
    - without (e.g. "without email notifications")
    - out of scope: ...
    - never + verb (e.g. "never allow guest checkout")
    - other exclusion verbs, e.g. "omit", "avoid", "prohibit", "forbid"
    """
    # Verbs that commonly introduce the excluded feature after a negation.
    exclusion_verb = (
        r"(?:include|support|add|build|allow|have|offer|provide|cover|handle|"
        r"implement|use|contain|show|feature|share|process|sell|send|create|"
        r"store|collect|track|display|require|need|accept|enable)"
    )
    exclusion_pattern = (
        r"\b(?:"
        # Negated modals: covers does not / will not / cannot, etc.
        rf"(?:do|does|did|will|would|shall|should|must|cannot|can|could|may|might)\s+"
        rf"not\s+{exclusion_verb}|"
        # Negated contractions such as won't, doesn't, can't.
        rf"(?:don't|doesn't|didn't|won't|wouldn't|can't|couldn't|shouldn't|mustn't|"
        rf"isn't|aren't)\s+{exclusion_verb}|"
        r"exclude|excluding|"
        # "no" must NOT consume the following space, otherwise the outer \s+
        # below cannot match and single-spaced exclusions like "no email" fail.
        r"no(?!\s+longer\b)|"
        r"without|"
        r"out\s+of\s+scope(?:\s+is|\s+are|:)?|"
        rf"never\s+{exclusion_verb}|"
        # Other explicit exclusion verbs.
        r"avoid|omit|prohibit|forbid|disallow|skip"
        r")\s+([^.;\n]+)"
    )
    clauses = []

    def _add(raw: str) -> None:
        # Trim quotes, then leading conjunctions, prepositions, or articles, so list items such
        # as "and native Android or iOS applications" or "while user authentication" yield the feature phrase.
        cleaned = raw.strip().strip("'\"").strip()
        cleaned = re.sub(
            r"^(?:and|or|nor|the|a|an|while|with)\s+", "", cleaned, flags=re.IGNORECASE
        ).strip()
        # Remove trailing relative-pronoun fragments (for example "reminders
        # that" or a bare "which") so they are never recorded as exclusions,
        # and skip whole clauses that start with one (for example "which items").
        while True:
            stripped = _TRAILING_FRAGMENT_PATTERN.sub("", cleaned).strip()
            if stripped == cleaned:
                break
            cleaned = stripped
        words = cleaned.split()
        if words and words[0].lower() in _PHRASE_FRAGMENT_STOPWORDS:
            return
        if (
            cleaned
            and len(cleaned) > 2
            and cleaned.lower()
            not in {"include", "support", "feature", "features", "system"}
            | _PHRASE_FRAGMENT_STOPWORDS
            and not _is_resource_constraint_clause(cleaned)
            and cleaned not in clauses
        ):
            clauses.append(cleaned)

    for match in re.finditer(exclusion_pattern, text.lower()):
        raw_clause = match.group(1).strip()
        # A comma-separated list is split on commas only, so a coordinated
        # trailing item such as "native Android or iOS applications" stays a
        # single exclusion instead of being fragmented into "native Android"
        # and "iOS applications". Clauses with no comma are split on the
        # conjunctions.
        if "," in raw_clause:
            parts = raw_clause.split(",")
        else:
            parts = re.split(r"\b(?:and|or|nor)\b", raw_clause)
        for part in parts:
            _add(part)

    # Passive exclusions, e.g. "external payment processing is not required".
    for match in _PASSIVE_EXCLUSION_PATTERN.finditer(text.lower()):
        _add(match.group(1))

    # Clauses where features require further discussion / are deferred
    for match in _DEFERRED_DISCUSSION_PATTERN.finditer(text.lower()):
        raw_clause = match.group(1).strip()
        if "," in raw_clause:
            parts = raw_clause.split(",")
        else:
            parts = re.split(r"\b(?:and|or|nor)\b", raw_clause)
        for part in parts:
            _add(part)

    return clauses


# Connective words that carry no feature meaning. They are stripped before a
# requirement or out-of-scope item is compared against an exclusion clause.
_EXCLUSION_MATCH_STOPWORDS = {"include", "support", "feature", "features", "system"}
# Out-of-scope comparisons additionally ignore the generic word "module".
_SCOPE_MATCH_STOPWORDS = _EXCLUSION_MATCH_STOPWORDS | {"module"}


def _is_fr_explicitly_excluded(
    requirement_title: str, requirement_desc: str, problem_statement: str
) -> bool:
    """
    Return True if the requirement matches any feature explicitly excluded
    in the problem statement.
    """
    exclusions = _extract_exclusion_clauses(problem_statement)
    if not exclusions:
        return False

    req_text = f"{requirement_title} {requirement_desc}".lower()
    for excl in exclusions:
        # Match on whole-word boundaries so a short exclusion such as "ads"
        # cannot falsely match an unrelated word such as "uploads".
        if re.search(r"\b" + re.escape(excl) + r"\b", req_text):
            return True
        excl_words = [
            w for w in excl.split()
            if len(w) > 3 and w not in _EXCLUSION_MATCH_STOPWORDS
        ]
        if excl_words and all(w in req_text for w in excl_words):
            return True
    return False


# Generic placeholder items representing no exclusions.
_GENERIC_OUT_OF_SCOPE_PLACEHOLDERS = {
    "nothing",
    "none",
    "none identified",
    "none specified",
    "none at this stage",
    "n/a",
    "not applicable",
    "no extra features",
    "nothing excluded",
    "no exclusions",
    "no items out of scope",
    "none noted",
}


def _is_out_of_scope_grounded(item: str, problem_statement: str) -> bool:
    """
    Return True if an item in out_of_scope is supported by an explicit exclusion
    in the problem statement, or if it is a generic placeholder.
    """
    cleaned_item = item.strip().lower()
    if cleaned_item in _GENERIC_OUT_OF_SCOPE_PLACEHOLDERS:
        return True

    exclusion_clauses = _extract_exclusion_clauses(problem_statement)
    if not exclusion_clauses:
        return False

    for clause in exclusion_clauses:
        clause_clean = clause.strip().lower()
        if clause_clean in cleaned_item or cleaned_item in clause_clean:
            return True
        clause_words = [
            w for w in clause_clean.split()
            if len(w) > 3 and w not in _SCOPE_MATCH_STOPWORDS
        ]
        item_words = [
            w for w in cleaned_item.split()
            if len(w) > 3 and w not in _SCOPE_MATCH_STOPWORDS
        ]
        if clause_words and all(w in cleaned_item for w in clause_words):
            return True
        if item_words and all(w in clause_clean for w in item_words):
            return True

    return False


# Phrasings that state a first-version or simplicity constraint. When such a
# constraint is present, an empty out_of_scope merits a review prompt; when it
# is absent, an empty out_of_scope is valid because prompt rule 19 forbids
# inventing exclusions the problem statement does not state.
_SCOPE_LIMITING_CONSTRAINT_PATTERN = re.compile(
    r"\b(?:"
    r"first\s+(?:version|release|iteration|pass|cut)|"
    r"initial\s+(?:version|release|iteration)|"
    r"minimum\s+viable(?:\s+product)?|\bmvp\b|"
    r"proof\s+of\s+concept|\bpoc\b|prototype|"
    r"(?:keep|start|begin)\s+"
    r"(?:it|things|the\s+(?:first\s+version|initial\s+version|first\s+release|"
    r"initial\s+release|scope|feature\s+set|version))\s+"
    r"(?:simple|small|minimal|basic|lean|focused)|"
    r"simple\s+(?:first|initial)\s+(?:version|release)|"
    r"simple\s+for\s+(?:a\s+)?(?:beginner|new|small|first)|"
    r"basic\s+(?:first\s+)?version|"
    r"phase\s*(?:1|one)\b|"
    r"keep\s+(?:the\s+)?scope\s+(?:small|minimal|limited|narrow)|"
    r"focus\s+on\s+the\s+basics|"
    r"as\s+simple\s+as\s+possible"
    r")",
    re.IGNORECASE,
)

_RESPONSIVENESS_PATTERN = re.compile(
    r"\b(?:"
    r"responsive(?:\s+(?:design|interface|layout|ui|web))?|"
    r"mobile\s+(?:and|or|&)\s+desktop|"
    r"desktop\s+(?:and|or|&)\s+mobile|"
    r"screen\s+sizes?|"
    r"viewport"
    r")\b",
    re.IGNORECASE,
)


def _has_scope_limiting_constraint(problem_statement: str) -> bool:
    """Return True when the problem statement states a first-version or
    simplicity constraint that might imply scope boundaries worth recording."""
    return bool(_SCOPE_LIMITING_CONSTRAINT_PATTERN.search(problem_statement))


_DOMAIN_ENTITY_WORDS = {
    "patient", "patients", "doctor", "doctors", "user", "users",
    "student", "students", "client", "clients", "customer", "customers",
    "system", "systems", "app", "application", "portal", "service",
    "feature", "features", "module", "option", "tools", "tool",
    "management", "details", "functionality", "flow", "item", "items",
    "device", "devices", "computer", "computers",
}


def _extract_feature_terms(title: str) -> List[str]:
    """
    Extract substantive feature phrases and key action words from a title,
    excluding common domain entity nouns (e.g. 'doctor', 'patient', 'user').
    """
    terms = []
    title_clean = title.strip().lower()
    title_words = [
        w for w in re.findall(r"\b[a-zA-Z]{3,}\b", title_clean)
        if w not in _DOMAIN_ENTITY_WORDS
    ]
    if title_words:
        terms.append(title_clean)
        parts = re.split(r"\b(?:and|or|&)\b|[,/]", title_clean)
        for part in parts:
            part_clean = part.strip()
            part_words = [
                w for w in re.findall(r"\b[a-zA-Z]{3,}\b", part_clean)
                if w not in _DOMAIN_ENTITY_WORDS
            ]
            if len(part_words) >= 1 and len(part_clean) > 3:
                terms.append(part_clean)
        for w in title_words:
            if len(w) > 3:
                terms.append(w)
    elif len(title_clean.split()) >= 2:
        # A title composed entirely of generic domain nouns (for example
        # "User management" or "Feature management") still names a feature.
        # Fall back to the whole title so cross-section consistency checks
        # (assumptions vs Proposed requirements / Out-of-Scope items) can
        # still detect it. Single generic words are intentionally skipped to
        # avoid excessive noise.
        terms.append(title_clean)
    return terms


# Leading status labels that an out-of-scope item may carry when it restates a
# deferred feature (for example "Deferred: Cross-device synchronization" or
# "Out of scope for initial release: Calendar integration"). The label
# describes the item's status, not the feature itself, so it is stripped
# before feature terms are extracted for cross-section consistency checks.
_SCOPE_ITEM_STATUS_LABEL_PATTERN = re.compile(
    r"^(?:"
    r"deferred(?:\s+for\s+(?:further\s+)?(?:discussion|review|later))?"
    r"|set\s+aside(?:\s+for\s+(?:further\s+)?(?:discussion|review))?"
    r"|on\s+hold"
    r"|out\s+of\s+scope\s+for\s+(?:the\s+)?initial\s+release"
    r"|future\s+enhancement"
    r")\s*(?::|\u2013|\u2014|[.;])*\s*",
    re.IGNORECASE,
)


def _feature_terms_of_scope_item(oos_item: str) -> List[str]:
    """
    Extract feature terms from an out-of-scope item after removing any leading
    status label (for example "Deferred: ..."), so cross-section consistency
    checks match on the feature the item actually names.
    """
    stripped_item = _SCOPE_ITEM_STATUS_LABEL_PATTERN.sub("", oos_item).strip()
    if not stripped_item:
        # The item is only a status label; fall back to the original text so
        # it still maps to itself in the conflict checks below.
        stripped_item = oos_item
    return _extract_feature_terms(stripped_item)


def _word_contains_feature_term(text: str, term: str) -> bool:
    """
    Return True when `term` occurs in `text` as a standalone word or phrase
    (allowing a plural suffix on the final word) rather than as a substring.

    Substring matching produced contradictory-looking conflicts for generic
    terms (for example "device" matching inside "devices" in an assumption
    such as "Students use mobile or desktop devices."), while word-boundary
    matching still detects genuine overlaps such as "authentication" inside
    "User authentication".
    """
    if not text or not term:
        return False
    pattern = r"\b" + re.escape(term) + r"(?:s|es)?\b"
    return re.search(pattern, text, re.IGNORECASE) is not None



# Patterns to detect assumptions asserting that features will be implemented
# as settled decisions versus conditional or genuine operational assumptions.
_SETTLED_IMPLEMENTATION_PATTERN = re.compile(
    r"\b(?:"
    r"(?:will\s+be|is|are|shall\s+be|must\s+be|should\s+be)\s+"
    r"(?:implemented|built|developed|included|provided|supported|integrated|"
    r"added|created|used|required|needed|mandatory|planned|expected|handled|"
    r"processed|managed|stored|performed|done|available)|"
    r"(?:will|would|shall|should|must|can|could)\s+"
    r"(?:implement|include|provide|support|integrate|add|create|use|feature|"
    r"have|need|require|rely\s+on|depend\s+on|handle|process|manage|store|perform)|"
    r"(?:implementation\s+of\s+[\w\s]+\s+is\s+assumed)|"
    r"(?:to\s+be\s+implemented)"
    r")\b",
    re.IGNORECASE,
)

_CONDITIONAL_ASSUMPTION_PATTERN = re.compile(
    r"\b(?:"
    r"if\b|"
    r"assuming\s+(?:that\s+)?[\w\s]+\s+(?:is|are)\s+approved|"
    r"pending\s+(?:stakeholder\s+)?approval|"
    r"subject\s+to\s+(?:stakeholder\s+)?approval|"
    r"contingent\s+on|"
    r"whether\b"
    r")",
    re.IGNORECASE,
)


# Capability statements about a team's or a person's skills and experience
# (for example "the team is proficient in Python" or "developers are familiar
# with React") describe ability, not a decision to implement a specific
# feature. They must not be read as settling a Proposed requirement or an
# out-of-scope item.
_CAPABILITY_ASSUMPTION_PATTERN = re.compile(
    r"\b(?:proficien\w*|skilled|familiar\s+with|capab\w*|experience\w*|"
    r"knowledg\w*|able\s+to)\b|"
    r"\b(?:team|developer|developers|engineer|engineers|staff|programmer|"
    r"programmers|personnel|contractor|contractors|maintainer|maintainers)\b"
    r"[^.\n]*?\b(?:can|could)\s+"
    r"(?:use|build|write|develop|implement|create|work)\b",
    re.IGNORECASE,
)


# An open question that poses an unresolved either/or decision. Kept narrow:
# "whether ...", "which/what ... or ...", or "should ... or ..." phrasings qualify.
_DECISION_QUESTION_PATTERN = re.compile(
    r"\bwhether\b|\b(?:should|which|what|choice\s+between)\b[^.\n]*?\bor\b",
    re.IGNORECASE,
)

# Words too generic to signal that an assumption and an open question refer to
# the same subject. Used only by the narrow assumption/open-question conflict
# check below.
_QUESTION_CONFLICT_STOPWORDS = _DOMAIN_ENTITY_WORDS | {
    "whether", "should", "which", "these", "those", "their", "there",
    "using", "used", "create", "created", "creating", "provide", "provided",
    "support", "supported", "allow", "allowed", "enable", "enabled",
    "include", "included", "implement", "implemented", "build", "built",
    "make", "made", "have", "having", "with", "without", "into", "from",
    "that", "this", "will", "would", "could", "must", "shall", "dynamically",
    "automatically", "manually", "predefined",
    # Generic proposal/validation boilerplate words that appear in the
    # standard "Proposed - requires stakeholder validation" prefix and must
    # not trigger false-positive conflict warnings.
    "proposed", "requires", "require", "required", "stakeholder", "stakeholders",
    "validation", "validate", "confirm", "confirmed", "review", "approval",
    "approved", "suggest", "suggested", "suggestion", "recommendation",
    "recommend", "initial", "release", "version", "phase", "scope",
    "deliver", "delivery", "notify", "notification", "notifications",
    "configure", "configurable", "configuration", "manage", "management",
    "option", "options", "alternative", "alternatives", "select", "selection",
    "decide", "decision", "determine", "channel", "channels", "method", "methods",
    "approach", "mechanism", "mechanisms", "between", "versus", "other",
    "further", "additional", "extra", "specify", "specified", "detail", "details",
    "based", "using", "sending", "receiving", "receive",
}

# Short distinctive capability terms (3-4 characters) that represent specific
# technical or delivery capabilities and should not be filtered out by word length.
_DISTINCTIVE_SHORT_FEATURE_WORDS = {"push", "auth", "mail", "chat", "sync", "sms"}


def _assumption_resolves_open_question(assumption: str, question: str) -> bool:
    """Return True only for a direct assumption/open-question contradiction.

    Narrow by design: the open question must pose a decision ("whether ..." or
    "should ... or ...") and share at least one distinctive term (five or more
    letters, or recognized distinctive short feature words, excluding generic
    domain words) with the assumption. This avoids broad semantic matching
    while still catching an assumption that settles a decision the PRD elsewhere leaves open.
    """
    if not _DECISION_QUESTION_PATTERN.search(question):
        return False
    question_lower = question.lower()
    candidate_words = set(re.findall(r"[a-z]{5,}", assumption.lower())) | (
        set(re.findall(r"[a-z]{3,4}", assumption.lower())) & _DISTINCTIVE_SHORT_FEATURE_WORDS
    )
    for word in candidate_words:
        if word in _QUESTION_CONFLICT_STOPWORDS:
            continue
        if word in question_lower or word.rstrip("s") in question_lower:
            return True
    return False


# An open question that poses a decision about whether a capability is
# required/needed, used when checking a Proposed requirement for a
# contradiction. Broader than _DECISION_QUESTION_PATTERN (which stays narrow
# for assumption checks) but still restricted to necessity/in-scope phrasings
# or explicit either/or alternatives so an unrelated exploratory question is not
# mistaken for an undecided decision.
_OPEN_DECISION_QUESTION_PATTERN = re.compile(
    r"\bwhether\b|"
    r"\b(?:should|which|what|choice\s+between)\b[^.\n?]*?\bor\b|"
    r"\b(?:is|are|do|does|will|would|could|should|must)\b[^.\n?]*?"
    r"\b(?:required|needed|necessary|in\s+scope)\b",
    re.IGNORECASE,
)


# Pattern matching the standard "Proposed - requires stakeholder validation:"
# prefix (and common variants) that the LLM inserts at the start of Proposed
# requirement descriptions.  Stripping it before the conflict check prevents
# generic boilerplate words such as "stakeholder" or "validation" from
# triggering false-positive warnings.
_PROPOSED_PREFIX_PATTERN = re.compile(
    r"^(?:proposed(?:\s*[-:,]\s*|\s+))?(?:requires?\s+stakeholder\s+(?:validation|approval|confirmation|review)\s*[-:,]\s*|ai\s+suggestion\s*[-:,]\s*)",
    re.IGNORECASE,
)


def _proposed_requirement_conflicts_with_open_question(
    requirement_text: str, question: str
) -> bool:
    """Return True only for a direct Proposed-requirement/open-question conflict.

    Narrow by design: the open question must pose a necessity or alternative decision
    and share at least one distinctive term (five or more letters, or recognized
    distinctive short feature terms, excluding generic domain words) with the
    requirement.  The standard \"Proposed - requires stakeholder validation\"
    prefix is stripped from the description before matching so that generic
    boilerplate words never trigger a false-positive warning.

    Word-boundary matching is used when looking up candidate words inside the
    question string so that a short root such as \"send\" cannot match inside
    an unrelated longer word such as \"sending\".
    """
    if not _OPEN_DECISION_QUESTION_PATTERN.search(question):
        return False
    # Strip the common proposed-requirement prefix so its boilerplate words
    # are not mistaken for distinctive feature terms.
    stripped_text = _PROPOSED_PREFIX_PATTERN.sub("", requirement_text).strip()
    # Fall back to the full text if stripping empties it.
    effective_text = stripped_text if stripped_text else requirement_text
    question_lower = question.lower()
    candidate_words = set(re.findall(r"[a-z]{5,}", effective_text.lower())) | (
        set(re.findall(r"[a-z]{3,4}", effective_text.lower())) & _DISTINCTIVE_SHORT_FEATURE_WORDS
    )
    for word in candidate_words:
        if word in _QUESTION_CONFLICT_STOPWORDS:
            continue
        # Use word-boundary matching so a candidate such as "send" does not
        # match inside a different word such as "sending" or "sender".
        pattern = r"\b" + re.escape(word) + r"s?\b"
        if re.search(pattern, question_lower):
            return True
    return False


# Feature-specific patterns for reliable grounding in problem statements.
_FR_GROUNDING_EVIDENCE = {
    "push": {
        "reliable": [
            r"\bpush\s+(?:notification|notifications|alert|alerts|message|messages)\b",
        ],
        "unrelated": [
            r"\bpush\s+(?:the\s+boundaries|themselves|forward|changes|code)\b",
        ],
    },
    "email": {
        "reliable": [
            r"\bemail\s+(?:notification|notifications|reminder|reminders|alert|alerts|update|updates)\b",
            r"\b(?:send|receive|notify|remind)(?:\s+\w+){0,3}\s+(?:by|via|through)?\s*emails?\b",
            r"\bvia\s+email\b",
        ],
        "unrelated": [
            r"\b(?:contact|support|queries|reach|feedback|questions)\b[^.\n]*?\b(?:by|via|at)\s+email\b",
            r"\bemail\s+(?:address|queries)\b",
            r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",
        ],
    },
    "calendar": {
        "reliable": [
            r"\bcalendar\s+(?:sync|integration|view|schedule|feature|tool)\b",
            r"\b(?:sync|integrate|schedule)(?:\s+\w+){0,3}\s+(?:with|on|in)\s+calendar\b",
            r"\bcalendar\b(?!\s+(?:year|month|quarter))\b",
        ],
        "unrelated": [
            r"\b(?:academic\s+calendar|calendar\s+(?:year|month|quarter))\b",
        ],
    },
    "dashboard": {
        "reliable": [
            r"\bdashboard\b",
        ],
        "unrelated": [
            r"\b(?:car|vehicle|physical|mount)\s+dashboard\b",
        ],
    },
    "offline": {
        "reliable": [
            r"\b(?:offline\s+(?:mode|access|support|capability|use)|work\s+offline|use\s+offline|operate\s+offline)\b",
        ],
        "unrelated": [
            r"\b(?:meet|classes|meetings|gather)\s+offline\b|\boffline\s+(?:in\s+person|classes|meetings)\b",
        ],
    },
    "integration": {
        "reliable": [
            r"\bintegrat(?:e|ion)\s+(?:with|to)\b",
            r"\b(?:calendar|api|third-party|third\s+party|external)\s+integration\b",
        ],
        "unrelated": [
            r"\b(?:continuous\s+integration|ci/cd|integration\s+testing)\b",
            # Social/community usage rather than a software integration.
            r"\bintegrat(?:e|ion)\s+with\s+(?:the\s+)?(?:local\s+)?"
            r"(?:community|neighbou?rhood|neighbou?rs?|neighbors?|society)\b",
        ],
    },
    "reminder": {
        "reliable": [
            r"\b(?:reminder|reminders|remind|reminding)\b",
        ],
        "unrelated": [],
    },
    "notification": {
        "reliable": [
            r"\b(?:notification|notifications|notify|notifying)\b",
        ],
        "unrelated": [],
    },
    "prioritization": {
        "reliable": [
            r"\b(?:prioritiz|prioritis)\w*\b",
        ],
        "unrelated": [
            # Wellbeing/values usage rather than a product feature.
            r"\b(?:prioritiz|prioritis)\w*\s+"
            r"(?:employee|staff|personal|mental|physical|workforce)\s+"
            r"(?:wellbeing|well[\s-]?being|welfare|health)\b",
        ],
    },
    "prioritisation": {
        "reliable": [
            r"\b(?:prioritiz|prioritis)\w*\b",
        ],
        "unrelated": [
            # Wellbeing/values usage rather than a product feature.
            r"\b(?:prioritiz|prioritis)\w*\s+"
            r"(?:employee|staff|personal|mental|physical|workforce)\s+"
            r"(?:wellbeing|well[\s-]?being|welfare|health)\b",
        ],
    },
    "ai-powered": {
        "reliable": [
            r"\bai[- ]powered\b|\busing\s+ai\b|\bwith\s+ai\b|\bai\s+(?:task|assistant|recommendation|feature)\b",
        ],
        "unrelated": [],
    },
    "ai powered": {
        "reliable": [
            r"\bai[- ]powered\b|\busing\s+ai\b|\bwith\s+ai\b|\bai\s+(?:task|assistant|recommendation|feature)\b",
        ],
        "unrelated": [],
    },
}


def _match_spans(patterns, text: str) -> List:
    """Return the (start, end) spans of every pattern match found in text."""
    spans = []
    for pattern in patterns:
        for match in re.finditer(pattern, text):
            spans.append((match.start(), match.end()))
    return spans


def _spans_overlap(first, second) -> bool:
    """Return True when two (start, end) spans overlap."""
    return first[0] < second[1] and second[0] < first[1]


def _is_fr_grounded_in_statement(
    matching_terms: List[str], problem_statement: str
) -> bool:
    """
    Return True only when every matching proposed-feature term has reliable
    affirmative evidence in the problem statement and is NOT solely an unrelated mention.

    Reliable matches that fall inside an unrelated mention (for example the
    physical "car dashboard" rather than a software dashboard) are discarded,
    so a term is grounded only when genuine reliable evidence remains.
    """
    stmt_text = problem_statement.lower()

    for term in matching_terms:
        rules = _FR_GROUNDING_EVIDENCE.get(term)
        if not rules:
            if term not in stmt_text:
                return False
            continue

        reliable_spans = _match_spans(rules["reliable"], stmt_text)
        if not reliable_spans:
            return False

        unrelated_spans = _match_spans(rules.get("unrelated", []), stmt_text)
        if unrelated_spans:
            reliable_spans = [
                span
                for span in reliable_spans
                if not any(_spans_overlap(span, unrel) for unrel in unrelated_spans)
            ]
            if not reliable_spans:
                return False

    return True


# Negation words used to decide whether a numeric target in the problem
# statement is asserted or ruled out.
_NEGATION_WORDS = re.compile(
    r"\b(?:not|no|never|without|nor|"
    r"don't|doesn't|didn't|won't|wouldn't|can't|couldn't|shouldn't|mustn't|"
    r"exclude|excluding|avoid|omit|prohibit|forbid|disallow|skip)\b",
    re.IGNORECASE,
)


def _match_is_negated(text: str, start: int) -> bool:
    """
    Return True when the match beginning at ``start`` is negated within its own
    sentence.

    Only the current sentence is inspected (from the previous '.', ';' or
    newline) so a negation in an earlier sentence cannot wrongly disqualify a
    later, genuinely grounded numeric target.
    """
    prefix = text[:start]
    last_break = max(prefix.rfind("."), prefix.rfind(";"), prefix.rfind("\n"))
    sentence_prefix = prefix[last_break + 1:]
    return bool(_NEGATION_WORDS.search(sentence_prefix))


def _is_nfr_grounded_by_pattern(
    nfr_description: str, pattern: str, problem_statement: str
) -> bool:
    """
    Return True only when the detection pattern also matches in the problem
    statement AND the numbers inside that match are consistent with the NFR.

    This is metric-aware, not just number-aware.  A budget figure of "$500"
    will not match a scalability pattern such as "500 concurrent users", so
    it cannot suppress a scalability warning.  Similarly, "99.9 dollars" does
    not match an availability pattern, so it cannot suppress an uptime warning.

    The algorithm:
    1. Find the pattern match inside the NFR description.  Extract the digits
       from just that matched substring (comma separators stripped).
    2. Find all pattern matches inside the problem statement.  Collect the
       digits from each matched substring.
    3. Return True only when every NFR digit also appears in the set of digits
       extracted from same-context matches in the problem statement.

    Conservative cases that return False (warning kept):
    - The NFR description does not match the pattern (should not happen in
      normal flow, but guarded for safety).
    - The NFR match contains no numeric digits (e.g. a platform keyword such
      as "iOS"; qualitative grounding cannot be verified this way).
    - The problem statement contains no match of the same pattern at all.
    - Not every NFR number is found within the problem-statement matches.
    """
    nfr_text = nfr_description.lower()
    stmt_text = problem_statement.lower()

    # Step 1: collect the digits from EVERY pattern match in the NFR
    # description. Using finditer (not search) ensures that when an NFR states
    # more than one target (for example "500 concurrent users and later scale
    # to 5,000 concurrent users") every value must be grounded, so an
    # ungrounded secondary target cannot hide behind a grounded first one.
    nfr_numbers: set = set()
    for nfr_match in re.finditer(pattern, nfr_text):
        nfr_numbers.update(_extract_numbers(nfr_match.group(0)))
    if not nfr_numbers:
        # If the NFR pattern match contains no numeric digits (e.g. a keyword-only
        # pattern such as platform requirements 'web browsers', 'mobile browsers'),
        # verify whether the same pattern appears in the problem statement without negation.
        for m in re.finditer(pattern, stmt_text):
            if not _match_is_negated(stmt_text, m.start()):
                return True
        return False

    # Step 2: collect all same-pattern matches in the problem statement and
    # extract their digits.  Using finditer gives the full match string via
    # .group(0), avoiding the tuple-return behaviour of findall with groups.
    # A match that is negated within its own sentence (for example "we do not
    # need to support 500 concurrent users") is not evidence that the target is
    # required, so it is skipped.
    stmt_numbers: set = set()
    for m in re.finditer(pattern, stmt_text):
        if _match_is_negated(stmt_text, m.start()):
            continue
        stmt_numbers.update(_extract_numbers(m.group(0)))

    if not stmt_numbers:
        # The pattern does not match the problem statement at all.
        return False

    # Step 3: every NFR digit must be present among the same-context digits
    # found in the problem statement.
    return all(n in stmt_numbers for n in nfr_numbers)


# Checks a generated PRD for missing sections and claims that need review.
def check_prd_quality(prd: Union[PRD, dict], problem_statement: Optional[str] = None) -> List[str]:
    if isinstance(prd, dict):
        try:
            prd = PRD.model_validate(prd)
        except Exception as e:
            raise ValueError(f"Invalid PRD dictionary provided to quality check: {e}") from e

    issues = []

    # Checks whether the PRD contains its required sections.
    required_sections = {
        "overview": prd.overview,
        "goals": prd.goals,
        "target_users": prd.target_users,
        "success_metrics": prd.success_metrics,
        "functional_requirements": prd.functional_requirements,
        "non_functional_requirements": prd.non_functional_requirements,
        "out_of_scope": prd.out_of_scope,
        "assumptions": prd.assumptions,
    }

    for section_name, section_value in required_sections.items():
        if not section_value:
            if section_name == "out_of_scope":
                # Prompt rule 19 forbids inventing exclusions the problem
                # statement does not state, so an empty out_of_scope is valid on
                # its own. Only prompt a review when the problem statement
                # states a first-version/simplicity constraint that the PRD may
                # need to reflect as scope boundaries.
                if problem_statement and _has_scope_limiting_constraint(
                    problem_statement
                ):
                    issues.append(
                        "out_of_scope is empty: the problem statement states a "
                        "first-version or simplicity constraint, so confirm "
                        "whether any scope boundaries should be recorded."
                    )
                continue
            issues.append(f"{section_name} is empty.")

    # Flags requirements with blank identifiers or empty content, and detects
    # accidental duplicate requirements (same title and description). The
    # schema enforces unique IDs but not non-empty or distinct content.
    all_requirements = (
        list(prd.functional_requirements) + list(prd.non_functional_requirements)
    )
    seen_content = {}
    for requirement in all_requirements:
        label = requirement.id.strip() or "<blank id>"
        if not requirement.id.strip():
            issues.append(f"Review requirement {label}: the requirement ID must not be blank.")
        if not requirement.title.strip() or not requirement.description.strip():
            issues.append(
                f"Review {label}: the requirement title and description must not be empty."
            )
            continue
        content_key = (
            requirement.title.strip().lower(),
            requirement.description.strip().lower(),
        )
        if content_key in seen_content:
            issues.append(
                f"Review {label}: duplicates requirement {seen_content[content_key]} "
                "with an identical title and description."
            )
        else:
            seen_content[content_key] = requirement.id.strip()

    # Validates that every functional requirement carries all six mandatory fields
    # (id, title, priority, status, source, description) with non-empty values.
    # Pydantic enforces field presence at parse time; this check surfaces any bypass
    # at the quality-check layer and produces a targeted advisory per missing field.
    _FR_MANDATORY_FIELDS = ("id", "title", "priority", "status", "source", "description")
    for fr in prd.functional_requirements:
        fr_label = fr.id.strip() or "<blank id>"
        for field_name in _FR_MANDATORY_FIELDS:
            field_value = getattr(fr, field_name, None)
            if field_value is None or not str(field_value).strip():
                issues.append(
                    f"Review {fr_label}: functional requirement field '{field_name}' "
                    "must not be empty."
                )

    # Flags success metrics that are not marked for stakeholder review.
    for metric in prd.success_metrics:
        if "proposed" not in metric.lower():
            issues.append(
                f"Review success metric: '{metric}'. "
                "Confirm its target with stakeholders."
            )

    # Defines patterns for technical details that may need review.
    review_patterns = [
        (
            "time-based target",
            # Matches digit-based targets (200ms, 2 seconds) and word-spelled
            # targets (two seconds, three minutes) up to ten, since the model
            # often writes out small numbers in natural language descriptions.
            r"\b(?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten)"
            r"\s*(?:ms|milliseconds|second(?:s)?|secs?|minute(?:s)?|mins?)\b",
        ),
        (
            "availability target",
            # Matches numerical availability or uptime targets (e.g. 99.5%,
            # 99.9 percent uptime, ninety nine point five percent uptime,
            # or available 99.5 percent of time each month).
            r"\b(?:\d+(?:\.\d+)?|ninety[\s-]nine(?:\s*point\s*(?:five|nine|\w+))?)\s*"
            r"(?:%|percent)(?!\w)\s*(?:(?:system|platform|service|network)\s*)?"
            r"(?:(?:monthly|daily|weekly|hourly|annual|yearly|quarterly)\s*)?"
            r"(?:uptime|availability|of\s*(?:the\s*)?time)\b|"
            r"\b(?:available|uptime|availability)\b[^.\n]*?\b"
            r"(?:\d+(?:\.\d+)?|ninety[\s-]nine(?:\s*point\s*(?:five|nine|\w+))?)\s*"
            r"(?:%|percent)(?!\w)",
        ),
        (
            "scalability target",
            # Matches numerical scalability targets expressed with digits or words
            # (e.g. 10,000 concurrent users, concurrent users up to a thousand,
            # up to ten thousand active users, 500 requests per second) and
            # qualitative concurrent-access phrasings (e.g. "concurrent access
            # by up to ten thousand students").
            r"\b(?:\d[\d,]*(?:\s*k\b)?|(?:one|two|three|four|five|six|seven|eight|nine|ten|a)\s+(?:hundred|thousand|million))\s+"
            r"(?:active\s+(?:users|students|buyers|customers)|concurrent\s+(?:users|students|buyers|customers|requests|connections)|requests\s+per\s+second)\b|"
            r"\b(?:active\s+(?:users|students|buyers|customers)|concurrent\s+(?:users|students|buyers|customers|requests|connections)|requests\s+per\s+second)\s+"
            r"(?:up\s+to|of\s+up\s+to|of|reaching|exceeding)\s+"
            r"(?:\d[\d,]*(?:\s*k\b)?|(?:one|two|three|four|five|six|seven|eight|nine|ten|a)\s+(?:hundred|thousand|million))\b|"
            r"\b(?:active|concurrent)\s+"
            r"(?:access|usage|use|traffic|load|sessions|connections)\b",
        ),
        (
            "platform requirement",
            r"\b(?:ios|android|(?:web|mobile)\s+browsers?|mobile app|native app)\b",
        ),
        (
            "compliance requirement",
            r"\b(?:gdpr|ferpa|hipaa|coppa|wcag)\b",
        ),
        (
            "security requirement",
            r"\b(?:tls|ssl|encryption|encrypted|multi.factor authentication|"
            r"authentication|authorization|access\s+control|password|"
            r"stored?\s+securely|securely\s+stored|(?:cyber[\s-]?)?security)\b",
        ),
    ]

    # Reviews technical claims in all NFRs regardless of status.
    # Proposed details are still flagged so reviewers can verify the source.
    # Confirmed details sourced from the Problem Statement are suppressed
    # when every numerical value in the NFR description can be found in
    # the original problem statement (structured grounding check).
    for requirement in prd.non_functional_requirements:
        text = f"{requirement.title} {requirement.description}".lower()

        for issue_type, pattern in review_patterns:
            if re.search(pattern, text):
                # Suppress the warning only when all three conditions hold:
                # 1. The NFR is Confirmed (the LLM already asserted it is grounded).
                # 2. The source is explicitly Problem Statement.
                # 3. Every specific number in the NFR text is present in the
                #    supplied problem statement (structured numerical match).
                if (
                    problem_statement
                    and requirement.status == "Confirmed"
                    and requirement.source == "Problem Statement"
                    and _is_nfr_grounded_by_pattern(
                        text, pattern, problem_statement
                    )
                ):
                    # The same pattern matches in the problem statement with
                    # matching numerical values, so this metric is grounded and
                    # its warning is not needed. Continue instead of breaking so
                    # a *different* ungrounded metric in the same NFR (for
                    # example an unrequested "TLS encryption" claim alongside a
                    # grounded time target) is still reviewed.
                    continue

                issues.append(
                    f"Review {requirement.id} ({issue_type}, "
                    f"status: {requirement.status}): "
                    "verify this technical detail and its source."
                )
                # Stop after the first matching pattern for this requirement
                # to avoid generating multiple overlapping warnings per ID.
                break

    # Flags Proposed requirements (both FRs and NFRs) that presuppose a capability
    # an open question still leaves undecided, mirroring the assumption/open-question consistency check.
    for requirement in list(prd.functional_requirements) + list(prd.non_functional_requirements):
        if requirement.status != "Proposed":
            continue
        requirement_text = f"{requirement.title} {requirement.description}"
        for question in prd.open_questions:
            if _proposed_requirement_conflicts_with_open_question(
                requirement_text, question
            ):
                issues.append(
                    f"Review {requirement.id} ('{requirement.title}'): it asserts "
                    f"a decision that open question ('{question}') still leaves "
                    "unresolved."
                )

    # Checks for misclassified responsiveness in Functional Requirements and
    # cross-section duplicate requirements between FRs and NFRs.
    for fr in prd.functional_requirements:
        fr_text = f"{fr.title} {fr.description}"
        if _RESPONSIVENESS_PATTERN.search(fr_text):
            issues.append(
                f"Review {fr.id} ('{fr.title}'): responsiveness is a quality "
                "attribute and should be classified under Non-Functional Requirements, "
                "not as a Functional Requirement."
            )
            for nfr in prd.non_functional_requirements:
                nfr_text = f"{nfr.title} {nfr.description}"
                if _RESPONSIVENESS_PATTERN.search(nfr_text):
                    issues.append(
                        f"Review {fr.id} ('{fr.title}') and {nfr.id} ('{nfr.title}'): "
                        "duplicate requirement across functional and non-functional "
                        "sections. Consolidate into Non-Functional Requirements."
                    )

    # Lists extra feature terms that should be reviewed if marked confirmed.
    # These are exactly the terms that have grounding-evidence rules, so derive
    # them from that table to keep the two lists from drifting apart.
    proposed_features = tuple(_FR_GROUNDING_EVIDENCE)

    # Reviews functional requirements for unsupported or excluded features.
    for requirement in prd.functional_requirements:
        feature_text = (
            f"{requirement.title} {requirement.description}"
        ).lower()

        # Check 1: Explicit exclusion check.
        # Features explicitly excluded by the problem statement must never be
        # accepted as Confirmed.
        if (
            problem_statement
            and requirement.status == "Confirmed"
            and _is_fr_explicitly_excluded(
                requirement.title, requirement.description, problem_statement
            )
        ):
            issues.append(
                f"Review {requirement.id} ('{requirement.title}'): "
                "this feature was explicitly excluded in the problem statement."
            )
            continue

        # Check 2: Proposed-feature keyword review.
        # Flags potentially unsupported features marked as confirmed unless
        # reliably evidenced in the original problem statement.
        matching_terms = [term for term in proposed_features if term in feature_text]
        if requirement.status == "Confirmed" and matching_terms:
            # Suppress the warning only when:
            # 1. problem_statement is supplied.
            # 2. requirement source is explicitly "Problem Statement".
            # 3. All matching terms are reliably evidenced as explicitly requested
            #    (not unrelated mentions and not in an exclusion clause).
            if (
                problem_statement
                and requirement.source == "Problem Statement"
                and _is_fr_grounded_in_statement(matching_terms, problem_statement)
            ):
                continue

            issues.append(
                f"Review {requirement.id} ('{requirement.title}'): "
                "confirm these feature details are explicitly supported "
                "by the problem statement."
            )

        # Check 3: Check if the functional requirement contradicts an Out-of-Scope item.
        for oos_item in prd.out_of_scope:
            if oos_item.strip().lower() not in _GENERIC_OUT_OF_SCOPE_PLACEHOLDERS:
                oos_terms = _feature_terms_of_scope_item(oos_item)
                if any(
                    _word_contains_feature_term(feature_text, term)
                    for term in oos_terms
                ):
                    oos_warning = (
                        f"Review {requirement.id} ('{requirement.title}'): "
                        f"contradicts out-of-scope item ('{oos_item}')."
                    )
                    if oos_warning not in issues and not any(
                        f"Review {requirement.id}" in iss and "explicitly excluded" in iss
                        for iss in issues
                    ):
                        issues.append(oos_warning)

    # Reviews Out-of-Scope items against the problem statement.
    if problem_statement:
        # Check 1: Flag out-of-scope items that lack explicit grounding in the problem statement.
        for item in prd.out_of_scope:
            if not _is_out_of_scope_grounded(item, problem_statement):
                issues.append(
                    f"Review out-of-scope item ('{item}'): confirm this exclusion "
                    "is explicitly supported by the problem statement."
                )

        # Check 2: Verify that explicit user exclusions from the problem statement are preserved in out_of_scope.
        exclusion_clauses = _extract_exclusion_clauses(problem_statement)
        for clause in exclusion_clauses:
            clause_clean = clause.strip().lower()
            clause_words = [
                w for w in clause_clean.split()
                if len(w) > 3 and w not in _SCOPE_MATCH_STOPWORDS
            ]
            clause_represented = any(
                clause_clean in oos_item.lower()
                or oos_item.lower() in clause_clean
                or (clause_words and all(w in oos_item.lower() for w in clause_words))
                for oos_item in prd.out_of_scope
            )
            if not clause_represented:
                issues.append(
                    f"Review out-of-scope: explicitly excluded feature '{clause}' "
                    "from the problem statement is missing from out_of_scope."
                )

    # Reviews Assumptions for consistency with Proposed requirements and Out-of-Scope items.
    for asm in prd.assumptions:
        asm_lower = asm.lower()
        # If the assumption is framed conditionally, it acknowledges the decision is pending approval.
        if _CONDITIONAL_ASSUMPTION_PATTERN.search(asm_lower):
            continue

        if _SETTLED_IMPLEMENTATION_PATTERN.search(asm_lower):
            # A capability statement about a team or person describes ability,
            # not a decision to implement a feature, so it is not a
            # contradiction with a Proposed requirement or an out-of-scope item.
            if _CAPABILITY_ASSUMPTION_PATTERN.search(asm_lower):
                continue

            # Check for conflict with Proposed functional requirements.
            for req in prd.functional_requirements:
                if req.status == "Proposed":
                    terms = _extract_feature_terms(req.title)
                    if any(
                        _word_contains_feature_term(asm_lower, term)
                        for term in terms
                    ):
                        issues.append(
                            f"Review assumption ('{asm}'): contradicts Proposed requirement "
                            f"{req.id} ('{req.title}') by treating an unapproved feature as an approved decision."
                        )

            # Check for conflict with Out-of-Scope items.
            for oos_item in prd.out_of_scope:
                if oos_item.strip().lower() not in _GENERIC_OUT_OF_SCOPE_PLACEHOLDERS:
                    terms = _feature_terms_of_scope_item(oos_item)
                    if any(
                        _word_contains_feature_term(asm_lower, term)
                        for term in terms
                    ):
                        issues.append(
                            f"Review assumption ('{asm}'): contradicts out-of-scope item ('{oos_item}')."
                        )

            # Check for a direct contradiction with an open question that still
            # leaves the assumption's decision unresolved.
            for question in prd.open_questions:
                if _assumption_resolves_open_question(asm, question):
                    issues.append(
                        f"Review assumption ('{asm}'): it asserts a decision that "
                        f"open question ('{question}') still leaves unresolved."
                    )

    # Returns issues with text normalization applied so warning messages
    # never leak spacing artefacts or unnormalized fused words.
    return [normalize_prd_text(issue) for issue in issues]
