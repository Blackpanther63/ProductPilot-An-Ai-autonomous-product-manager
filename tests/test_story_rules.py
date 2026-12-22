"""Story title rule: a story must not just repeat its Epic (FR) title."""

from genai.stories.generator import _detect_circular_dependencies, _title_tokens, _titles_too_similar


def test_title_tokens_ignore_plural_and_stopwords():
    assert _title_tokens("Student Sign Ups") == _title_tokens("student sign up")
    assert "the" not in _title_tokens("The Booking")


def test_same_title_is_too_similar():
    assert _titles_too_similar("Book Reservation", "Book Reservations")


def test_story_repeating_most_of_epic_is_too_similar():
    assert _titles_too_similar("Find Study Partners", "Find and Connect with Study Partners")


def test_different_story_title_is_ok():
    assert not _titles_too_similar("Cancel a reservation from my list", "Book Reservation")


class _Story:
    def __init__(self, story_id, depends_on):
        self.id = story_id
        self.dependencies = depends_on
        self.depends_on = depends_on


def test_no_cycle():
    stories = [_Story("US-1", []), _Story("US-2", ["US-1"])]
    assert _detect_circular_dependencies(stories) == []


def test_cycle_is_found():
    stories = [_Story("US-1", ["US-2"]), _Story("US-2", ["US-1"])]
    assert _detect_circular_dependencies(stories)
