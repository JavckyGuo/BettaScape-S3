"""Create a verified firmware package and self-contained offline Web Serial flasher."""
from pathlib import Path
import argparse
from zipfile import ZipFile, ZIP_DEFLATED
import datetime, gzip, hashlib, json, re, shutil, subprocess, sys, struct, zlib
sys.dont_write_bytecode = True
from flash import ROOT, DIST, PARTS, need, verify
from species_pack import load_species_pack
VERSION = '1.3.0'
RELEASE_DATE = datetime.date.today().isoformat()
BUILD = ROOT / '.pio/build/betta_33867'
BOOT_APP0 = ROOT / '.pio/packages/framework-arduinoespressif32/tools/partitions/boot_app0.bin'
ASSET = ROOT / 'assets/bettascape.bin'
def sha256(data): return hashlib.sha256(data).hexdigest()
def zip_files(target, files):
    with ZipFile(target, 'w', compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for source, arcname in sorted(files, key=lambda row: row[1]): archive.write(source, arcname)
    with ZipFile(target) as archive: need(archive.testzip() is None, 'ZIP 校验失败')
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--species', default='betta-glow-base', help='species-pack slug included in this firmware')
    options = parser.parse_args()
    species_meta, species_pack, _species_dir = load_species_pack(options.species)
    DIST.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, str(ROOT / 'scripts/generate_themes.py')], check=True)
    subprocess.run([sys.executable, str(ROOT / 'scripts/build_assets.py'), '--species', options.species], check=True)
    for _, name in PARTS:
        source = BOOT_APP0 if name == 'boot_app0.bin' else ASSET if name == 'bettascape.bin' else BUILD / name
        need(source.is_file(), '缺少构建输入 ' + str(source))
        shutil.copyfile(source, DIST / name)
    theme_data = json.loads((ROOT / 'themes.json').read_text('utf-8'))
    manifest = {
        'version': VERSION, 'channel': 'stable', 'releaseDate': RELEASE_DATE, 'sku': 33867, 'images': {},
        'species': {'id': species_meta['slug'], 'name': species_meta['displayName'],
                    'fishPackSha256': sha256(species_pack)},
        'themes': [{'id': theme['id'], 'name': theme['name'], 'palettes': [item['name'] for item in theme['palettes']]}
                   for theme in theme_data['themes']],
    }
    for offset, name in PARTS:
        data = (DIST / name).read_bytes()
        manifest['images'][name] = {'offset': offset, 'bytes': len(data), 'sha256': sha256(data)}
    header = (BUILD / 'generated/page.h').read_text('ascii')
    page = bytes(map(int, re.findall(r'\d+', header.split('{', 1)[1])))
    need(gzip.decompress(page) == (ROOT / 'web/index.html').read_bytes(), '固件控制页的生成头已过期')
    need(page in (DIST / 'firmware.bin').read_bytes(), '固件镜像中找不到手机控制页，请重建固件')
    manifest['webGzipBytes'] = len(page)
    (DIST / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', 'utf-8')
    verify()
    subprocess.run(['node', str(ROOT / 'scripts/build-web-flasher.cjs')], check=True)
    release_base = f"BettaScape-S3-33867-{species_meta['slug']}-v{VERSION}"
    flasher = DIST / f'{release_base}-WebFlasher.html'
    flash_files = [(ROOT / 'README.md', 'BettaScape-S3/README.md'),
                   (ROOT / 'Flash-33867.cmd', 'BettaScape-S3/Flash-33867.cmd'),
                   (ROOT / 'scripts/flash.py', 'BettaScape-S3/scripts/flash.py'),
                   (ROOT / 'scripts/build_assets.py', 'BettaScape-S3/scripts/build_assets.py'),
                   (ROOT / 'scripts/species_pack.py', 'BettaScape-S3/scripts/species_pack.py'),
                   (DIST / 'manifest.json', 'BettaScape-S3/dist/manifest.json'),
                   (flasher, 'BettaScape-S3/dist/' + flasher.name)]
    flash_files += [(DIST / name, 'BettaScape-S3/dist/' + name) for _, name in PARTS]
    base = DIST / f"BettaScape-S3-33867-{species_meta['slug']}-Flash.zip"
    versioned = DIST / f'{release_base}-Flash.zip'
    zip_files(base, flash_files); shutil.copyfile(base, versioned)
    source_files = []
    for name in ('README.md', 'Flash-33867.cmd', 'platformio.ini', 'partitions.csv', 'themes.json', 'requirements-fish-tools.txt'):
        source_files.append((ROOT / name, 'BettaScape-S3/' + name))
    for folder in ('boards', 'include', 'src', 'scripts', 'web', 'assets', 'species-packs', 'schemas', 'test', 'preview', '.agents'):
        for path in (ROOT / folder).rglob('*'):
            if not path.is_file() or 'results' in path.parts or '.drafts' in path.parts or '__pycache__' in path.parts or path.suffix == '.pyc': continue
            source_files.append((path, 'BettaScape-S3/' + path.relative_to(ROOT).as_posix()))
    source_zip = DIST / f'{release_base}-Source.zip'
    zip_files(source_zip, source_files)
    checks = [versioned, source_zip, flasher, DIST / 'firmware.bin', DIST / 'bettascape.bin', DIST / 'manifest.json']
    sums = ''.join(f'{sha256(path.read_bytes())}  {path.name}\n' for path in checks)
    (DIST / f'SHA256SUMS-{species_meta["slug"]}-v{VERSION}.txt').write_text(sums, 'ascii')
    for path in (versioned, source_zip, flasher, DIST / 'manifest.json'):
        print(path.name, f'{path.stat().st_size:,} bytes')
    print('Flash payload:', f'{sum(x["bytes"] for x in manifest["images"].values()):,}', 'bytes')
if __name__ == '__main__': main()


