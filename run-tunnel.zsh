#!/bin/zsh -f
set -eu
umask 077
if [[ $# -lt 3 || $# -gt 4 ]]; then
  print -u2 'usage: run-tunnel.zsh <tunnel-client> <private-tunnel-id> <config.json> [control-plane-proxy]'
  exit 2
fi
client="${1:A}"
tunnel="$2"
config="${3:A}"
bridge="${0:A:h}/service.py"
if [[ ! -x "$client" || ! -r "$config" || "$tunnel" != tunnel_* ]]; then
  print -u2 'Expected an executable official tunnel-client, tunnel ID, and readable config.'
  exit 2
fi
unset CONTROL_PLANE_API_KEY
read -rs 'CONTROL_PLANE_API_KEY?受限隧道密钥（隐藏输入）: '
print
[[ -n "$CONTROL_PLANE_API_KEY" ]] || exit 1
export CONTROL_PLANE_API_KEY
local_config=$(mktemp "${TMPDIR:-/tmp}/chatgpt-codex-tunnel.XXXXXX")
trap 'rm -f -- "$local_config"' EXIT
print 'config_version: 1' > "$local_config"
proxy=()
[[ $# -ne 4 ]] || proxy+=(--control-plane.http-proxy "$4")
"$client" run --config "$local_config" --control-plane.tunnel-id "$tunnel" \
  --control-plane.api-key env:CONTROL_PLANE_API_KEY \
  --mcp.command "/usr/bin/env -u CONTROL_PLANE_API_KEY /usr/bin/python3 ${(q)bridge} --config ${(q)config}" \
  --health.listen-addr 127.0.0.1:0 --health.url-file "${config:h}/health.url" "${proxy[@]}"
