# Development workflow

- **One folder.** All work happens in `~/GoldenEraProperties`. No extra sibling copies, worktrees or nested repositories without the owner's approval.
- **Branches, not folders.** Start each piece of work on an ordinary Git branch in this folder. Uncommitted work in one app is carried across a branch switch, so commit or set it aside before mixing apps.
- **Commit only what you mean.** Stage paths explicitly (for example `automatic-poster-generator/...`). Never "stage all".
- **Private material stays in `.local/`.** Backups, review packages, generated samples and temporary test data go under `.local/` (ignored by Git, also listed in `.git/info/exclude`).
- **Tests never touch real data.** The poster app reads `GEP_DATA_DIR`, `GEP_MY_PHOTOS_DIR`, `GEP_SECRETS_DIR` and `GEP_BASE_DIR`; point them (and `HOME`) at a folder under `.local/tmp/` and bind to `GEP_HOST=127.0.0.1`.
- **Leave other apps alone** unless the task is about them.
- **Keep it simple and portable**, so the apps keep working on the Windows laptop and stay hostable later.
