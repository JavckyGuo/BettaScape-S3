from pathlib import Path
import sys
import unittest
import json
import struct
import tempfile
import hashlib
import unittest.mock
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_assets import HEADER, MASK_HEADER, MASK_RECORD, build_asset, build_mask_block, validate_asset, validate_pack
from generate_themes import generate
from species_pack import encode_frames, load_species_pack, publish_draft, register_draft, validate_species_dir


class AssetPackTests(unittest.TestCase):
    def test_upstream_pack_indices_and_strips(self):
        root = Path(__file__).resolve().parents[1] / "assets"
        for name in ("reef.pack", "pink.pack"):
            with self.subTest(name=name):
                self.assertGreater(len(validate_pack(root / name)), 3_000_000)

    def test_theme_registry_generates_twelve_palette_entries(self):
        root = Path(__file__).resolve().parents[1]
        config = json.loads((root / "themes.json").read_text("utf-8"))
        self.assertEqual(len(config["themes"]), 2)
        self.assertTrue(all(len(theme["palettes"]) == 6 for theme in config["themes"]))
        header = generate()
        for name in [theme["name"] for theme in config["themes"]]:
            self.assertIn(name, header)
        for palette in [item for theme in config["themes"] for item in theme["palettes"]]:
            self.assertIn(palette["name"], header)

    def test_animated_pattern_masks_cover_every_pose(self):
        root = Path(__file__).resolve().parents[1]
        assets = root / "assets"
        reef = validate_pack(assets / "reef.pack")
        config = json.loads((root / "themes.json").read_text("utf-8"))
        masks = build_mask_block(reef, config["masks"])
        data = HEADER.pack(b"BSC3", 3, 1, HEADER.size + len(reef) + len(masks),
                           HEADER.size, len(reef), HEADER.size + len(reef), len(masks), len(config["masks"]), 0)
        payload = reef + masks
        crc = __import__("zlib").crc32(payload)
        data = bytearray(data)
        struct.pack_into("<I", data, HEADER.size - 4, crc)
        info = validate_asset(bytes(data) + payload)
        self.assertEqual(info["maskCount"], len(config["masks"]))
        block = masks
        magic, count, frames = MASK_HEADER.unpack_from(block)
        self.assertEqual((magic, count, frames), (b"MSK1", len(config["masks"]), 168))
        table_start = MASK_HEADER.size
        data_start = table_start + count * frames * MASK_RECORD.size
        nonempty = [0] * count
        for index, record in enumerate(MASK_RECORD.iter_unpack(block[table_start:data_start])):
            offset, length, width, height = record
            self.assertGreater(width, 0)
            self.assertGreater(height, 0)
            self.assertLessEqual(offset + length, len(block))
            nonempty[index // frames] += sum(block[offset:offset + length]).bit_count()
        self.assertTrue(all(bits > 0 for bits in nonempty))

    def test_selected_species_build_contains_one_fish_pack(self):
        root = Path(__file__).resolve().parents[1]
        config = json.loads((root / "themes.json").read_text("utf-8"))
        metadata, fish, _folder = load_species_pack("betta-glow-base")
        asset, info = build_asset("betta-glow-base", config["masks"])
        header = HEADER.unpack_from(asset)
        self.assertEqual(header[:3], (b"BSC3", 3, 1))
        self.assertEqual(info["species"], metadata["slug"])
        self.assertEqual(info["fishBytes"], len(fish))
        self.assertEqual(validate_asset(asset)["maskCount"], len(config["masks"]))

    def test_transparent_pose_frames_encode_and_validate(self):
        with tempfile.TemporaryDirectory(prefix="fish-pack-test-") as temporary:
            folder = Path(temporary)
            frame_dir = folder / "frames"
            frame_dir.mkdir()
            for number in range(168):
                image = Image.new("RGBA", (8, 8), (0, 0, 0, 0))
                image.putpixel((2 + number % 2, 3), (70, 180, 240, 255))
                image.save(frame_dir / f"{number:03d}.png")
            anchors = folder / "anchors.json"
            anchors.write_text(json.dumps({"origin": [4, 4], "mouths": [[4, 4]] * 168}), "utf-8")
            output = folder / "fish.pack"
            size, digest = encode_frames(frame_dir, anchors, output)
            self.assertEqual(size, output.stat().st_size)
            self.assertEqual(len(digest), 64)
            self.assertEqual(len(validate_pack(output)), size)

    def test_draft_publishes_only_after_validated_animation_exists(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory(prefix="species-publish-test-") as temporary:
            temporary_root = Path(temporary) / "species-packs"
            draft_root = temporary_root / ".drafts"
            metadata_file = Path(temporary) / "fish.json"
            metadata = {
                "schemaVersion": 1,
                "slug": "publish-test-fish",
                "displayName": "Publish Test Fish",
                "animation": {"frameCount": 168, "format": "bettascape-rgb565-strips-v1"},
                "files": {"animation": "fish.pack"},
            }
            metadata_file.write_text(json.dumps(metadata), "utf-8")
            with unittest.mock.patch("species_pack.SPECIES_ROOT", temporary_root), \
                 unittest.mock.patch("species_pack.DRAFT_ROOT", draft_root):
                draft = register_draft(metadata_file)
                self.assertTrue(draft.is_relative_to(draft_root))
                pack = (root / "assets" / "reef.pack").read_bytes()
                (draft / "fish.pack").write_bytes(pack)
                metadata["sha256"] = {"fishPack": hashlib.sha256(pack).hexdigest()}
                (draft / "species.json").write_text(json.dumps(metadata), "utf-8")
                validate_species_dir(draft)
                published = publish_draft(metadata["slug"])
                self.assertEqual(published, temporary_root / metadata["slug"])
                self.assertTrue((published / "fish.pack").is_file())


if __name__ == "__main__":
    unittest.main()
