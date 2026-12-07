# TODO

## Completed

- [x] Create composite GitHub Action to install and run `worai --profile <name> graph sync run`.
- [x] Implement wrapper script for `--config`, `--profile`, and optional `--debug`.
- [x] Add local tests for command construction and input validation.
- [x] Add installer tests for Python preflight and pinned version install command.
- [x] Add user-facing docs and technical spec.
- [x] Add project index.
- [x] Add release/pinning guidance and marketplace readiness checklist docs.
- [x] Bump default pinned `worai_version` to `6.9.4`, align action examples to `@v6`, and add `VERSIONING.md` policy.
- [x] Refresh `worai.toml` docs examples with anonymized multi-profile Google Sheets config (`acme`).
- [x] Add optional Python Playwright installer with Chromium browser defaults and dedicated tests.
- [x] Add optional built-in cache for pip and Playwright binaries with auto-derived cache key suffix fallback.
- [x] Bump default pinned `worai_version` to `6.9.6` and sync tests/docs/specs references.
- [x] Bump default pinned `worai_version` to `6.9.7` and sync tests/docs/specs references.
- [x] Bump default pinned `worai_version` to `6.11.0` and sync tests/docs/specs references.
- [x] Bump default pinned `worai_version` to `6.11.1` and sync tests/docs/specs references.
- [x] Bump default pinned `worai_version` to `6.12.1` and sync tests/docs/specs references.
- [x] Bump default pinned `worai_version` to `6.12.11` and sync tests/docs/specs references.
- [x] Bump default pinned `worai_version` to `6.12.12` and sync tests/docs/specs references.
- [x] Bump default pinned `worai_version` to `6.13.1` and sync tests/docs/specs references.
- [x] Bump default pinned `worai_version` to `6.14.0` and sync tests/docs/specs references.
- [x] Bump default pinned `worai_version` to `6.16.0` and sync tests/docs/specs references.
- [x] Bump default pinned `worai_version` to `6.16.1` and sync tests/docs/specs references.
- [x] Bump default pinned `worai_version` to `6.16.2` and sync tests/docs/specs references.
- [x] Bump default pinned `playwright_version` to `1.58.0` and sync tests/docs/specs references.
- [x] Update GitHub Actions dependencies to `actions/cache` `v5.0.3` and `actions/checkout` `v6.0.2`.
- [x] Clarify `sheets_service_account` documentation in README/docs/specs (accepted formats and failure cases).
- [x] Clarify `sheets_service_account` vs `oauth.service_account` naming compatibility in docs/specs for `worai` `6.9.4`.
- [x] Switch docs/examples to use `oauth.service_account` naming for Google Sheets credentials.
- [x] Add optional `log_level` input that maps to `WORAI_LOG_LEVEL` and sync tests/docs/specs.
- [x] Add optional post-sync graph KPI export, calculation, and WordLift API upload.
- [x] Add `wordlift_accounts`: GitHub OIDC token exchange for short-lived WordLift keys with secret fallback (KEY-07, `v6.12.0`).
- [x] Add `wordlift_account_id` / `wordlift_api_key_env`: one-account form of the key exchange (`v6.13.0`).
- [x] Let the release workflow hold the major alias for `[hold-major]` pilot releases.

## Future

- [ ] Promote `v6` to `v6.13.x` after the one-repo OIDC pilot (KEY-07), then migrate the other repos (KEY-10).

- [x] Add automated release workflow for version tags and major/minor alias tag force updates.
- [ ] Add a dedicated preflight workflow that validates Marketplace checklist fields before tagging.
