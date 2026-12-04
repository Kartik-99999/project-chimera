"""Hostile-input sweep over studio definition validation.

Studio definitions arrive from API users, so validation must never
traceback: every shape below yields a list of error dicts (possibly
empty for the accidentally-valid). Sub-second; the corpus is
deliberately nasty, not realistic.
"""

from workbench import studio


HOSTILE = [
    None, [], "x", 42, True,
    {},
    {"environment": None},
    {"environment": "demo", "steps": None},
    {"environment": "demo", "steps": "x"},
    {"environment": "demo", "steps": [None, 42, "s", [], {}]},
    {"environment": "demo", "steps": [{"key": None, "type": None}]},
    {"environment": "demo",
     "steps": [{"key": "a", "type": "click"}] * 500},
    {"environment": "demo", "steps": [{"key": "k", "type": "fill",
                                       "value": "x" * 100000}]},
    {"environment": "demo", "steps": [{"key": "k" * 10000,
                                       "type": "click"}]},
    {"environment": "demo", "variables": None},
    {"environment": "demo", "variables": "x"},
    {"environment": "demo", "variables": [{"name": None}]},
    {"environment": "demo", "variables": [{"name": 1}] * 500},
    {"environment": "demo", "steps": [{"key": "a", "type": "click",
                                       "timeout_ms": True}]},
    {"environment": "demo", "steps": [{"key": "a", "type": "click",
                                       "timeout_ms": "x"}]},
    {"environment": "demo", "steps": [{"key": "a", "type": "click",
                                       "timeout_ms": 10 ** 12}]},
    {"environment": ["demo"]},
    {"environment": {"x": 1}},
    {"steps": [{"key": "a", "type": "verify-state",
                "expect": {"text": ["a"] * 10000}}],
     "environment": "demo"},
]


def test_validate_definition_never_tracebacks():
    for definition in HOSTILE:
        try:
            errors = studio.validate_definition(definition)
        except Exception as exc:  # noqa: BLE001 — probing
            raise AssertionError(
                f"traceback on {str(definition)[:80]!r}: "
                f"{type(exc).__name__}: {exc}") from exc
        assert isinstance(errors, list)
        for error in errors:
            assert isinstance(error, dict) and "code" in error
