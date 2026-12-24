"""Verify or install BettaScape-S3 for Waveshare SKU 33867."""
from pathlib import Path
import argparse, hashlib, json, struct, subprocess, sys, zlib
ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / 'dist'
PARTS = [(0x0000, 'bootloader.bin'), (0x8000, 'partitions.bin'), (0xE000, 'boot_app0.bin'), (0x10000, 'firmware.bin'), (0x310000, 'bettascape.bin')]
from build_assets import HEADER as ASSET_HEADER, validate_asset
def need(ok, message):
    if not ok: raise ValueError(message)
def verify():
    manifest = json.loads((DIST / 'manifest.json').read_text('utf-8'))
    need(manifest.get('sku') == 33867, '板型 SKU 不符')
    for i, (address, name) in enumerate(PARTS):
        raw = (DIST / name).read_bytes(); meta = manifest['images'].get(name)
        limit = PARTS[i + 1][0] if i + 1 < len(PARTS) else 0xFF0000
        need(meta and meta['offset'] == address and meta['bytes'] == len(raw) and
             0 < len(raw) <= limit - address and hashlib.sha256(raw).hexdigest() == meta['sha256'],
             name + ' 地址、长度或 SHA-256 错误')
        if name in ('bootloader.bin', 'firmware.bin'):
            need(raw[0] == 0xE9 and raw[12:14] == b'\x09\x00' and raw[23] == 1 and
                 hashlib.sha256(raw[:-32]).digest() == raw[-32:], name + ' 不是有效的 ESP32-S3 镜像')
    partitions = {}
    raw = (DIST / 'partitions.bin').read_bytes()
    for pos in range(0, len(raw), 32):
        magic, kind, sub, offset, size, label, _ = struct.unpack_from('<HBBII16sI', raw, pos)
        if magic != 0x50AA: break
        partitions[label.rstrip(b'\0')] = (kind, sub, offset, size)
    need(partitions.get(b'app0') == (0, 0x10, 0x10000, 0x300000), '应用分区表不匹配')
    need(partitions.get(b'betta') == (1, 0x40, 0x310000, 0xCE0000), '斗鱼资源分区表不匹配')
    asset = (DIST / 'bettascape.bin').read_bytes()
    info = validate_asset(asset)
    magic, version, fish_count, total, fish_off, fish_len, mask_off, mask_len, mask_count, crc = ASSET_HEADER.unpack_from(asset)
    need(magic == b'BSC3' and version == 3 and fish_count == 1 and total == len(asset), '斗鱼资源包头错误')
    need(0 < mask_count <= 16 and mask_len and mask_off + mask_len == total and zlib.crc32(asset[ASSET_HEADER.size:]) == crc,
         '斗鱼资源包长度或 CRC 错误')
    species = manifest.get('species')
    need(isinstance(species, dict) and isinstance(species.get('id'), str) and isinstance(species.get('name'), str),
         'manifest 缺少所选鱼种信息')
    need(species.get('fishPackSha256') == hashlib.sha256(asset[fish_off:fish_off + fish_len]).hexdigest(),
         '固件内鱼种帧包与 manifest 校验值不一致')
    print(f"33867 固件、分区表、鱼种 {species['id']}、{info['maskCount']} 组动画遮罩和 SHA-256 校验通过。")
def tools():
    bundled = ROOT / '.pio/packages/tool-esptoolpy/esptool.py'
    candidates = ([[sys.executable, str(bundled)]] if bundled.is_file() else []) + [[sys.executable, '-m', 'esptool']]
    for args in candidates:
        if subprocess.run([*args, 'version'], capture_output=True).returncode == 0: return args
    print('命令行烧录需要 esptool 4.9.0。正在安装到本地 .flash-tools 环境。')
    env = ROOT / '.flash-tools'; py = env / ('Scripts/python.exe' if sys.platform == 'win32' else 'bin/python')
    if not py.exists(): subprocess.check_call([sys.executable, '-m', 'venv', str(env)])
    args = [str(py), '-m', 'esptool']
    if subprocess.run([*args, 'version'], capture_output=True).returncode != 0:
        subprocess.check_call([str(py), '-m', 'pip', 'install', 'esptool==4.9.0'])
    return args
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true'); parser.add_argument('--port')
    parser.add_argument('--baud', type=int, default=460800)
    opts = parser.parse_args(); verify()
    if opts.check: return
    print('仅适用于 Waveshare SKU 33867。烧录会全片擦除 16 MiB Flash，清除 NVS、Wi-Fi 和设备设置。')
    tool = tools(); port = opts.port
    if not port:
        subprocess.run([*tool, 'list-ports', '-v'])
        port = input('输入目标串口，例如 COM5。直接回车退出 > ').strip()
        if not port: return
    command = [*tool, '--chip', 'esp32s3', '--port', port, '--baud', str(opts.baud),
               '--after', 'hard_reset', 'write_flash', '--flash_size', '16MB', '--erase-all']
    command += [v for address, name in PARTS for v in (hex(address), str(DIST / name))]
    subprocess.check_call(command)
    print('烧录完成。设备启动后检查斗鱼画面，手机连接 BettaScape-S3 后访问 http://192.168.4.1/')
if __name__ == '__main__': main()
