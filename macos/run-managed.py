"""Read the runtime key from Keychain and launch the official tunnel client."""
import json
import os
from pathlib import Path
import shlex
import subprocess

root = Path(__file__).resolve().parent
settings = json.loads((root / "deployment.json").read_text())
key = subprocess.check_output([str(root / "keychain-key"), "get"], text=True).strip()
if not key.startswith("sk-"):
    raise SystemExit("Keychain returned an invalid tunnel runtime key.")
binary = str(root / "tunnel-client")
child = shlex.join(["/usr/bin/env", "-u", "CONTROL_PLANE_API_KEY", "/usr/bin/python3",
                    str(root / "service.py"), "--config", str(root / "config.json")])
argv = [binary, "run", "--config", str(root / "tunnel-client.yaml"),
        "--control-plane.tunnel-id", settings["tunnel_id"],
        "--control-plane.api-key", "env:CONTROL_PLANE_API_KEY",
        "--mcp.command", child, "--health.listen-addr", "127.0.0.1:0",
        "--health.url-file", str(root / "health.url")]
if proxy := settings.get("proxy"):
    argv += ["--control-plane.http-proxy", proxy]
env = {k: os.environ[k] for k in ("HOME", "PATH", "TMPDIR", "USER", "LOGNAME") if k in os.environ}
if proxy:
    # A login agent does not inherit the interactive shell's OpenAI network route.
    env.update(HTTPS_PROXY=proxy, HTTP_PROXY=proxy, NO_PROXY="localhost,127.0.0.1,::1",
               https_proxy=proxy, http_proxy=proxy, no_proxy="localhost,127.0.0.1,::1")
env["CONTROL_PLANE_API_KEY"] = key
os.umask(0o077)
os.execve(binary, argv, env)
