"""把 dist/ITestGUI 打成带日期的 zip，顺带算体积。"""
import os
import sys
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / 'dist' / 'ITestGUI'
DIST = ROOT / 'dist'


def human(n):
    for u in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or u == 'GB':
            return f'{n:.1f}{u}'
        n /= 1024
    return f'{n:.1f}GB'


def main():
    if not SRC.is_dir():
        print(f'没有目录：{SRC}，先跑 PyInstaller')
        return 1
    stamp = datetime.now().strftime('%Y%m%d')
    out = DIST / f'ITestGUI-{stamp}.zip'
    if out.exists():
        out.unlink()
    count = 0
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path in sorted(SRC.rglob('*')):
            if path.is_file():
                zf.write(path, path.relative_to(SRC.parent))
                count += 1
    print(f'[ok] {out.name} · {count} 个文件 · {human(out.stat().st_size)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
