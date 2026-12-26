#!/usr/bin/env python3
"""Build an Apple Silicon .app / DMG from this checkout. Never includes live data or credentials."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / 'desktop'
BUILD = DESKTOP / 'build'
DIST = ROOT / 'dist'
APP = DIST / 'AIChat.app'
VERSION = '1.0.9'
WX_SHA256 = 'def6bb4db99cfd69eda0011201a44eda4b58d4f62a0d803e9e725696427f3243'


def run(*args, **kwargs):
    subprocess.run([str(a) for a in args], check=True, **kwargs)


def icon():
    """Generate the full native macOS icon format from the project's original artwork."""
    source = ROOT / 'panel/ui/wechat-reply.png'
    directory = BUILD / 'AppIcon.iconset'
    if directory.exists(): shutil.rmtree(directory)
    directory.mkdir(parents=True)
    for points in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            suffix = '@2x' if scale == 2 else ''
            path = directory / f'icon_{points}x{points}{suffix}.png'
            run('/usr/bin/sips', '-z', points * scale, points * scale, source,
                '--out', path, stdout=subprocess.DEVNULL)
    output = BUILD / 'AppIcon.icns'
    output.unlink(missing_ok=True)
    run('/usr/bin/iconutil', '--convert', 'icns', directory, '--output', output)


def build(args):
    if sys.platform != 'darwin' or os.uname().machine != 'arm64':
        raise SystemExit('Build on an Apple Silicon Mac with Xcode command line tools.')
    native = Path(args.native).resolve()
    if hashlib.sha256(native.read_bytes()).hexdigest() != WX_SHA256:
        raise SystemExit('Native wx binary does not match the pinned 4.11.0 release.')
    deps = Path(args.dependencies).resolve()
    if not (deps / 'httpx').is_dir():
        raise SystemExit('Prepare the locked Python dependencies first; see desktop/README.md.')
    runtime = Path(args.python).resolve().parent.parent
    BUILD.mkdir(parents=True, exist_ok=True)
    DIST.mkdir(parents=True, exist_ok=True)
    if not args.skip_compile:
        run('xcrun', 'swiftc', '-swift-version', '5', '-target', 'arm64-apple-macos14.0', '-O',
            '-module-cache-path', BUILD / 'swift-cache', '-framework', 'SwiftUI', '-framework', 'AppKit',
            '-framework', 'WebKit', '-framework', 'ServiceManagement',
            *sorted((DESKTOP / 'Sources').glob('*.swift')), '-o', BUILD / 'AIChat')
    icon()
    if APP.exists():
        shutil.rmtree(APP)
    contents = APP / 'Contents'
    resources = contents / 'Resources'
    macos = contents / 'MacOS'
    macos.mkdir(parents=True)
    resources.mkdir()
    shutil.copy2(BUILD / 'AIChat', macos / 'AIChat')
    shutil.copy2(BUILD / 'AppIcon.icns', resources / 'AppIcon.icns')
    ignore = shutil.ignore_patterns('__pycache__', '*.pyc', '.DS_Store', '.git', 'data', 'secrets', '.venv', 'build')
    shutil.copytree(runtime, resources / 'runtime', symlinks=True, ignore=ignore)
    shutil.copytree(deps, resources / 'dependencies', symlinks=True, ignore=ignore)
    engine = resources / 'engine'
    engine.mkdir()
    for name in ['wxbot', 'ai', 'panel']:
        shutil.copytree(ROOT / name, engine / name, ignore=ignore)
    for name in ['monitor.py', 'wechat_reply.py', 'LICENSE', 'README.md', 'pyproject.toml', 'uv.lock']:
        shutil.copy2(ROOT / name, engine / name)
    shipped = engine / 'wxbot/shipped'
    shipped.mkdir(exist_ok=True)
    shutil.copy2(ROOT / 'config.toml', shipped / 'config.toml')
    for name in ['examples', 'scripts']:
        shutil.copytree(ROOT / name, shipped / name, ignore=ignore)
    tools = resources / 'tools'
    tools.mkdir()
    shutil.copy2(native, tools / 'wx')
    (tools / 'wx').chmod(0o755)
    shutil.copytree(DESKTOP / 'Assets', resources / 'Design')
    source = resources / 'DesktopSource'
    shutil.copytree(DESKTOP / 'Sources', source / 'Sources')
    shutil.copytree(DESKTOP / 'Assets', source / 'Assets')
    for name in ['build.py', 'DmgArtwork.swift', 'README.md', 'smoke_test.py', 'Preview.swift', 'DESIGN.md']:
        shutil.copy2(DESKTOP / name, source / name)
    licenses = resources / 'Licenses'
    licenses.mkdir()
    shutil.copy2(ROOT / 'LICENSE', licenses / 'wechat-reply-GPL-3.0.txt')
    for name in ['LICENSE', 'THIRD_PARTY_NOTICES.txt', 'native-release.json']:
        shutil.copy2(BUILD / 'cache/package' / name, licenses / f'agent-wechat-{name}')
    if (runtime / 'LICENSE').exists():
        shutil.copy2(runtime / 'LICENSE', licenses / 'Python-LICENSE.txt')
    shutil.copy2(BUILD / 'cache/requirements.txt', licenses / 'python-locked-requirements.txt')
    plist = {
        'CFBundleIdentifier': 'app.emoxw.AIChat', 'CFBundleName': 'AIChat',
        'CFBundleDisplayName': 'AIChat', 'CFBundleExecutable': 'AIChat',
        'CFBundlePackageType': 'APPL', 'CFBundleShortVersionString': VERSION, 'CFBundleVersion': '10',
        'CFBundleIconFile': 'AppIcon.icns', 'LSMinimumSystemVersion': '14.0',
        'LSApplicationCategoryType': 'public.app-category.productivity',
        'NSHighResolutionCapable': True, 'NSPrincipalClass': 'NSApplication',
        'NSAppTransportSecurity': {'NSAllowsLocalNetworking': True},
        'NSHumanReadableCopyright': 'Based on wechat-reply · GPL-3.0-or-later',
    }
    (contents / 'Info.plist').write_bytes(plistlib.dumps(plist))
    run('/usr/bin/codesign', '--force', '--deep', '--sign', '-', APP)
    run('/usr/bin/codesign', '--verify', '--deep', '--strict', APP)
    print(f'Built {APP}', flush=True)


def dmg():
    from ds_store import DSStore
    from mac_alias import Alias
    background = BUILD / 'dmg-background.png'
    run('xcrun', 'swiftc', '-module-cache-path', BUILD / 'swift-cache', DESKTOP / 'DmgArtwork.swift', '-o', BUILD / 'DmgArtwork')
    run(BUILD / 'DmgArtwork', background)
    stage = BUILD / 'dmg-stage'
    if stage.exists(): shutil.rmtree(stage)
    stage.mkdir()
    shutil.copytree(APP, stage / APP.name, symlinks=True)
    (stage / 'Applications').symlink_to('/Applications')
    (stage / '.background').mkdir()
    shutil.copy2(background, stage / '.background/background.png')
    writable = BUILD / 'installer-rw.dmg'
    final = DIST / f'AIChat-{VERSION}-arm64.dmg'
    writable.unlink(missing_ok=True)
    final.unlink(missing_ok=True)
    run('/usr/bin/hdiutil', 'create', '-volname', 'AIChat', '-srcfolder', stage, '-fs', 'HFS+', '-format', 'UDRW', writable)
    result = subprocess.run(['/usr/bin/hdiutil', 'attach', '-readwrite', '-nobrowse', '-noverify', '-plist', str(writable)], capture_output=True, check=True)
    entities = plistlib.loads(result.stdout)['system-entities']
    mount = Path(next(e['mount-point'] for e in entities if 'mount-point' in e))
    try:
        alias = Alias.for_file(str(mount / '.background/background.png')).to_bytes()
        with DSStore.open(str(mount / '.DS_Store'), 'w+') as store:
            store['.']['bwsp'] = {'ShowStatusBar': False, 'ShowToolbar': False, 'ShowSidebar': False,
                'WindowBounds': '{{180, 150}, {740, 480}}', 'ContainerShowSidebar': False}
            store['.']['icvp'] = {'backgroundType': 2, 'backgroundImageAlias': alias,
                'iconSize': 108.0, 'textSize': 13.0, 'gridSpacing': 100.0, 'gridOffsetX': 0.0,
                'gridOffsetY': 0.0, 'labelOnBottom': True, 'arrangeBy': 'none',
                'showItemInfo': False, 'showIconPreview': False, 'viewOptionsVersion': 1}
            store['.']['vSrn'] = ('long', 1)
            store['.']['vstl'] = ('type', b'icnv')
            store[APP.name]['Iloc'] = (205, 242)
            store['Applications']['Iloc'] = (535, 242)
    finally:
        for attempt in range(5):
            result = subprocess.run(['/usr/bin/hdiutil', 'detach', str(mount)], capture_output=True)
            if result.returncode == 0: break
            time.sleep(1)
        else:
            run('/usr/bin/hdiutil', 'detach', '-force', mount)
    run('/usr/bin/hdiutil', 'convert', writable, '-format', 'UDZO', '-imagekey', 'zlib-level=9', '-o', final)
    run('/usr/bin/hdiutil', 'verify', final)
    digest = hashlib.sha256(final.read_bytes()).hexdigest()
    final.with_suffix('.dmg.sha256').write_text(f'{digest}  {final.name}\n')
    print(f'Created {final} ({final.stat().st_size / 1024**2:.1f} MiB)', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--python', default=sys.executable)
    parser.add_argument('--dependencies', default=str(BUILD / 'dependencies'))
    parser.add_argument('--native', default=str(BUILD / 'cache/wx-native'))
    parser.add_argument('--skip-compile', action='store_true')
    parser.add_argument('--dmg', action='store_true')
    parser.add_argument('--dmg-only', action='store_true')
    args = parser.parse_args()
    if not args.dmg_only: build(args)
    if args.dmg or args.dmg_only: dmg()
