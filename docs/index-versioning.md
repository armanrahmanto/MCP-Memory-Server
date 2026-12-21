# Alternative index compatibility

Alternative index records now bind catalogue ID and a SHA-256 fingerprint of indexed scope, claim, category and summary. Legacy numeric-only sources and stale content fingerprints are rejected. Rebuild the private optional index from cursor zero after upgrading or changing catalogue content; incremental ID cursors alone do not capture supersession. Use the authoritative SQLite catalogue while rebuilding. The synthetic store test covers stale hits and revocation; pinned upstream integration remains a separate release gate.
