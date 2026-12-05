import pytest

from app.orchestration.agreement.canonicalize import (
    AnswerFormat,
    canonicalize,
    extract_number,
    extract_option,
    extract_yes_no,
    normalize_text,
)
from app.orchestration.agreement.compare import (
    ExactMatch,
    NormalizedMatch,
    TokenF1Match,
    make_comparator,
    token_f1,
    vote,
)


def test_normalize_text():
    assert normalize_text("The  Quick, Brown Fox!") == "quick brown fox"


def test_canonicalize_formats():
    assert canonicalize("The answer is $1,234.50 dollars", AnswerFormat.NUMERIC) == "1234.5"
    assert canonicalize("12.0", AnswerFormat.NUMERIC) == "12"
    assert canonicalize("(b) Paris", AnswerFormat.OPTION) == "B"
    assert canonicalize("B. Paris", AnswerFormat.OPTION) == "B"
    assert canonicalize("Yes, definitely.", AnswerFormat.YES_NO) == "yes"
    assert canonicalize("False.", AnswerFormat.YES_NO) == "no"
    assert canonicalize("It looks bearish to me, not neutral", AnswerFormat.LABEL,
                        ["neutral", "bearish"]) == "bearish"  # first label mentioned
    assert canonicalize("rambling", AnswerFormat.OPTION) == "rambling"  # falls back to text


def test_canonicalize_auto():
    assert canonicalize("Yes.", AnswerFormat.AUTO) == "yes"
    assert canonicalize("42", AnswerFormat.AUTO) == "42"
    long = "Well, " + "word " * 30
    assert canonicalize(long, AnswerFormat.AUTO) == normalize_text(long)


def test_option_extraction_does_not_misfire_on_words():
    assert extract_option("Apples are tasty") is None
    assert extract_yes_no("Nobody knows") is None
    assert extract_number("no digits") is None


def test_exact_vs_normalized():
    assert not ExactMatch().agree("Paris", "paris")
    assert NormalizedMatch().agree("Paris.", "paris")


def test_token_f1_values_and_threshold():
    assert token_f1("a b c d", "a b c d") == 1.0
    assert token_f1("cat sat", "dog ran") == 0.0
    assert 0 < token_f1("the cat sat on mat", "cat sat on a mat") <= 1
    assert TokenF1Match(0.5).agree("big red apple", "red apple")
    assert not TokenF1Match(0.99).agree("big red apple", "red apple")
    with pytest.raises(ValueError):
        TokenF1Match(1.5)


def test_token_f1_is_not_semantic_equivalence():
    # high lexical overlap, opposite meaning: documented limitation
    assert TokenF1Match(0.8).agree("the drug is safe for children", "the drug is not safe for children")


def test_vote_patterns():
    cmp = make_comparator("exact")
    v = vote(["a", "a"], cmp)
    assert v.pattern == "AA" and v.unanimous and v.share == 1.0
    v = vote(["a", "a", "b"], cmp)
    assert v.pattern == "AAB" and v.top_size == 2 and not v.tied and v.plurality_index == 0
    v = vote(["a", "b", "c"], cmp)
    assert v.pattern == "ABC" and v.tied
    v = vote(["a", "b", "a"], cmp)
    assert v.pattern == "ABA" and v.top_size == 2
    assert vote([], cmp).n == 0


def test_unknown_comparator():
    with pytest.raises(ValueError):
        make_comparator("semantic")
