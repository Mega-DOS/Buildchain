"""Compare stable QEMU 10/11 products from the on-box CC repeat.

Mega-DOS contributors and OpenAI Codex. MIT, see ../LICENSE.
"""
import argparse
import json
from pathlib import Path


def generation(row):
    return {"translator": row["translator"], "capacities": row["capacities"],
            "products": row["products"], "member_bytes": row["member_bytes"],
            "object_inventory": row["object_inventory"],
            "pe": row["pe"], "static_stack": row["static_stack"],
            "collection": {key: row["collection"][key] for key in ("command", "reply")},
            "reservation_peaks": {key: value["reservation_peak_frames"]
                                  for key, value in row["runs"].items()}}


def program(row):
    return {key: row[key] for key in ("answer", "products", "pe", "object_inventory")}


def short_output(row):
    run = row["run"]
    return {key: row[key] for key in ("frame", "prefix", "diagnostic", "diagnostic_text")} | {
        "run": {key: run[key] for key in ("command", "reply", "reservation_peak_frames")}}


def compared(report):
    if report.get("outcome") != "passed":
        raise ValueError("guest repeat report did not pass")
    guest = report["guest_results"]
    uploads = [{key: row[key] for key in ("phase", "name", "origin", "identity")}
               for row in guest["uploads"]]
    qualification = guest["qualification"]
    return {
        "buildchain": report["buildchain"], "core": report["core"],
        "source": report["source"], "seeds": report["seeds"], "uploads": uploads,
        "generations": {name: generation(row) for name, row in guest["generations"].items()},
        "removals": guest["removals"], "comparison": guest["comparison"],
        "qualification": {
            "program_37": program(qualification["program_37"]),
            "program_38": program(qualification["program_38"]),
            "frame_edit": qualification["frame_edit"],
            "short_output": short_output(qualification["short_output"]),
            "retry_38": program(qualification["retry_38"]),
            "retry_equal": qualification["retry_equal"],
            "retained": qualification["retained"]},
        "resources": {key: guest[key] for key in ("peak_buffer_bytes", "peak_slots", "final")}}


def compare(first_path, second_path):
    paths = [Path(path).resolve(strict=True) for path in (first_path, second_path)]
    reports = [json.loads(path.read_text()) for path in paths]
    profiles = {report.get("engine_profile") for report in reports}
    if profiles != {"qemu10", "qemu11"}:
        raise ValueError(f"expected qemu10 and qemu11 reports, got {profiles}")
    first, second = map(compared, reports)
    if first != second:
        raise ValueError("QEMU 10 and QEMU 11 guest repeat products differ")
    return {"reports": list(map(str, paths)), "engine_profiles": sorted(profiles), **first}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("qemu10_report", type=Path)
    parser.add_argument("qemu11_report", type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(args.qemu10_report, args.qemu11_report), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
