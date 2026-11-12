"""Does what a member typed into the ask bar name a food that is already on the board?

Pure functions over names: no database, no request. `match_food_name` is the rule;
the view decides which Shares the member is allowed to see.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

# How a Share's food name relates to what was typed. Lower sorts first.
EXACT = 0  # the same food
MORE_SPECIFIC = 1  # typed "cheese", the Share is "Swiss Cheese"
MORE_GENERAL = 2  # typed "swiss cheese", the Share is "Cheese"

# Two words this alike are taken to be one word misspelt. Strict on purpose: at 0.85
# "brocoli" finds "broccoli" and "avacado" finds "avocado", while "pasta" does not find
# "paste" and "butter" does not find "batter".
TYPO_CUTOFF = 0.85
# Short words have too few letters to tell a typo from a different word ("pea", "tea").
TYPO_MIN_LENGTH = 4

_WORD = re.compile(r"[^\W_]+")


def food_words(name: str) -> list[str]:
    """The words of a food name: lower-cased, punctuation dropped."""
    return _WORD.findall(name.casefold().replace("'", "").replace("’", ""))


def _singulars(word: str) -> set[str]:
    """The word and what it might be the plural of. Deliberately generous: these are only
    ever compared with another word's set, so a wrong guess ("swis") matches nothing."""
    forms = {word}
    if len(word) > 3 and word.endswith("s"):
        forms.add(word[:-1])
        if word.endswith("es"):
            forms.add(word[:-2])
        if word.endswith("ies"):
            forms.add(word[:-3] + "y")
        if word.endswith("ves"):
            forms.add(word[:-3] + "f")
    return forms


def same_word(a: str, b: str) -> bool:
    """True when two words are the same once plurals and close misspellings are allowed for."""
    if _singulars(a) & _singulars(b):
        return True
    if min(len(a), len(b)) < TYPO_MIN_LENGTH:
        return False
    return SequenceMatcher(None, a, b).ratio() >= TYPO_CUTOFF


def _all_found(words: list[str], among: list[str]) -> bool:
    return all(any(same_word(w, other) for other in among) for w in words)


def match_food_name(typed: str, name: str) -> int | None:
    """How `name` (a food on the board) answers what the member `typed`, or None.

    A name matches when one contains the other, word for word: every typed word is in
    the name (EXACT or MORE_SPECIFIC), or every word of the name was typed (MORE_GENERAL).
    A word in common is not enough: "swiss cheese" does not match "Cheddar Cheese".
    """
    typed_words, name_words = food_words(typed), food_words(name)
    if not typed_words or not name_words:
        return None
    typed_in_name = _all_found(typed_words, name_words)
    name_in_typed = _all_found(name_words, typed_words)
    if typed_in_name and name_in_typed:
        return EXACT
    if typed_in_name:
        return MORE_SPECIFIC
    if name_in_typed:
        return MORE_GENERAL
    return None
