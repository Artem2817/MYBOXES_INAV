#!/usr/bin/env python3
"""Validate and package the three MYBOX H743 Mini INAV images."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess

from release_line import check_checkout, load_line
from release_metadata import load_changes, capabilities
from build_info import load_verified, revision_number, verify_embedded


BOARDS = {
    "mini": ("MYBOXH743MINI", "MBM1", "MyboxH743 Mini"),
    "mini-v2": ("MYBOXH743MINIV2", "MBM2", "MyboxH743 Mini v2"),
    "mini-v2-vib": ("MYBOXH743MINIV2VIB_BENCH", "MBVB", "MyboxH743 Mini v2 Vib"),
}
FLASH_START = 0x08000000
FLASH_END = 0x08200000
CONFIG_START = 0x08020000
CONFIG_END = 0x08040000


def verify_hex(content, identifier, identity=None):
    upper_address = 0
    records = []
    eof = False
    for line in content.splitlines():
        if eof or not line.startswith(b":"):
            raise ValueError("Unexpected record or data after EOF")
        record = bytes.fromhex(line[1:].decode("ascii"))
        if len(record) < 5 or len(record) != record[0] + 5 or sum(record) % 256:
            raise ValueError("Invalid HEX record length or checksum")
        offset = int.from_bytes(record[1:3], "big")
        kind = record[3]
        data = record[4:-1]
        if kind == 0 and data:
            records.append((upper_address + offset, data))
        elif kind == 1 and offset == 0 and not data:
            eof = True
        elif kind == 4 and offset == 0 and len(data) == 2:
            upper_address = int.from_bytes(data, "big") << 16
        elif kind != 5 or offset != 0 or len(data) != 4:
            raise ValueError(f"Unsupported HEX record {kind}")

    records.sort()
    if not eof or not records or records[0][0] != FLASH_START or len(records[0][1]) < 8:
        raise ValueError("Missing EOF or STM32 vector table")

    end = FLASH_START
    chunks = []
    for address, data in records:
        if address < end or address + len(data) > FLASH_END:
            raise ValueError("Overlapping records or data outside STM32H743 flash")
        if address < CONFIG_END and address + len(data) > CONFIG_START:
            raise ValueError("HEX overlaps the INAV configuration sector")
        chunks.append(data)
        end = address + len(data)

    reset = int.from_bytes(records[0][1][4:8], "little")
    if not reset & 1 or not any(address <= (reset & ~1) < address + len(data) for address, data in records):
        raise ValueError("Invalid STM32 reset vector")
    image = b"".join(chunks)
    if identifier.encode("ascii") + b"\0" not in image:
        raise ValueError(f"Board identifier {identifier} missing from image")
    if identity is not None:
        verify_embedded(image, identity)
    return len(image)


def git_revision(checkout, *args):
    return subprocess.check_output(["git", "-C", str(checkout), *args], text=True).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--build-dir", type=Path, help="Build directory used by BUILD_DIR; default: <checkout>/build-mybox")
    parser.add_argument("--changes-file", type=Path, help="JSON with separate public descriptions for Mini 1.2 and Vib")
    parser.add_argument("--boards", nargs="+", choices=tuple(BOARDS), default=("mini-v2", "mini-v2-vib"),
                        help="Package only these boards; default: all boards")
    parser.add_argument("--revision", type=revision_number, default=0, help="Numbered release, or 0 for an explicitly local build")
    parser.add_argument("--artifact-revision", choices=("axes1",), help="Approved immutable Vib orientation correction")
    args = parser.parse_args()
    line = load_line()
    if args.artifact_revision and (set(args.boards) != {"mini-v2-vib"} or not args.revision or line.get("build_version") != "1.0.0"):
        parser.error("axes1 is limited to Mini 1.2 Vib DEV 1.0.0")
    descriptions = load_changes(args.changes_file, required=bool(args.revision and line.get("build_version")), boards=args.boards)
    source_commit = check_checkout(line, args.checkout)
    upstream_release = line["upstream_tag"]
    version = upstream_release.split("-", 1)[0]
    project_commit = git_revision(Path(__file__).resolve().parents[1], "rev-parse", "HEAD")
    build_dir = args.build_dir or args.checkout / "build-mybox"
    identity = load_verified(build_dir, line, project_commit, args.revision)

    for board in dict.fromkeys(args.boards):
        target, identifier, board_name = BOARDS[board]
        suffix = f"r{args.revision}-dev" if args.revision else "local-" + project_commit[:8]
        if line.get("release_series") and args.revision:
            suffix = f"dev{args.revision}-{line['release_series']}"
        if line.get("build_version") and args.revision:
            suffix = f"dev{line['build_version']}"
        if args.artifact_revision:
            suffix += "-" + args.artifact_revision
        tag = f"myboxh743-{board}-{version}-{suffix}"
        filename = f"inav_{version}_{target}.hex"
        source = build_dir / filename
        content = source.read_bytes()
        try:
            image_size = verify_hex(content, identifier, identity)
        except ValueError as exc:
            raise ValueError(f"{filename}: {exc}") from exc
        checksum = sha256(content).hexdigest()
        output = args.output / board
        output.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, output / filename)
        manifest = {
            "schema": 2, "firmware": "inav", "release": tag, "channel": "dev" if args.revision else "local",
            "board": board, "board_name": board_name, "target": target,
            "board_identifier": identifier, "version": version, "revision": args.revision,
            "source_branch": line["branch"], "inav_major": line["inav_major"],
            "upstream_release": upstream_release, "upstream_commit": source_commit, "git_commit": project_commit,
            "build": identity,
            "bench_only": True, "image_size": image_size,
            "files": [{"name": filename, "size": len(content), "sha256": checksum}],
        }
        if line.get("build_version"):
            manifest["build_version"] = line["build_version"]
        if args.artifact_revision:
            manifest["artifact_revision"] = args.artifact_revision
        if board in ("mini-v2", "mini-v2-vib"):
            manifest["capabilities"] = capabilities(line["inav_major"], board)
        if descriptions.get(board):
            manifest["changes"] = descriptions[board]
        (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        (output / "SHA256SUMS.txt").write_text(f"{checksum}  {filename}\n" + sha256((output / "manifest.json").read_bytes()).hexdigest() + "  manifest.json\n", encoding="utf-8")
        print(f"Verified {tag}: {filename}, {image_size} flash bytes", flush=True)


if __name__ == "__main__":
    main()
