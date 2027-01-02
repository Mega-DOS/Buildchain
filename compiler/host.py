"""Build the ordinary host compiler from its include-selected sources.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import argparse
import os
from pathlib import Path
import subprocess


HERE = Path(__file__).resolve().parent
CFLAGS = ("-std=c23", "-Wall", "-Wextra", "-Werror", "-O2")
NO_DEFAULT_CONFIG = "--no-default-config"
CLANG_ENVIRONMENT = (
    "CCC_OVERRIDE_OPTIONS",
    "CPATH",
    "C_INCLUDE_PATH",
    "CPLUS_INCLUDE_PATH",
    "OBJC_INCLUDE_PATH",
)
ENTRY = HERE / "linux_cc.c"
SUPPORT = (ENTRY, HERE / "cc.c", HERE.parent / "experiments/ld/bootstrap_host.c")


def clang_environment(environment=None):
    """Copy an environment without ambient Clang source-selection inputs."""
    clean = dict(os.environ if environment is None else environment)
    for name in CLANG_ENVIRONMENT:
        clean.pop(name, None)
    return clean


def command(clang, output, entry=ENTRY):
    return [clang, NO_DEFAULT_CONFIG, *CFLAGS, entry, "-o", output]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clang", default="clang")
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    raise SystemExit(subprocess.run(command(args.clang, args.output),
                                    env=clang_environment()).returncode)
