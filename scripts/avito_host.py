"""Register Chrome Native Messaging for this Windows user and this extension only."""
import base64
import hashlib
import json
from pathlib import Path
import sys
import winreg

here = Path(__file__).resolve().parent
home = here.parent / "private/avito"
home.mkdir(parents=True, exist_ok=True)
manifest = json.loads((here/"avito_extension/manifest.json").read_text(encoding="utf-8-sig"))
digest = hashlib.sha256(base64.b64decode(manifest["key"])).hexdigest()[:32]
extension = "".join(chr(97+int(c, 16)) for c in digest)
name = "org.localailab.avito"
registry = r"Software\Google\Chrome\NativeMessagingHosts" + "\\" + name
host = home/"host.json"
launcher = home/"run.cmd"
if sys.argv[1:] == ["remove"]:
    if winreg.QueryValue(winreg.HKEY_CURRENT_USER, registry) == str(host):
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, registry)
elif sys.argv[1:] == ["install"]:
    try:
        if winreg.QueryValue(winreg.HKEY_CURRENT_USER, registry) != str(host):
            raise RuntimeError("A different host is already registered")
    except FileNotFoundError:
        pass
    launcher.write_text(f'@echo off\n@chcp 65001 >nul\n"{sys.executable}" -X utf8 -u "{here / "avito_hourly.py"}" native\n', encoding="utf8")
    host.write_text(json.dumps(dict(name=name, description="Local AI Lab Avito", path=str(launcher),
        type="stdio", allowed_origins=["chrome-extension://"+extension+"/"])), encoding="utf8")
    winreg.SetValue(winreg.HKEY_CURRENT_USER, registry, winreg.REG_SZ, str(host))
    print(extension, winreg.QueryValue(winreg.HKEY_CURRENT_USER, registry))
else:
    raise SystemExit("Use install or remove")
