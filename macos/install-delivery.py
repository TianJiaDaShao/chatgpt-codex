"""Register a per-user polling job for new, opted-in bridge exports."""
import os
from pathlib import Path
import plistlib
import subprocess

root = Path.home() / "Library/Application Support/ChatGPT Codex Bridge"
label = "local.chatgpt-codex.delivery"
path = Path.home() / "Library/LaunchAgents" / (label + ".plist")
ego = Path.home() / ".local/bin/ego-browser"
if not ego.is_file() or not (root / "delivery.py").is_file():
    raise SystemExit("Install Ego and the bridge first.")
with path.open("xb") as stream:
    plistlib.dump({
        "Label": label,
        "ProgramArguments": ["/usr/bin/python3", str(root / "delivery.py")],
        "WorkingDirectory": str(root),
        "StartInterval": 30,
        "RunAtLoad": True,
        "EnvironmentVariables": {"PATH": str(ego.parent) + ":/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"},
        "StandardErrorPath": str(root / "delivery.log"),
    }, stream)
subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(path)], check=True)
