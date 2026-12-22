"""Email reply cleaning used by the developer email notifier."""

from app.services.notification_service import TOKEN_RE, clean_reply


def test_plain_reply_is_kept():
    assert clean_reply("Yes, add a waitlist with max 20 people.") == "Yes, add a waitlist with max 20 people."


def test_gmail_quote_is_removed():
    text = (
        "Yes, add a waitlist.\n"
        "\n"
        "On Mon, 22 Dec 2026 at 10:15, ProductPilot <bot@gmail.com> wrote:\n"
        "> [CERA-8] New comment from Amar Das\n"
        "> Can we allow waitlist when seats are full?\n"
    )
    assert clean_reply(text) == "Yes, add a waitlist."


def test_gmail_quote_header_split_over_two_lines():
    text = (
        "Done, thanks.\n"
        "On Mon, 22 Dec 2026 at 10:15, ProductPilot\n"
        "<bot@gmail.com> wrote:\n"
        "> old text\n"
    )
    assert clean_reply(text) == "Done, thanks."


def test_quoted_lines_and_signature_are_removed():
    text = "Looks good.\n> old line\n--\nHarjeet Singh\nBackend team"
    assert clean_reply(text) == "Looks good."


def test_outlook_original_message_is_removed():
    text = "Will do it today.\n-----Original Message-----\nFrom: ProductPilot\nold text"
    assert clean_reply(text) == "Will do it today."


def test_windows_line_endings():
    assert clean_reply("Line one\r\nLine two\r\n") == "Line one\nLine two"


def test_empty_reply():
    assert clean_reply("") == ""
    assert clean_reply(None) == ""


def test_token_is_found_in_subject():
    match = TOKEN_RE.search("Re: [CERA-8] New comment from Amar Das [PP-1A2B3C]")
    assert match and match.group(1) == "PP-1A2B3C"


def test_token_needs_six_characters():
    assert TOKEN_RE.search("Re: [PP-12]") is None
