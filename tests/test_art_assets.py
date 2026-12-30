"""Static checks for bundled, DPI-aware game artwork assets."""

from __future__ import annotations

import struct
import unittest
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / "src" / "hw_identity_sandbox" / "ui" / "assets"
UI_SOURCE = ASSETS.parent
SCALES = ((1.0, "1x"), (1.25, "1.25x"), (1.5, "1.5x"), (1.75, "1.75x"), (2.0, "2x"))
LOGICAL = {"card": (330, 74), "banner": (1100, 220), "logo": (92, 22)}
GAMES = ("robrun", "rust")
LEGACY = ("robrun.png", "rust.png", "robrun-banner.png", "rust-banner.png")


def png_size(path: Path) -> tuple[int, int]:
    header = path.read_bytes()[:24]
    if header[:8] != b"\x89PNG\r\n\x1a\n":
        raise AssertionError(f"{path.name} is not a PNG file")
    return struct.unpack(">II", header[16:24])


class ArtworkAssetTests(unittest.TestCase):
    def test_each_game_has_local_card_banner_and_logo_variants(self):
        for game in GAMES:
            for kind, (base_w, base_h) in LOGICAL.items():
                for scale, tag in SCALES:
                    path = ASSETS / game / f"{kind}@{tag}.png"
                    self.assertTrue(path.is_file(), f"missing {path.relative_to(ASSETS)}")
                    self.assertGreater(path.stat().st_size, 500, path.name)
                    self.assertEqual(
                        png_size(path),
                        (round(base_w * scale), round(base_h * scale)),
                        f"{game}/{kind}@{tag}",
                    )

    def test_card_assets_have_a_consistent_aspect_ratio(self):
        # Card slots are fixed at 330x74 logical pixels for every game.
        for game in GAMES:
            for _scale, tag in SCALES:
                width, height = png_size(ASSETS / game / f"card@{tag}.png")
                self.assertEqual((width, height), (round(330 * _scale), round(74 * _scale)))

    def test_legacy_cropped_assets_are_removed_and_not_referenced(self):
        for name in LEGACY:
            self.assertFalse((ASSETS / name).exists(), name)
        for source in UI_SOURCE.glob("*.py"):
            text = source.read_text(encoding="utf-8")
            for name in LEGACY:
                self.assertNotIn(name, text, f"{name} still referenced in {source.name}")
            self.assertNotIn("http://", text, f"runtime URL found in {source.name}")
            self.assertNotIn("https://", text, f"runtime URL found in {source.name}")

    def test_asset_directories_are_compact_and_organised_per_game(self):
        entries = sorted(path.name for path in ASSETS.iterdir())
        self.assertEqual(entries, sorted(GAMES))
        for game in GAMES:
            files = sorted(path.name for path in (ASSETS / game).iterdir())
            expected = sorted(f"{kind}@{tag}.png" for kind in LOGICAL for _scale, tag in SCALES)
            self.assertEqual(files, expected)

    def test_application_icon_is_a_multi_size_ico(self):
        path = ASSETS.parents[1] / "resources" / "app.ico"
        data = path.read_bytes()
        self.assertEqual(data[:4], b"\x00\x00\x01\x00", "not a Windows ICO header")
        count = struct.unpack("<H", data[4:6])[0]
        self.assertGreaterEqual(count, 5)
        sizes = set()
        for index in range(count):
            entry = data[6 + index * 16 : 6 + (index + 1) * 16]
            width = entry[0] or 256
            height = entry[1] or 256
            length, offset = struct.unpack("<II", entry[8:16])
            self.assertEqual(width, height)
            self.assertGreater(length, 0)
            self.assertLessEqual(offset + length, len(data))
            sizes.add(width)
        self.assertTrue({16, 32, 48, 64, 128, 256}.issubset(sizes), sizes)


if __name__ == "__main__":
    unittest.main()
