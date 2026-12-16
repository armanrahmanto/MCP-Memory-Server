#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
[[ $(id -u) == 0 ]] || { echo "Run as root"; exit 1; }
[[ $# == 1 && $1 =~ ^[0-9a-f]{40}$ ]] || { echo "Supply reviewed commit SHA"; exit 1; }
rev=$1
app=/opt/mcp-memory
unit=/etc/systemd/system/mcp-memory.service
state=/var/lib/mcp-memory
for cmd in git python3 systemctl systemd-analyze useradd runuser ss curl; do
    command -v "$cmd" >/dev/null
done
if [[ -e "$app" || -L "$app" || -e "$unit" || -L "$unit" || -e "$state" || -L "$state" ]]; then
    echo "Existing installation or data; refusing replacement"; exit 1
fi
if getent passwd mcpmemory >/dev/null || getent group mcpmemory >/dev/null; then
    echo "Existing service identity; manual review required"; exit 1
fi
listeners=$(ss -H -ltn 'sport = :8769')
if [[ -n "$listeners" ]]; then
    echo "Port 8769 occupied"; exit 1
fi
stage=$(mktemp -d /opt/.mcp-memory-install.XXXXXXXX)
published=0
cleanup() {
    rc=$?
    if (( rc != 0 && published )); then
        systemctl stop mcp-memory.service || true
        systemctl disable mcp-memory.service || true
        echo "Activation failed. Installed files and data preserved for review." >&2
    fi
    if [[ -d "$stage" ]]; then rm -rf -- "$stage"; fi
}
trap cleanup EXIT
git clone --no-checkout https://github.com/armanrahmanto/MCP-Memory-Server.git "$stage"
git -C "$stage" checkout --detach "$rev"
[[ $(git -C "$stage" rev-parse HEAD) == "$rev" ]]
# Build the venv at its final location to avoid non-portable interpreter paths.
mv -T --no-clobber -- "$stage" "$app"
[[ ! -d "$stage" ]] || { echo "Installation path appeared concurrently"; exit 1; }
published=1
python3 -m venv "$app/.venv"
"$app/.venv/bin/python" -m pip install --disable-pip-version-check -r "$app/requirements-mcp.txt"
"$app/.venv/bin/python" -m pip check
(cd "$app" && .venv/bin/python -m unittest discover -s tests -q)
useradd --system --user-group --home-dir "$state" --no-create-home --shell /usr/sbin/nologin mcpmemory
chown -R root:root "$app"
chmod 0755 "$app"
chmod -R a+rX,go-w "$app"
chmod 0700 "$app/.git"
install -m 0644 "$app/deploy/mcp-memory.service" "$unit"
systemd-analyze verify "$unit"
systemctl daemon-reload
systemctl start mcp-memory.service
for i in $(seq 1 20); do
    if [[ $(curl -s --max-time 2 -o /dev/null -w '%{http_code}' -X POST http://127.0.0.1:8769/mcp || true) == 401 ]]; then
        systemctl enable mcp-memory.service
        echo "Memory service active; unauthenticated request denied."
        exit 0
    fi
    sleep 1
done
echo "Health check failed" >&2
exit 1
