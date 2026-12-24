from pathlib import Path
import hashlib, json, unittest, zipfile
ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / 'dist'
class ReleasePackageTests(unittest.TestCase):
    def test_flash_manifest_images_and_archive(self):
        manifest = json.loads((DIST / 'manifest.json').read_text('utf-8'))
        self.assertEqual(manifest['sku'], 33867)
        self.assertRegex(manifest['version'], r'^\d+\.\d+\.\d+$')
        species_id = manifest['species']['id']
        self.assertRegex(species_id, r'^[a-z0-9]+(?:-[a-z0-9]+)*$')
        expected = {'bootloader.bin': 0x0000, 'partitions.bin': 0x8000, 'boot_app0.bin': 0xE000,
                    'firmware.bin': 0x10000, 'bettascape.bin': 0x310000}
        for name, offset in expected.items():
            data = (DIST / name).read_bytes()
            self.assertEqual(manifest['images'][name]['offset'], offset)
            self.assertEqual(manifest['images'][name]['bytes'], len(data))
            self.assertEqual(manifest['images'][name]['sha256'], hashlib.sha256(data).hexdigest())
        html = (DIST / f"BettaScape-S3-33867-{species_id}-v{manifest['version']}-WebFlasher.html").read_text('utf-8')
        self.assertIn('eraseAll: true', html)
        self.assertIn('bettascape.bin', html)
        self.assertNotIn('@@INLINE_ASSETS_JSON@@', html)
        with zipfile.ZipFile(DIST / f"BettaScape-S3-33867-{species_id}-v{manifest['version']}-Flash.zip") as archive:
            self.assertIsNone(archive.testzip())
            names = set(archive.namelist())
            self.assertIn('BettaScape-S3/scripts/build_assets.py', names)
            self.assertIn('BettaScape-S3/scripts/species_pack.py', names)
            for name in [*expected, f"BettaScape-S3/dist/BettaScape-S3-33867-{species_id}-v{manifest['version']}-WebFlasher.html"]:
                self.assertIn('BettaScape-S3/dist/' + name if name in expected else name, names)
if __name__ == '__main__': unittest.main()

