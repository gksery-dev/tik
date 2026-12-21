# -*- mode: python ; coding: utf-8 -*-
import sys
from pathlib import Path
sys.path.insert(0, str(Path(SPECPATH)))
from version import VERSION
name = "OtoTiklayici_v" + VERSION
a = Analysis(['oto_tiklayici.py'], pathex=[SPECPATH], binaries=[], datas=[], hiddenimports=[], hookspath=[], hooksconfig={}, runtime_hooks=[], excludes=[], noarchive=False)
pyz = PYZ(a.pure)
if sys.platform == 'darwin':
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=name, console=False)
    coll = COLLECT(exe, a.binaries, a.datas, name=name)
    app = BUNDLE(coll, name=name + '.app', bundle_identifier='com.ototiklayici.app')
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name=name, console=False)
