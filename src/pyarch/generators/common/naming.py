import keyword
import re

from pyarch.errors import PyArchError

MODULE_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")


def normalize_module_name(module_name: str) -> str:
    normalized = module_name.strip().lower().replace("-", "_")

    if not MODULE_NAME_PATTERN.fullmatch(normalized):
        raise PyArchError(
            "Module name must start with a letter and contain only "
            "lowercase letters, numbers, and underscores"
        )

    if keyword.iskeyword(normalized):
        raise PyArchError(f"Module name cannot be a Python keyword: {normalized}")

    return normalized


def to_pascal_case(module_name: str) -> str:
    return "".join(part.capitalize() for part in module_name.split("_"))


IRREGULAR_PLURALS = {
    "child": "children",
    "foot": "feet",
    "goose": "geese",
    "man": "men",
    "mouse": "mice",
    "person": "people",
    "tooth": "teeth",
    "woman": "women",
}
UNCOUNTABLE_WORDS = frozenset(
    {
        "data",
        "equipment",
        "feedback",
        "info",
        "information",
        "media",
        "metadata",
        "news",
        "series",
        "species",
    }
)
SINGULAR_WORDS_ENDING_WITH_S = frozenset(
    {"alias", "atlas", "bias", "bus", "canvas", "gas", "lens", "plus"}
)


def pluralize_identifier(module_name: str) -> str:
    prefix, separator, word = module_name.rpartition("_")
    plural = _pluralize_word(word)
    return f"{prefix}{separator}{plural}" if prefix else plural


def url_segment(module_name: str) -> str:
    """URL path segment of a module: the plural resource name with dashes."""

    return dasherize(pluralize_identifier(module_name))


def dasherize(identifier: str) -> str:
    return identifier.replace("_", "-")


def _pluralize_word(word: str) -> str:
    if word in IRREGULAR_PLURALS:
        return IRREGULAR_PLURALS[word]
    if word in UNCOUNTABLE_WORDS or word in IRREGULAR_PLURALS.values():
        return word
    if _looks_plural(word):
        return word
    if word.endswith(("s", "x", "z", "ch", "sh")):
        return f"{word}es"
    if word.endswith("y") and len(word) > 1 and word[-2] not in "aeiou":
        return f"{word[:-1]}ies"
    return f"{word}s"


def _looks_plural(word: str) -> bool:
    if word in SINGULAR_WORDS_ENDING_WITH_S:
        return False
    return word.endswith("s") and not word.endswith(("ss", "us", "is"))
