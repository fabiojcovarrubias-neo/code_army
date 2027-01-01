"""The lean Hypothesis profile of the slicing record keeper's property tests.

INTENT: Make every property run draw the same examples, with no time limit and no database.
OWNS: The profile only.
EXCLUDES: Files, fixtures and examples (`record_keeper_files.py` and the test modules).
SOURCE_OF_TRUTH: cc-slicing/slicing_record_keeper.md §10.
"""

from hypothesis import Phase, settings

settings.register_profile(
    "lean",
    derandomize=True,
    database=None,
    deadline=None,
    phases=[Phase.explicit, Phase.reuse, Phase.generate, Phase.target, Phase.shrink],
)
settings.load_profile("lean")
