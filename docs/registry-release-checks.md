# Registry release checks

## After publishing

- Check the publish workflow, then inspect the exact published version in
  `https://api.comfy.org/nodes/comfyui-stylebook/versions?include_status_reason=true`.
  A green workflow alone does not prove Manager can offer the release.
- Confirm the version is Active. Pending is not a completed review;
  `NodeVersionStatusFlagged` needs investigation. Inspect `status_reason`
  rather than inferring a cause from the status alone.
- For a repeated finding, compare its file, issue type, and matched code with
  previously cleared releases. When authorized, request maintainer review,
  updating the existing review request when appropriate.
- Verify Manager offers the expected Registry version. A nightly Git install
  uses commit-based update checks instead of a numbered Registry installation.

## Known scanner false positives

The October 22, 2026 investigation found Stylebook 0.18.0 flagged on:

- LiteGraph `.connect()` calls in graph recreation and its documentation.
- JavaScript `.bind()` calls selecting a gallery renderer and preserving `this`.
- `os.environ.get()` reads for local configuration.

These matches were identical to findings cleared on 0.17.1, whose public
reason recorded `policy-v0.6: reviewed-safe`. The identified calls did not
perform the network operations or environment writes suggested by the labels.
Do not rename legitimate APIs, remove features, or disable scanning merely to
silence these signatures. Fix actual unsafe behavior if found; otherwise seek
review. Previous clearance does not guarantee the next release avoids a flag.

0.21.0 went Active on review (`policy-v0.10: reviewed-safe`) while 0.18.0
through 0.20.1 stayed Flagged. 0.21.1 removes the recreate code and its
`.connect()` calls: Manager fixed its own "Fix node (recreate)" upstream
(Comfy-Org/ComfyUI-Manager#3126), so the pack's replacement was no longer
needed. 0.21.1 was still Flagged (2026-12-17) on the other three 0.21.0
findings, unchanged by file, line and code: the `.comfyignore:25` comment,
`.bind(this)`, and `os.environ.get`. So removing the recreate did not by
itself clear the scan. A follow-up on the review request withdrew 0.18.0
through 0.20.1 and the older SceneWeaver versions, leaving 0.21.1 as the
only version to review.

0.22.0 was Flagged the same way (2026-12-22): the same three findings, all of
severity info, with only the `.bind(this)` line number moved. 0.23.0 reworded
the `.comfyignore` comment, which quoted a scanned pattern for no reason, and
was Flagged on the other two alone: `os.environ.get` in `data/user_data.py` and
`.bind(this)` in `js/stylebook_gallery.js`. Both are ordinary code and stay, so
expect every release to need a review. 0.23.1 was Flagged on the same two
(2026-12-23). After each publish, comment on the review request: name the new
version and its version ID, and withdraw the one before it. The last comment
there says which version is waiting.
Every version that became Active had been flagged first and was cleared by a
reviewer.

Review request: https://github.com/Comfy-Org/registry-backend/issues/296

Since 0.20.1 the package leaves out `ARCHITECTURE.md` and this file (see
`.comfyignore`). Their prose quoted the matched patterns and accounted for
half of 0.19.0's findings. That is packaging hygiene, not evasion: neither
file is read by an install, and the README links `ARCHITECTURE.md` by URL.
The code findings remain and still need review.

## Manager metadata is a separate path

Manager's stars and Last Update come from its GitHub statistics database, not
the Registry publish timestamp. The scanner discovers repositories through
`custom-node-list.json`; catalog-backed Registry rows retain the GitHub
reference used to look up those statistics.

Catalog registration: https://github.com/Comfy-Org/ComfyUI-Manager/pull/3403

The investigation also found Registry-only rows missing the UI's
`update-state` field. An existing fix addresses that general defect:
https://github.com/Comfy-Org/ComfyUI-Manager/pull/3261

Check those upstream records for current outcomes. Catalog merge and database
refresh do not clear Registry security flags, and missing metadata alone does
not prove a release or Git update failed.
