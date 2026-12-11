#!/usr/bin/env python3
"""Minimal MCP stdio transport using Python's standard library."""

from datetime import datetime, timezone
import json
import sys

VERSIONS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
MAX_BODY = 65536

def parse(raw):
    try:
        return json.loads(raw)
    except (UnicodeError, ValueError):
        return None


class Probe:
    def __init__(self, audit, transport):
        self.audit = audit
        self.transport = transport

    def record(self, method, **fields):
        if self.audit:
            event = {
                "time": datetime.now(timezone.utc).isoformat(),
                "transport": self.transport,
                "method": method,
                **fields,
            }
            with self.audit.open("a", encoding="utf-8") as output:
                output.write(json.dumps(event) + "\n")

    def receive(self, request):
        def error(code, message):
            return {"jsonrpc": "2.0", "id": request_id,
                    "error": {"code": code, "message": message}}

        request_id = request.get("id") if isinstance(request, dict) else None
        if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
            return error(-32600, "Invalid request")
        method = request.get("method")
        if not isinstance(method, str):
            return error(-32600, "Invalid request")
        params = request.get("params", {})
        if not isinstance(params, dict):
            return error(-32602, "Invalid params") if "id" in request else None
        if "id" not in request:
            if method == "notifications/initialized":
                self.record(method)
            return None

        if method == "initialize":
            client_version = params.get("protocolVersion")
            if not isinstance(client_version, str):
                return error(-32602, "Expected protocolVersion string")
            self.record(method, client=params.get("clientInfo", {}))
            result = {
                "protocolVersion": client_version if client_version in VERSIONS else "2025-11-25",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "local-codex-dispatch", "version": "0.1.0"},
            }
        elif method == "ping":
            result = {}
        else:
            return error(-32601, "Method not found")
        return {"jsonrpc": "2.0", "id": request_id, "result": result}


def serve_stdio(probe):
    for line in sys.stdin.buffer:
        response = probe.receive(parse(line) if len(line) <= MAX_BODY else None)
        if response is not None:
            print(json.dumps(response, ensure_ascii=False), flush=True)
