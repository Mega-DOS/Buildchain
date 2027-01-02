"""Compare QEMU 10 and QEMU 11 production-compiler guest products.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import argparse
import json
from pathlib import Path


BUILDS = ("answer-41", "answer-42", "answer-41-retry")
PRODUCTS = ("frame", "cc_log", "s", "obj", "exe")


def compared(report):
    if report.get("outcome") != "passed":
        raise ValueError("guest report did not pass")
    guest = report.get("guest_results", {})
    builds = guest.get("builds", {})
    if set(builds) != set(BUILDS):
        raise ValueError("guest report has an unexpected build inventory")
    if not builds["answer-41-retry"].get("reproduced"):
        raise ValueError("guest report did not reproduce the clean retry")
    return {
        "buildchain": report["buildchain"],
        "core": report["core"],
        "compiler": report["compiler_build"]["image"],
        "compiler_report": report["compiler_build"]["report"],
        "seed": {name: report["seed"][name] for name in ("GUESTCC", "AS", "LD")},
        "tools": guest["tools"],
        "products": {name: {field: builds[name][field] for field in PRODUCTS}
                     for name in BUILDS},
        "failures": {
            "missing_header": {field: guest["failures"]["missing_header"][field]
                               for field in ("frame", "input", "assembly", "diagnostic")},
            "short_output": {field: guest["failures"]["short_output"][field]
                             for field in ("frame", "input", "prefix", "diagnostic")},
        },
    }


def compare(first_path, second_path):
    paths = [Path(path).resolve(strict=True) for path in (first_path, second_path)]
    reports = [json.loads(path.read_text()) for path in paths]
    profiles = {report.get("engine_profile") for report in reports}
    if profiles != {"qemu10", "qemu11"}:
        raise ValueError(f"expected one qemu10 and one qemu11 report, got {profiles}")
    first, second = map(compared, reports)
    if first != second:
        raise ValueError("QEMU 10 and QEMU 11 guest products or inputs differ")
    return {"reports": list(map(str, paths)), "engine_profiles": sorted(profiles), **first}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("qemu10_report", type=Path)
    parser.add_argument("qemu11_report", type=Path)
    args = parser.parse_args()
    result = compare(args.qemu10_report, args.qemu11_report)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
