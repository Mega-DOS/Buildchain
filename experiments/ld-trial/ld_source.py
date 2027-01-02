"""Extract default-profile LD fragments for compiler experiments.

Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""

DEFAULTS = ((b"LD_LIMIT", b"128*1024"),
            (b"LD_BSS_LIMIT", b"768*1024"),
            (b"LD_SYMBOLS", b"1024"),
            (b"LD_SITES", b"4096"))


def default_profile(fragment):
    """Resolve LD profile macros in an otherwise byte-faithful source slice."""
    for macro, value in DEFAULTS:
        if fragment.count(macro) != 1:
            raise ValueError(f"expected one {macro.decode()} in LD limit fragment")
        fragment = fragment.replace(macro, value)
    if b"LD_" in fragment:
        raise ValueError("unresolved LD profile macro")
    return fragment
