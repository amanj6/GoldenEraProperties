# R2: approval and recovery safety

- Every approved export is stamped with the renderer version and SHA-256 hashes. Ready posts made before the footer existed are held as "Needs a fresh check"; nothing is silently redrawn.
- Downloads, slides, ZIPs, videos, Save to Downloads and Mark as posted all refuse a stale, missing or incomplete export.
- Backups carry a manifest. Restore checks it in a staging folder, refuses incomplete archives unless `--accept-missing` is given, and never overwrites a same-name photo.
- Copies are clean (no old approvals or reply words). Reply words are matched only to a single Ready or Posted post.
- Layouts with a point limit hold the post instead of silently dropping a point.
- Tests: `tests/test_r2.py`. Evidence script: `scripts/r2_evidence.py`.
