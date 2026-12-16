#!/usr/bin/env bash
set -euo pipefail
[[ $(id -u) == 0 ]] || { echo "Run as root"; exit 1; }
[[ -f /etc/systemd/system/mcp-memory.service ]] || { echo "Memory service not installed"; exit 1; }
systemctl stop mcp-memory.service
systemctl disable mcp-memory.service
if systemctl is-active --quiet mcp-memory.service; then
    echo "Service still active" >&2
    exit 1
fi
echo "Memory service disabled. Application, credentials and database preserved."
echo "Legacy MCP service was not modified."
