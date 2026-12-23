# Seclusa F-Droid Repo

Static F-Droid repository for **Seclusa Notes** (`dev.seclusa.notes`) and **Seclusa Calendar** (`dev.seclusa.calendar`), hosted on GitHub Pages at:

- `https://ambr3.github.io/fdroid/repo`

## Updating the repo after building new APKs

1. Build new release APKs in `apps/notes/android/` and/or `apps/calendar/android/`.
2. Run:
   ```bash
   ./tools/update-repo.sh
   ```
   This copies the latest release APKs into `repo/` and rebuilds the signed `repo/index-v1.jar`, `repo/index-v2.json`, and `repo/entry.jar`.
3. Update the version labels and APK links in `index.html` if versions changed.

## Signing key (important)

- `keystore.p12` and `config.yml` are **gitignored** so the repo signing key and password are never pushed to GitHub.
- Back up `keystore.p12` and `config.yml` safely. If the repo signing key changes, existing F-Droid users will have to remove and re-add the repo.

## Publishing to GitHub Pages

Upload this folder (`apps/Fdroid/`) to a GitHub repo named `fdroid` under `ambr3` and enable GitHub Pages from the repo root.
