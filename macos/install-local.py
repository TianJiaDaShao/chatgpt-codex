"""Stage the per-user daemon; register it after the owner has stored the key."""
import argparse
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess

args = argparse.ArgumentParser()
args.add_argument("--client", required=True, type=Path)
args.add_argument("--tunnel-id", required=True)
args.add_argument("--proxy")
options = args.parse_args()
if not re.fullmatch(r"tunnel_[0-9a-f]+", options.tunnel_id):
    args.error("Expected a valid tunnel ID.")
os.umask(0o077)
source = Path(__file__).resolve().parent.parent
root = Path.home() / "Library/Application Support/ChatGPT Codex Bridge"
label = "local.chatgpt-codex.bridge"
agents = Path.home() / "Library/LaunchAgents"
plist = agents / f"{label}.plist"
if root.exists() or plist.exists():
    args.error("A local deployment already exists. Preserve its state and review it before updating.")
subprocess.run(["/usr/bin/codesign", "--verify", "--strict", str(options.client)], check=True)
root.mkdir(mode=0o700, parents=True)
for name in ("scheduler.py", "service.py", "protocol.py", "delivery.py", "deliver.js"):
    shutil.copy2(source / name, root / name)
for name in ("run-managed.py", "set-runtime-key.zsh"):
    shutil.copy2(source / "macos" / name, root / name)
shutil.copy2(options.client, root / "tunnel-client")
subprocess.run(["/usr/bin/xcrun", "swiftc", "-o", str(root / "keychain-key"),
                str(source / "macos/keychain.swift")], check=True)
subprocess.run(["/usr/bin/codesign", "--verify", "--strict", str(root / "tunnel-client")], check=True)
(root / "deployment.json").write_text(json.dumps({"tunnel_id": options.tunnel_id,
                                                  "proxy": options.proxy}, indent=2) + "\n")
(root / "config.json").write_text(json.dumps({"state_dir": str(root / "state")}) + "\n")
(root / "tunnel-client.yaml").write_text("config_version: 1\n")
agents.mkdir(mode=0o700, parents=True, exist_ok=True)
with plist.open("xb") as stream:
    plistlib.dump({
        "Label": label,
        "ProgramArguments": ["/usr/bin/python3", str(root / "run-managed.py")],
        "WorkingDirectory": str(root),
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 15,
        "StandardOutPath": str(root / "run.log"),
        "StandardErrorPath": str(root / "run.log"),
        "EnvironmentVariables": {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"},
    }, stream)
subprocess.run(["/usr/bin/plutil", "-lint", str(plist)], check=True)
print(root)
print(plist)
