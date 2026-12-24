"""Exercise rejection of corrupt and mismatched release HEX files."""

import unittest
import json
from pathlib import Path
import tempfile
from unittest.mock import patch

import package_firmware

from package_firmware import verify_hex


def record(kind, offset, data=b""):
    fields = bytes([len(data)]) + offset.to_bytes(2, "big") + bytes([kind]) + data
    return b":" + (fields + bytes([-sum(fields) % 256])).hex().encode("ascii")


class FirmwareHexTests(unittest.TestCase):
    vector = bytes.fromhex("0000012011000008") + b"MBM1\0"
    valid = [record(4, 0, b"\x08\x00"), record(0, 0, vector), record(0, 16, b"\0\0"), record(1, 0)]

    def test_accepts_valid_image(self):
        self.assertEqual(verify_hex(b"\n".join(self.valid), "MBM1"), len(self.vector) + 2)

    def test_rejects_bad_checksum_and_wrong_board(self):
        corrupt = self.valid.copy()
        corrupt[1] = corrupt[1][:-2] + b"00"
        with self.assertRaisesRegex(ValueError, "checksum"):
            verify_hex(b"\n".join(corrupt), "MBM1")
        with self.assertRaisesRegex(ValueError, "identifier"):
            verify_hex(b"\n".join(self.valid), "MBM2")

    def test_rejects_overlap_and_reserved_flash(self):
        for extra in ([record(0, 2, b"\0")], [record(4, 0, b"\x08\x02"), record(0, 0, b"\0")]):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                verify_hex(b"\n".join(self.valid[:-1] + extra + self.valid[-1:]), "MBM1")

    def test_requires_eof(self):
        with self.assertRaisesRegex(ValueError, "EOF"):
            verify_hex(b"\n".join(self.valid[:-1]), "MBM1")


class SelectedBoardPackagingTests(unittest.TestCase):
    def test_axes_revision_is_vib_only(self):
        self.package_selected(build_version='1.0.0', artifact_revision='axes1')

    def test_semver_tags_for_current_and_next_build(self):
        for version in ('1.0.0', '1.0.1'):
            self.package_selected(release_series='20261224', build_version=version)

    def test_current_generation_uses_independent_dev_tags(self):
        self.package_selected(custom_build=True, release_series="20261224")

    def test_custom_build_directory_uses_its_hex_and_identity(self):
        self.package_selected(custom_build=True)

    def test_v2_release_does_not_read_or_package_v1(self):
        self.package_selected()

    def package_selected(self, custom_build=False, release_series=None, build_version=None, artifact_revision=None):
        with tempfile.TemporaryDirectory() as temp:
            checkout = Path(temp) / "checkout"
            build = Path(temp) / "custom-build" if custom_build else checkout / "build-mybox"
            build.mkdir(parents=True)
            output = Path(temp) / "release"
            for board in ("mini-v2", "mini-v2-vib"):
                target, identifier, _ = package_firmware.BOARDS[board]
                vector = bytes.fromhex("0000012011000008") + identifier.encode() + b"\0"
                content = [record(4, 0, b"\x08\x00"), record(0, 0, vector),
                           record(0, 16, b"\0\0"), record(1, 0)]
                (build / f"inav_9.1.0_{target}.hex").write_bytes(b"\n".join(content))
            line = {"upstream_tag": "9.1.0", "branch": "inav-9", "inav_major": 9}
            if release_series:
                line["release_series"] = release_series
            if build_version:
                line["build_version"] = build_version
            argv = ["package_firmware.py", "--checkout", str(checkout), "--output", str(output),
                    "--revision", "18", "--boards", "mini-v2", "mini-v2-vib"]
            if artifact_revision:
                argv[-2:] = ["mini-v2-vib"]
                argv.extend(["--artifact-revision", artifact_revision])
            if build_version:
                description = Path(temp) / "changes.json"
                description.write_text(json.dumps({"mini-v2": "Исправление обычной Mini 1.2.", "mini-v2-vib": "Исправление только Mini 1.2 Vib."}))
                argv.extend(["--changes-file", str(description)])
            if custom_build:
                argv.extend(["--build-dir", str(build)])
            with patch("sys.argv", argv), patch.object(package_firmware, "load_line", return_value=line), \
                    patch.object(package_firmware, "check_checkout", return_value="upstream"), \
                    patch.object(package_firmware, "git_revision", return_value="source"), \
                    patch.object(package_firmware, "load_verified", return_value={"revision": 18}) as load_identity, \
                    patch.object(package_firmware, "verify_embedded"):
                package_firmware.main()
            load_identity.assert_called_once_with(build, line, "source", 18)
            self.assertEqual({p.name for p in output.iterdir()}, {"mini-v2-vib"} if artifact_revision else {"mini-v2", "mini-v2-vib"})
            for board in (("mini-v2-vib",) if artifact_revision else ("mini-v2", "mini-v2-vib")):
                manifest = json.loads((output / board / "manifest.json").read_text())
                if build_version:
                    self.assertTrue(manifest["release"].endswith("-dev" + build_version + ("-" + artifact_revision if artifact_revision else "")))
                    if artifact_revision: self.assertEqual(manifest["artifact_revision"], artifact_revision)
                    self.assertEqual(manifest["build_version"], build_version)
                elif release_series:
                    self.assertTrue(manifest["release"].endswith("-dev18-20261224"))
                self.assertEqual(manifest["board"], board)
                self.assertEqual(manifest["revision"], 18)
