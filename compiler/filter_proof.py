"""compiler/filter_proof.py | Independent expectations for the two FILTER units.

These bytes only check exports. No object or image goes into the guest.
See filter.md. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
from hashlib import sha256
from pathlib import Path
from struct import pack, pack_into

from tools.build.program import _image

HERE = Path(__file__).resolve().parent
CALLER = (HERE / "filter.c").read_bytes()
HELPER = (HERE / "transform.c").read_bytes()
EDIT = HELPER.replace(b"+ 1;", b"+ 2;")
RUNTIME = (HERE / "stream.s").read_bytes()
PROBE = (HERE / "stream_probe.s").read_bytes()
SOURCES = {"A": CALLER, "H": HELPER, "D": EDIT}
SAMPLE = bytes.fromhex("00 0d ff")
# Cross a monitor page and finish with a non-page-sized tail.
BLOCK = bytes(range(256))*16 + SAMPLE
RECORD = pack("<8sHHHHBBBBIII", b"Mega-DOS", 1, 32, 0, 0x8664, 1, 1, 1, 0, 0, 0, 0)


def answer(data, step):
    return bytes((b + step) % 256 for b in data)


def invalid():
    """Pin each diagnostic to a byte in the actual input, including comments."""
    for old, new, token, why in (
        (b"pair[2]", b"pair[0]", b"0", "expected byte array extent"),
        (b"pair[2]", b"pair[9]", b"pair", "local limit"),
        (b"long byte =", b"long pair =", b"pair", "duplicate local"),
        (b"pair[0] =", b"pair[2] =", b"2", "invalid array index"),
        (b"pair[1]))", b"pair[byte]))", b"byte", "invalid array index"),
        (b"pair[0] =", b"lost =", b"lost", "unknown local"),
        (b"transform(pair[0])", b"transform(pair[1])", b"pair", "uninitialized local"),
        (b"transform(pair[0])", b"transform()", b")", "too few arguments"),
        (b"return byte <", b"return pair[0] <", b"pair", "uninitialized local"),
        (b"if (write_byte", b"while (write_byte", b"while", "nested loop unsupported"),
    ):
        at = CALLER.index(old)
        yield CALLER.replace(old, new, 1), at + new.index(token), why
    broken = EDIT.replace(b"byte + 2", b"byte + missing").replace(b"\n", b"\r\n")
    yield broken, broken.index(b"missing"), "unknown name"


# Assemble expectations by operation. Every comparison is signed in FILTER.
# The loop's conditional skip crosses 76 bytes, the back edge spans 126.
def imm(value):
    return b"\x48\xc7\xc0" + pack("<i", value)


CALL = bytes.fromhex("e8 00000000")
SAVE = bytes.fromhex("488945e0")
STORE = bytes.fromhex("488945e8")
READ = bytes.fromhex("488b45e8")
NEG = imm(1) + bytes.fromhex("48f7d8 4863c0")
LESS = bytes.fromhex("4889c1 488b45e0 4839c8 0f9cc0 480fb6c0 4863c0")
TEST = bytes.fromhex("4885c0 0f84")
RETURN = bytes.fromhex("c9 c3")
GRANT = CALL + SAVE + imm(1) + LESS + TEST + pack("<i", 9) + imm(1) + RETURN
# Slots at -8 and -16 hold the narrowed input and result. The -24 word
# keeps the full signed result of read_byte until after the EOF test.
BODY = (READ + bytes.fromhex("480fb6c0 488945f8 488b45f8 4889c7") + CALL
        + bytes.fromhex("480fb6c0 488945f0 488b45f0 4889c7") + CALL
        + TEST + pack("<i", 9) + imm(2) + RETURN + CALL + STORE + b"\xe9" + pack("<i", -126))
MAIN = (bytes.fromhex("55 4889e5 4883ec40") + GRANT*2 + CALL + STORE
        + NEG + SAVE + READ + LESS + TEST + pack("<i", 76) + BODY
        + READ + SAVE + NEG + LESS + TEST + pack("<i", 12) + imm(2)
        + b"\xe9" + pack("<i", 7) + imm(0) + RETURN)


def transform(step):
    return (bytes.fromhex("55 4889e5 4883ec10 4889f8 480fb6c0 488945f8 488b45f8 4863c0 488945f0")
            + imm(step) + bytes.fromhex("4889c1 488b45f0 4801c8 4863c0 480fb6c0") + RETURN)


# All symbol names exceed eight bytes. None denotes an absolute address.
IMPORTS = [("have_input", 542), ("have_output", 553), ("read_byte", 575),
           ("transform", 0), ("write_byte", 691)]
SITES = [(9, 1), (63, 2), (117, 3), (195, 4), (215, 5), (238, 3)]
# The three local, eight-byte words follow the six external symbols.
SLOTS = [(".Linput_slot", 0), (".Loutput_slot", 8), (".Llog_slot", 16)]
ENTRY_SITES = [(442, 6), (456, 7), (471, 8), (484, 0),  # publish, call
               (510, 6), (520, 7), (530, 8),            # clear
               (545, 6), (556, 7), (567, 8),            # query
               (578, 6), (694, 7), (709, 8)]            # read and write
ENTRY_START, ENTRY_END = 140, 948
PROBE_IMPORTS = IMPORTS[:3] + IMPORTS[4:]
PROBE_SITES = [(25, 1), (48, 2), (78, 4), (102, 3), (142, 4), (180, 3), (223, 4)]


def coff(code, symbols, sites, slots=()):
    names = bytearray()
    table = bytearray()
    for index, (name, offset) in enumerate([*symbols, *slots]):
        private = index >= len(symbols)
        section = 2 if private else int(offset is not None)
        table += pack("<IIIhHBB", 0, 4+len(names), offset or 0, section, 0, 3 if private else 2, 0)
        names += name.encode() + b"\0"
    fixups = b"".join(pack("<IIH", pos, index, 4) for pos, index in sites)
    bss = pack("<8s8xII12xI", b".bss", 24, 0, 0xc0400080) if slots else b""
    start = 100 + len(bss)
    end = start + len(code) + len(RECORD)
    return (pack("<HHIIIHH", 0x8664, 2+bool(bss), 0, end+len(fixups), len(symbols)+len(slots), 0, 0)
            + pack("<8s8xIII4xH2xI", b".text", len(code), start, end if sites else 0,
                   len(sites), 0x60300020) + bss
            + pack("<8s8xII12xI", b".mdabi", 32, start+len(code), 0x100800)
            + code + RECORD + fixups + table + pack("<I", 4+len(names)) + names)


def check_object(name, obj):
    if name == "S":
        code = obj[ENTRY_START:ENTRY_END]
        # Includes all zero REL32 addends for the call and twelve RIP-relative loads of addresses.
        if sha256(code).hexdigest() != "6c3839cd65b76a8e424ed9c0c0217829c8a5483fcdf6f0d4fd6fcd785051e7a3":
            raise ValueError("Changed stream entry")
        symbols = [("stream_main", None), *IMPORTS[:3], IMPORTS[4], ("program_main", 0)]
        expected = coff(code, symbols, ENTRY_SITES, SLOTS)
    elif name == "A":
        expected = coff(MAIN, [("stream_main", 0)] + [(n, None) for n, _ in IMPORTS], SITES)
    elif name == "P":
        code = obj[100:398]
        if sha256(code).hexdigest() != "7c9ffd867b54697cefdc0a3e27612eb9576d82537303c943e42f26037a1af96f":
            raise ValueError("Changed RBX probe instructions")
        expected = coff(code, [("stream_main", 0)] + [(n, None) for n, _ in PROBE_IMPORTS],
                        PROBE_SITES)
    else:
        expected = coff(transform({"H": 1, "D": 2}[name]), [("transform", 0)], [])
    if obj != expected:
        raise ValueError(f"Wrong {name} code, role, symbols or REL32")


def linked(runtime, prefix, caller, sites, targets):
    """Check a page of text followed by a private writable, zero-filled page."""
    check_object("S", runtime)
    entry = len(prefix)
    code = bytearray(prefix + runtime[ENTRY_START:ENTRY_END])
    for site, index in sites:
        pack_into("<i", code, caller+site, targets[index-1] - (caller+site+4))
    for site, index in ENTRY_SITES:
        target = caller if index == 0 else 4096 + SLOTS[index-6][1]
        pack_into("<i", code, entry+site, target - (entry+site+4))
    return _image([(b".text", bytes(code), len(code), 0x60000020),
                   (b".bss", b"", 24, 0xc0000080)], 4096, 16384)


def expected_image(runtime, step):
    """Canonical placements are helper +12, caller +68, raw entry +392."""
    stub = bytes.fromhex("e8 83010000 cd80 0f0b cccccc")
    targets = [12 if name == "transform" else 392+offset for name, offset in IMPORTS]
    return linked(runtime, stub + transform(step) + MAIN + b"\0\0", 68, SITES, targets)


def probe_image(runtime, probe):
    """Two ordinary objects. The probe starts at +12 and the entry at +312."""
    check_object("P", probe)
    stub = bytes.fromhex("e8 33010000 cd80 0f0b cccccc")
    return linked(runtime, stub + probe[100:398] + b"\0\0", 12, PROBE_SITES,
                  [312+offset for _, offset in PROBE_IMPORTS])
