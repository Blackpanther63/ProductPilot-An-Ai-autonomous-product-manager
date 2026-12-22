
import re


# Unicode hyphen and dash characters that the model sometimes uses instead of
# a standard ASCII hyphen. Replacing them keeps text safe for all codecs and
# makes string matching in the quality checker more predictable.
_UNICODE_DASHES = re.compile(
    r"[\u2010\u2011\u2012\u2013\u2014\u2015\ufe58\ufe63\uff0d]"
)

# Matches:
# 1. A comma followed by a non-space character, EXCEPT when between digits
#    (e.g. thousands separators in numbers like "1,000" or "10,000").
# 2. A semicolon followed by a non-space character.
# 3. A closing parenthesis immediately followed by an alphanumeric character.
# This fixes spacing errors such as "projects,and", "Hello,World", or
# "validation)and" without corrupting thousands-separator commas in numbers
# or inserting spaces before trailing punctuation like "(status: Proposed):".
_MISSING_SPACE_AFTER_PUNCT = re.compile(
    r"(?<=[^\d],)(?=[^\s])|(?<=,)(?=[^\d\s])|(?<=;)(?=[^\s])|(?<=\))(?=[a-zA-Z0-9])"
)

# Exact fused-word pairs reported as defects in model output.
# Using a whitelist rather than a broad word-split rule ensures that
# legitimate compound words and proper nouns are not accidentally split.
_KNOWN_FUSIONS = {
    "technicaldetail": "technical detail",
    "stakeholdervalidation": "stakeholder validation",
    "andalerts": "and alerts",
    "asingle": "a single",
    "theirproduce": "their produce",
    "bytype": "by type",
    "forusers": "for users",
}

# Matches absolute URLs so the punctuation and fusion rules can be applied to
# surrounding prose without corrupting a URL's internal characters (for
# example the comma in "http://example.com/a,b").
_URL_PATTERN = re.compile(r"\b[A-Za-z][A-Za-z0-9+.\-]*://\S+")


def _make_replacer(replacement: str):
    """
    Creates a regex replacement function that preserves leading capitalization
    or uppercase text from the matched word.
    """
    def _replacer(match: re.Match) -> str:
        val = match.group(0)
        if val.isupper():
            return replacement.upper()
        if val[0].isupper():
            return replacement[0].upper() + replacement[1:]
        return replacement
    return _replacer


def normalize_prd_text(text: str) -> str:
    """
    Replace non-standard hyphen/dash characters with an ASCII hyphen,
    convert non-breaking spaces to regular spaces, insert a space after
    any comma, semicolon, or closing parenthesis that is immediately
    followed by a non-space character, and correct a small whitelist of
    known bare fused-word pairs produced by the model.

    This function only fixes well-known model formatting artefacts.
    It does not rewrite words or alter sentence structure.
    """
    # Replace every Unicode dash variant with a plain ASCII hyphen.
    text = _UNICODE_DASHES.sub("-", text)

    # Replace non-breaking spaces so downstream codec handling is reliable.
    text = text.replace("\u00a0", " ")

    # Temporarily shield URLs so the spacing and fusion rules below cannot
    # alter characters inside them. Each URL becomes a null-delimited
    # placeholder that no rule matches, then is restored verbatim at the end.
    urls = []

    def _shield_url(match: re.Match) -> str:
        urls.append(match.group(0))
        return f"\x00{len(urls) - 1}\x00"

    text = _URL_PATTERN.sub(_shield_url, text)

    # Add a missing space after a comma, semicolon, or closing parenthesis
    # when one is absent.
    text = _MISSING_SPACE_AFTER_PUNCT.sub(" ", text)

    # Fix known bare fused-word pairs while preserving capitalization.
    for fused, corrected in _KNOWN_FUSIONS.items():
        # Use word boundaries so legitimate compound words are not affected.
        text = re.sub(
            r"\b" + re.escape(fused) + r"\b",
            _make_replacer(corrected),
            text,
            flags=re.IGNORECASE,
        )

    # Restore the shielded URLs exactly as they appeared.
    for index, url in enumerate(urls):
        text = text.replace(f"\x00{index}\x00", url)

    return text
