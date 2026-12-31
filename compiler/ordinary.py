"""compiler/ordinary.py | Independent bytes for two ordinary C objects.

The link witness calls a separate helper with 40 and adds one to its result.
See README.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from struct import pack

from tools.build.program import _image

REQUEST = b"#pragma megados role program\n"
CALLER = b"long helper(long);\nlong program_main(void) { return 1 + helper(40); }\n"
HELPER = b"long helper(long x) { return x + 1; }\n"
EDIT = HELPER.replace(b"+ 1", b"+ 2")

# Both functions save RBP and allocate 16 bytes. The caller keeps its
# left operand at -8 across the call. The helper spills RDI and the
# pending x at -8 and -16. The call displacement starts at .text+30.
PROLOGUE = bytes.fromhex("55 4889e5 4883ec10")
CALL = PROLOGUE + bytes.fromhex(
    "48c7c001000000 488945f8 48c7c028000000 4889c7 e8 00000000 "
    "4889c1 488b45f8 4801c8 c9 c3")


def helper(increment):
    return (PROLOGUE + bytes.fromhex("4889f8 488945f8 488b45f8 488945f0 48c7c0")
            + pack("<i", increment) + bytes.fromhex("4889c1 488b45f0 4801c8 c9 c3"))


def expected_object(code, marker):
    """COFF with a single export and, in the caller, an undefined helper."""
    caller = code == CALL
    end = 100 + len(code) + len(marker)
    fixup = pack("<IIH", 30, 1, 4) if caller else b""
    symbols = pack("<IIIhHBB", 0, 4, 0, 1, 0, 2, 0) if caller else b""
    symbols += pack("<8sIhHBB", b"helper", 0, 0 if caller else 1, 0, 2, 0)
    strings = b"program_main\0" if caller else b""
    return (pack("<HHIIIHH", 0x8664, 2, 0, end+len(fixup), 1+caller, 0, 0)
            + pack("<8s8xIII4xH2xI", b".text", len(code), 100, end if caller else 0,
                   caller, 0x60300020)
            + pack("<8s8xII12xI", b".mdabi", len(marker), 100+len(code), 0x100800)
            + code + marker + fixup + symbols + pack("<I", 4+len(strings)) + strings)


def expected_image(increment):
    # Shorter object first. The stub calls +56, and the caller's REL32
    # resolves back to +12 relative to the next instruction at +90.
    stub = bytes.fromhex("e8 33000000 cd80 0f0b cccccc")
    code = stub + helper(increment) + b"\0\0" + CALL[:30] + pack("<i", -78) + CALL[34:]
    return _image([(b".text", code, len(code), 0x60000020)], 4096, 16384)
