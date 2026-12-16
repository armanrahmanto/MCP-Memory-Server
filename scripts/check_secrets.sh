#!/usr/bin/env bash
set -euo pipefail
command -v gitleaks >/dev/null || { echo "Install Gitleaks before committing."; exit 1; }
# Scan the staged snapshot, not untracked private files.
gitleaks git --pre-commit --staged --redact --no-banner
