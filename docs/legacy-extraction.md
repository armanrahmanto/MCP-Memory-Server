# Manual legacy extraction (MV5)

For an explicitly authorized, disposable restored database only. No service
restart, production DB copy, credential changes or automatic job is implied.
Use the existing validated snapshot/restore and offline validity migration
(`extensions.memory_validity.prepare`) to create a new database in a private
service-user-owned directory (0700, database 0600). Do not use production paths
for the development or acceptance run. The historical validator remains off.

1. Select a known policy/decision claim key from project context first; do not
   guess priorities from keywords. Run as the service user:
   `python -m extensions.memory_admin --state /path/to/disposable-state legacy-page synthetic --claim-key policy --limit 2`.
   Without a key, the page walks the project by sequence up to the original
   migration high-water. Use `--after` from the preceding `next_after`.
   Save the project, key, high-water and cursor in the private task checkpoint
   only after recording a reviewed batch or explicitly deferring entries.
   At end, stop; do not loop continuously. Deferred items can be revisited using
   a fresh page from the start of that key. Existing extraction receipts are
   visible so a resumed pass does not need to redo completed work.
2. Inspect the actual source and independent evidence. Preserve ambiguity:
   "tidak lagi", "diganti", "pindah ke", "batal", and "sekarang pakai" are
   evidence to interpret, not rules that prove a change. Quoted/hypothetical
   statements are notes or remain deferred. Use explicit effective dates only
   when grounded; never assign ingestion time as effective time. Unverified
   observations stay unverified even if accurately extracted. A truncated
   preview requires independent inspection of the full private source before
   submitting a manifest. Retrieve exactly one complete legacy row using
   `python -m extensions.memory_admin --state /path/to/disposable-state legacy-page synthetic --seq 1`.
   Use no other pagination selectors with `--seq`. It is read-only, checks the
   project and original high-water, and returns the same revision as the preview.
   The full private source may be large; do not publish its output. A prior supersession boundary requires the dated
   successor first and a closed older interval; unresolved history stays unknown.
3. Write a private 0600 JSON manifest; synthetic example (replace revision with
   the exact digest returned by the page):

   ```json
   {
     "project": "synthetic",
     "reviewer": "operator",
     "reference": "synthetic independent source review",
     "items": [
       {
         "seq": 1,
         "revision": "page-returned-revision",
         "decision": "extracted",
         "claims": [
           {
             "subject": "server",
             "predicate": "setting_value",
             "object": "A",
             "polarity": false
           }
         ]
       }
     ]
   }
   ```

   Use `decision: note` with `claims: []` for independently reviewed unsupported
   content; this is not an observation-review acceptance. Omit uncertain items.
   Apply at most four items:
   `python -m extensions.memory_admin --state /path/to/disposable-state legacy-extract --manifest /path/to/private-manifest.json --confirm-reviewed`.
   Exact retries return unchanged; different receipts, stale source/review,
   rejected evidence, new post-high-water evidence or invalid intervals fail
   the entire batch. Exact retry also verifies the stored claims and original source
   digest; a later legitimate review or structured interval closure does not
   invalidate the original receipt. No existing evidence or review is replaced.
4. Review candidate conflicts using existing guardian operations or trusted
   offline review/supersession, not extraction. Never turn an AI summary into
   authoritative history. If a current fact becomes temporally unknown because
   one verified legacy version is still unstructured, leave that marker until
   evidence resolves it. A receipt marks representation work only; the existing
   ReviewQueue/pending_count still measures eligible observation-review debt.
   Explicit history retrieval distinguishes extraction provenance in the
   `representation` field for ledger-verified legacy evidence. Extraction time
   is not original recording or effective time, and never upgrades validation.
5. Verify the existing offline integrity audit (including original source and
   claim digests) and snapshot/recovery test before
   considering any release. Keep counts and manifests private. Stop after the
   chosen budget; production migration, guardian scheduling and any real
   review of production data require separate approval.
