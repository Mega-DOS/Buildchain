"""experiments/ld-trial/build_tinycc.py | Build the host-only TinyCC trial.

Use a temporary checkout of the pinned source. See README.md for scope and
upstream licensing. Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
"""
import argparse
import shutil
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

REVISION = "3d75aa81765c1231b00a54249e3febb3619f0fb0"
HERE = Path(__file__).resolve().parent


def build(source, output):
    """Keep the external tree and its generated configuration untouched."""
    revision = subprocess.check_output(["git", "-C", source, "rev-parse", "HEAD"], text=True).strip()
    if revision != REVISION:
        raise ValueError(f"Expected TinyCC at {REVISION}")
    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "tinycc"
        subprocess.run(["git", "clone", "--quiet", "--no-hardlinks", "--no-checkout",
                        str(source.resolve()), str(root)], check=True)

        def run(*args):
            subprocess.run(args, cwd=root, check=True)

        run("git", "switch", "--quiet", "--detach", REVISION)
        run("./configure", "--cc=clang")
        run("make", "tccdefs_.h")
        # The single translation unit declares the target hooks in tcc.h.
        # Keep the original definitions under unused names in this build.
        # A call into any remaining instruction encoder must fail closed.
        generator = root / "x86_64-gen.c"
        code = generator.read_text()
        for name in ("load", "store", "gen_opi", "gfunc_prolog", "gfunc_epilog", "gfunc_call"):
            old = f"\nvoid {name}("
            if old not in code:
                raise ValueError(f"Missing TinyCC hook {name}")
            code = code.replace(old, f"\nvoid unused_{name}(")
        # TinyCC normally stores pending jump lists in machine-code
        # displacements. Our hooks keep symbolic edges in a separate table.
        for signature in ("int gjmp", "void gjmp_addr", "ST_FUNC int gjmp_cond",
                          "ST_FUNC int gjmp_append", "ST_FUNC void gsym_addr",
                          "ST_FUNC void gen_cvt_csti", "ST_FUNC void gen_cvt_sxtw"):
            result, name = signature.rsplit(" ", 1)
            old = f"\n{signature}("
            if code.count(old) != 1:
                raise ValueError(f"Missing TinyCC jump hook {name}")
            code = code.replace(old, f"\n{result} unused_{name}(")
        write_byte = "ST_FUNC void g(int c)\n{"
        if code.count(write_byte) != 1:
            raise ValueError("Missing TinyCC byte writer")
        generator.write_text(code.replace(write_byte, write_byte +
            '\n    if (!nocode_wanted) tcc_error("unsupported binary instruction");'))
        with generator.open("a") as f:
            f.write('\n#ifndef TARGET_DEFS_ONLY\n#include "md-symbolic.c"\n#endif\n')
        shutil.copyfile(HERE / "tinycc.c", root / "md-symbolic.c")
        run("clang", "-O2", "-DTCC_TARGET_X86_64", "-I.", "libtcc.c",
            "-o", root / "md-tcc", "-lm", "-ldl", "-lpthread")
        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=output.parent) as tmpout:
            shutil.copy2(root / "md-tcc", tmpout)
            (Path(tmpout) / "md-tcc").replace(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tinycc", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.tinycc, args.output)
