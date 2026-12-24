"""Embed a single offline HTML document compressed with deterministic gzip."""
Import("env")
import gzip
from pathlib import Path
import subprocess
import sys
root = Path(env.subst("$PROJECT_DIR"))
subprocess.run([sys.executable, str(root / "scripts" / "generate_themes.py")], check=True)
subprocess.run([sys.executable, str(root / "scripts" / "build_assets.py")], check=True)
page = (root / "web" / "index.html").read_bytes()
payload = gzip.compress(page, compresslevel=9, mtime=0)
out = Path(env.subst("$BUILD_DIR")) / "generated"
out.mkdir(parents=True, exist_ok=True)
data = "#pragma once\nstatic const unsigned char pageGzip[] = {\n" + "\n".join(
    ",".join(str(b) for b in payload[i:i+32]) + "," for i in range(0,len(payload),32)
) + "\n};\n"
header = out / "page.h"
if not header.exists() or header.read_text(encoding="ascii") != data:
    header.write_text(data, encoding="ascii")
env.Append(CPPPATH=[str(out)])
print("Stage web page:",len(payload),"gzip bytes")
