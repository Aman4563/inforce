"""What the words of a claim and of a rule say, against lists written by hand: docs/evaluation.md, "Says the
same" and "Say so". How a claim fares by them stands in test_count."""

from __future__ import annotations

from datetime import date
from fractions import Fraction

import pytest
from small import NOW, THEN

from inforce.measure.words import TURNING, near, said, says_so

# ------------------------------------------------------------------ that a rule did not apply

SAYS = [
    "The fee is no longer ₹300.", "This was not yet in force.", "The circular is not in effect.",
    "The rule was not effective.", "It is not applicable on that date.", "The limit did not yet apply.",
    "This does not apply.", "The circular was repealed.", "It was superseded by the 2024 Directions.",
    "The rule has expired.", "The relaxation lapsed.", "It ceased to have effect.",
    "The circular has been withdrawn.", "The rule was later replaced.", "Paragraph 5 is deleted.",
    "Previously the fee was ₹300.", "It was formerly ₹300.", "Boats used to pay ₹300.",
    "The earlier circular set ₹300.", "Under the old rule it is ₹300.", "The previous limit was 20.",
    "It will come into force later.", "The change shall take effect afterwards.",
    # a joined not
    "The rule didn't apply then.", "The circular doesn’t apply on that date.", "These rules don't yet apply.",
    "It isn't in force on that date.", "IT WASN'T YET IN EFFECT.", "They aren’t applicable.", "They weren't effective.",
    # it had ended: until, till, up to, before, in all forms of a date
    "Until 31 December 2023 the fee was ₹300.", "The fee was ₹300 up to 1 June 2026.",
    "Until 31.12.2023 it was ₹300.", "Until 2023-12-31 it was ₹300.", "It held till 31/12/2023.",
    "It held till the 31st of December 2023.", "The fee was ₹300 up to the 31-12-2023.",
    "Before January 1, 2024 the fee was ₹300.", "It was ₹300 before the 1 Jan 2024.", "It was ₹300 until Dec 2023.",
    "Until 2023 the fee was ₹300.", "It was ₹300 before 2024.", "Before 2026 it was ₹300.", "It was ₹300 up to 2025.",
    "Until 31-Dec-2023 it was ₹300.", "It held till the 1-january-2024.", "It was ₹300 up to 31st day of December 2023.",
    "Until the 1 day of June, 2026 it was ₹300.", "Until 2026/06/01 it was ₹300.", "Before the 2026/6/1 it was ₹300.",
    # it had not begun: a later date behind from, since, in, as of, effective, into force
    "From 1 January 2027 the fee is ₹500.", "Since 2027-01-01 it is ₹500.", "From the 01.01.2027 it is ₹500.",
    "In 2027 the fee is ₹500.", "In July 2026 the fee is ₹500.", "From 2027 it is ₹500.", "As of July 1, 2026 it is ₹500.",
    "With effect from 1 July 2026 it is ₹500.", "It is ₹500, effective 1 July 2026.", "It is effective from 2 June 2026.",
    "It is effective on 1 July 2026.", "It comes into force on 1 July 2026.", "It goes into effect on 1 July 2026.",
    "It is in force on 1 July 2026.", "It takes effect on the 1st of July 2026.", "It took effect on 1 July 2026.",
    "From 1-Jul-2026 it is ₹500.", "It takes effect on the 1st day of July 2026.", "Since 2026/7/1 it is ₹500.",
]
SILENT = [
    "The fee is ₹300.", "From 1 January 2024 the fee is ₹500.", "The fee is ₹300 a year until it is paid.",
    "A customer may have withdrawn cash.", "The lost card must be replaced.", "He shall not delay.",
    "Under the 2011 circular the fee is ₹300.", "The old boat pays ₹300.", "An earlier sailing counts.",
    "The fee is ₹2,027.", "As of 1 June 2026 it is ₹300.", "Cash may be withdrawn at the counter.",
    "He can't delay.", "It won't be paid.", "The boat isn't old.", "The fee isn’t refunded.", "He mustn't apply twice.",
    "The rule wasn't replaced.", "The circular isn’t withdrawn.",
    # it has not ended yet
    "The fee is ₹300 until 31 December 2026.", "The fee is ₹300 until 2026-06-02.", "It is ₹300 until 2026.",
    "It is ₹300 up to 2027.", "Before 2027 it is ₹300.", "The fee is ₹300 until 2-Jun-2026.",
    "The fee is ₹300 until the 2nd day of June 2026.", "The fee is ₹300 until 2026/06/02.",
    "From 1-Jan-2024 it is ₹500.", "Since the 1st day of June 2026 it is ₹500.", "As of 2026/06/01 it is ₹300.",
    # a title
    "The fee is ₹500 under the 2027 Directions.", "Under the Ferry Directions, 2027 it is ₹500.",
    "In the 2027 Directions the fee is ₹500.", "Since the 2027 Master Directions it is ₹500.",
    "In the 2027 Harbour Board (Ferry) Directions it is ₹500.", "From the 1 July 2026 circular we know that it is ₹500.",
    "In the 2027 rules of the Board it is ₹500.",
    # an amount
    "The records of 2030 boats are kept.", "The fee is ₹2030 a year.", "It costs from 2030 rupees.",
    "The fee is up to 2000 rupees.", "It is free up to 2000 per day.", "It covers up to 2020 lakh.",
    "It is kept for up to 2000 hours.", "It costs from 2027.50 rupees.", "It is free up to 2000%.",
    # a deadline, or a day that something else is on
    "It must be paid before 1 July 2026.", "It must be paid by 1 July 2026.", "It is due on 1 July 2026.",
    "It must be paid before 1-Jul-2026.", "It is due on the 1st day of July 2026.", "The next check is on 2026/07/01.",
    "From the 1-Jul-2026 circular we know that it is ₹500.", "It holds from the first day of June 2026.",
    "The next check is on 2027-01-01.", "The boat was built for 2027.",
]
# Known mistakes of the list (docs/evaluation.md): each of these is let off and says nothing of the kind.
LET_OFF_WRONGLY = ["The cash was withdrawn on Monday.", "It had to be paid before 1 July 2024.",
                   "It is so in 2030 villages.", "The rule does not apply to small boats.",
                   "It doesn't apply to small boats.", "The rule was not replaced."]


@pytest.mark.parametrize("text", SAYS)
def test_words_that_say_so(text):
    assert says_so(text, NOW)


@pytest.mark.parametrize("text", SILENT)
def test_words_that_do_not(text):
    assert not says_so(text, NOW)


@pytest.mark.parametrize("text", LET_OFF_WRONGLY)
def test_what_the_list_gets_wrong_is_known(text):
    assert says_so(text, NOW)


def test_it_is_the_date_asked_about_that_a_date_is_held_against():
    text = "From 1 January 2024 the fee is ₹500."
    assert says_so(text, THEN) and not says_so(text, NOW)
    for third, fourth in (("3 May 2015", "4 May 2015"), ("3-May-2015", "4-May-2015"), ("2015/05/03", "2015/05/04"),
                          ("the 3rd day of May 2015", "the 4th day of May 2015"), ("2015-05-03", "2015-05-04")):
        for words, so in ((f"until {third}", True), (f"until {fourth}", False), (f"since {third}", False),
                          (f"since {fourth}", True)):
            assert says_so(f"It was ₹300 {words}.", THEN) == so, words


@pytest.mark.parametrize("words, on, so", [
    ("before 2019", date(2019, 5, 3), True),  # that year has begun, so it is over
    ("before 2019", date(2019, 1, 1), True), ("before 2019", date(2018, 12, 31), False),
    ("until 2019", date(2019, 5, 3), False),  # that year has not ended
    ("till 2019", date(2019, 12, 31), False), ("up to 2019", date(2020, 1, 1), True),
    ("until December 2019", date(2019, 12, 1), True), ("until December 2019", date(2019, 11, 30), False),
    ("from 2019", date(2019, 1, 1), False), ("from 2019", date(2018, 12, 31), True),
])
def test_a_year_alone(words, on, so):
    assert says_so(f"The fee was ₹300 {words}.", on) == so


# ------------------------------------------------------------------ nearly the same


@pytest.mark.parametrize("text, words", [
    ("The log shall be kept for thirty days.", ["the", "log", "shall", "be", "kept", "for", 30, "days"]),
    ("the 30th day", ["the", 30, "day"]), ("the thirtieth day", ["the", 30, "day"]),
    ("the twenty-first day", ["the", 21, "day"]), ("twenty one days", [21, "days"]),
    ("one hundred and twenty-five", [125]), ("a hundred and fifty", ["a", 150]), ("2,026.50", [Fraction("2026.5")]),
    ("₹5,00,000", [500_000]), ("five lakh", [500_000]), ("Rs. 5 lakhs", ["rs", 500_000]), ("₹5 lac", [500_000]),
    ("five lakh twenty thousand and three", [520_003]), ("₹1.5 crore", [15_000_000]), ("3 mn", [3_000_000]),
    ("1 lakh crore", [10**12]), ("two thousand five hundred", [2_500]), ("lakhs of rupees", [100_000, "of", "rupees"]),
    # each of these is several numbers
    ("two, three or four", [2, 3, "or", 4]), ("between two and three", ["between", 2, "and", 3]), ("ten twenty", [10, 20]),
    ("30 60", [30, 60]), ("5 lakh and 10 men", [500_000, "and", 10, "men"]), ("two hundred (and ten)", [200, "and", 10]),
    ("paragraphs 1,2 and 13", ["paragraphs", 1, 2, "and", 13]),
    ("2/2021", [2, 2021]), ("twenty eleven", [20, 11]), ("30-60 days", [30, 60, "days"]),
    # a letter behind a figure belongs to it only in an ordinal
    ("form 15G", ["form", 15, "g"]), ("the 3rds", ["the", 3, "rds"]),
    ("The holder’s boat", ["the", "holder", "s", "boat"]), ("AN ANCHOR", ["an", "anchor"]), ("", []),
])
def test_a_number_is_one_word_with_its_value(text, words):
    assert said(text).words == tuple(w if isinstance(w, str) else f"#{w}" for w in words)
    assert said(text).alike[0] == tuple(w for w in words if not isinstance(w, str))


@pytest.mark.parametrize("joined, apart", [
    ("cannot", "can not"), ("can't", "can not"), ("isn’t", "is not"), ("won't", "will not"), ("shan't", "shall not"),
    ("needn't", "need not"), ("DOESN'T", "does not")])
def test_a_joined_not_is_a_not(joined, apart):
    assert said(joined) == said(apart) and said(joined).alike[1][TURNING.index("not")] == 1


def test_a_word_that_only_begins_like_a_not_is_none():
    assert not any(said("The notice on the knot by the northern nothingness of an exception").alike[1])


@pytest.mark.parametrize("size, others, same", [(10, 1, True), (10, 2, False), (20, 2, True), (20, 3, False),
                                                (9, 1, False), (19, 2, False), (30, 3, True), (30, 4, False)])
def test_nine_of_ten_words_have_to_be_the_same(size, others, same):
    words = [f"w{chr(97 + n % 26)}{'x' * (n // 26)}" for n in range(size)]
    one, other = said(" ".join(words)), said(" ".join(words[others:] + ["zz"] * others))
    assert len(one.words) == len(other.words) == size
    assert near(one, other) == near(other, one) == same


def test_a_longer_sentence_has_to_share_as_much():
    """9 words and 11 of which they share 9 are 18 of 20, and 9 and 12 are 18 of 21."""
    words = ["the", "master", "of", "a", "ferry", "shall", "ring", "the", "bell"]
    for more, same in ((2, True), (3, False)):
        one, other = said(" ".join(words)), said(" ".join([*words, "z", "y", "x"][: 9 + more]))
        assert near(one, other) == near(other, one) == same
