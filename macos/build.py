#!/usr/bin/env python3
"""Package the existing local receipt project as a macOS WebKit app."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile
import unicodedata
from datetime import datetime


def runtime_settings(project, python):
    project = project.expanduser().resolve()
    # Do not resolve the venv executable symlink: Python needs its venv path.
    python = python.expanduser().absolute()
    if not (project / 'config.yaml').is_file():
        raise ValueError('Create the local config.yaml before building the app.')
    if not python.is_file() or not os.access(python, os.X_OK):
        raise ValueError('Python runtime is not executable.')
    return {'ProjectRoot': str(project), 'PythonPath': str(python),
            'RootID': hashlib.sha256(json.dumps(unicodedata.normalize('NFC', str(project)), sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
            'RootIDDecomposed': hashlib.sha256(json.dumps(unicodedata.normalize('NFD', str(project)), sort_keys=True, ensure_ascii=False).encode()).hexdigest()}


def main():
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-root', type=Path, default=here.parent)
    parser.add_argument('--python', type=Path, default=Path(os.environ.get('RECEIPT_MATCHER_HOME', str(Path.home()/'.receipt-calendar-matcher')))/'venv/bin/python')
    parser.add_argument('--install', action='store_true', help='Install into the current user Applications folder')
    args = parser.parse_args()
    settings = runtime_settings(args.project_root, args.python)
    project = Path(settings['ProjectRoot'])
    output = project/'work/macos'; output.mkdir(parents=True, exist_ok=True)
    bundle = output/'Receipt Dashboard.app'
    contents = bundle/'Contents'
    (contents/'MacOS').mkdir(parents=True, exist_ok=True)
    (contents/'Resources').mkdir(exist_ok=True)
    info = {'CFBundleName': 'Receipt Dashboard', 'CFBundleDisplayName': '영수증 대시보드',
            'CFBundleIdentifier': 'local.receipt-dashboard.desktop', 'CFBundleVersion': '1',
            'CFBundleShortVersionString': '1.0.0', 'CFBundleExecutable': 'ReceiptDashboard',
            'CFBundlePackageType': 'APPL', 'LSMinimumSystemVersion': '12.0',
            'NSHighResolutionCapable': True, 'NSAppTransportSecurity': {'NSAllowsLocalNetworking': True},
            'NSCalendarsUsageDescription': '영수증 날짜와 출장 일정을 비교하기 위해 달력을 읽습니다.',
            'NSCalendarsFullAccessUsageDescription': '영수증 날짜와 출장 일정을 비교하기 위해 달력을 읽습니다.',
            'CFBundleIconFile': 'Receipt'}
    (contents/'Info.plist').write_bytes(plistlib.dumps(info))
    converter = shutil.which('soffice')
    if converter:
        settings['PDFConverter'] = converter
    shutil.copy2(here/'invoice_pdf.py', contents/'Resources/invoice_pdf.py')
    (contents/'Resources/Runtime.plist').write_bytes(plistlib.dumps(settings))
    with tempfile.TemporaryDirectory(prefix='receipt-macos-') as scratch:
        scratch = Path(scratch)
        subprocess.run(['swiftc', str(here/'ReceiptDashboard.swift'), '-o', str(contents/'MacOS/ReceiptDashboard'), '-framework', 'AppKit', '-framework', 'WebKit', '-module-cache-path', str(scratch/'cache')], check=True)
        subprocess.run(['swiftc', str(here/'Icon.swift'), '-o', str(scratch/'icon'), '-framework', 'AppKit', '-module-cache-path', str(scratch/'cache')], check=True)
        subprocess.run([str(scratch/'icon'), str(scratch/'Receipt.iconset')], check=True)
        subprocess.run(['iconutil', '-c', 'icns', str(scratch/'Receipt.iconset'), '-o', str(contents/'Resources/Receipt.icns')], check=True)
    subprocess.run(['codesign', '--force', '--sign', '-', str(bundle)], check=True)
    subprocess.run(['codesign', '--verify', '--strict', str(bundle)], check=True)
    if args.install:
        target = Path.home()/'Applications'/bundle.name
        target.parent.mkdir(exist_ok=True)
        if target.exists():
            backup = output/('previous-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'.app')
            shutil.move(str(target), str(backup))
        shutil.copytree(bundle, target)
        print('Installed:', target)
    archive = output/'ReceiptDashboard-macOS.zip'
    subprocess.run(['ditto', '-c', '-k', '--sequesterRsrc', '--keepParent', str(bundle), str(archive)], check=True)
    print('Bundle:', bundle)
    print('Local install archive:', archive)
    print('This bundle uses this Mac’s existing project and Python runtime; no financial data is bundled.')

if __name__ == '__main__':
    main()
