#!/usr/bin/env python3
"""Build and sign F-Droid index-v1.jar, index-v2.json, and entry.jar.

Uses workspace Android SDK tools (aapt2 + apksigner) and Python stdlib + PyYAML + Pillow.
No external network calls.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

import yaml
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
REPO_DIR = ROOT / "repo"
META_DIR = ROOT / "metadata"
CONFIG_FILE = ROOT / "config.yml"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def find_build_tool(sdk_path: str, name: str) -> str:
    bt_dir = Path(sdk_path) / "build-tools"
    if bt_dir.is_dir():
        versions = sorted(bt_dir.iterdir(), reverse=True)
        for v in versions:
            candidate = v / name
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
    found = shutil.which(name)
    if found:
        return found
    raise FileNotFoundError(f"Could not find Android build tool: {name}")


def inspect_apk(apk_path: Path, aapt2: str, apksigner: str) -> dict[str, Any]:
    badging = subprocess.check_output(
        [aapt2, "dump", "badging", str(apk_path)],
        text=True,
        stderr=subprocess.DEVNULL,
    )

    pkg_match = re.search(
        r"package:\s+name='([^']+)'\s+versionCode='(\d+)'\s+versionName='([^']*)'",
        badging,
    )
    if not pkg_match:
        raise RuntimeError(f"Failed to parse package info from {apk_path.name}")

    pkg_name, ver_code_str, ver_name = pkg_match.groups()
    ver_code = int(ver_code_str)

    min_sdk_m = re.search(r"minSdkVersion:'(\d+)'", badging)
    target_sdk_m = re.search(r"targetSdkVersion:'(\d+)'", badging)
    min_sdk = int(min_sdk_m.group(1)) if min_sdk_m else 21
    target_sdk = int(target_sdk_m.group(1)) if target_sdk_m else min_sdk

    perms = re.findall(r"uses-permission:\s+name='([^']+)'", badging)
    features = re.findall(r"uses-feature:\s+name='([^']+)'", badging)

    certs = subprocess.check_output(
        [apksigner, "verify", "--print-certs", str(apk_path)],
        text=True,
        stderr=subprocess.STDOUT,
    )
    sha256_m = re.search(r"Signer #1 certificate SHA-256 digest:\s*([0-9a-fA-F]+)", certs)
    md5_m = re.search(r"Signer #1 certificate MD5 digest:\s*([0-9a-fA-F]+)", certs)
    if not sha256_m:
        raise RuntimeError(f"Failed to read signer SHA-256 for {apk_path.name}")

    signer_sha256 = sha256_m.group(1).lower()
    signer_md5 = md5_m.group(1).lower() if md5_m else signer_sha256[:32]

    stat = apk_path.stat()
    added_ms = int(stat.st_mtime * 1000)

    return {
        "apkName": apk_path.name,
        "packageName": pkg_name,
        "versionCode": ver_code,
        "versionName": ver_name,
        "minSdkVersion": min_sdk,
        "targetSdkVersion": target_sdk,
        "permissions": perms,
        "features": features,
        "signer": signer_sha256,
        "sig": signer_md5,
        "hash": sha256_file(apk_path),
        "size": stat.st_size,
        "added": added_ms,
    }


def sign_jar(jar_path: Path, cfg: dict[str, Any], apksigner: str) -> None:
    env = os.environ.copy()
    env["FDROID_KEY_STORE_PASS"] = str(cfg["keystorepass"])
    env["FDROID_KEY_PASS"] = str(cfg.get("keypass", cfg["keystorepass"]))

    ks_path = Path(cfg["keystore"])
    if not ks_path.is_absolute():
        ks_path = ROOT / ks_path

    subprocess.run(
        [
            apksigner,
            "sign",
            "--min-sdk-version",
            "23",
            "--max-sdk-version",
            "24",
            "--v1-signing-enabled",
            "true",
            "--v2-signing-enabled",
            "false",
            "--v3-signing-enabled",
            "false",
            "--v4-signing-enabled",
            "false",
            "--ks",
            str(ks_path),
            "--ks-pass",
            "env:FDROID_KEY_STORE_PASS",
            "--ks-key-alias",
            str(cfg["repo_keyalias"]),
            "--key-pass",
            "env:FDROID_KEY_PASS",
            str(jar_path),
        ],
        env=env,
        check=True,
    )
    subprocess.run(
        [
            apksigner,
            "verify",
            "--min-sdk-version",
            "23",
            "--max-sdk-version",
            "24",
            str(jar_path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
    )


def pack_and_sign_json(json_name: str, payload: dict[str, Any], jar_path: Path, cfg: dict[str, Any], apksigner: str) -> None:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    with tempfile.NamedTemporaryFile(suffix=".jar", dir=REPO_DIR, delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zi = zipfile.ZipInfo(json_name, date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(zi, raw)
        sign_jar(tmp_path, cfg, apksigner)
        tmp_path.replace(jar_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def prepare_icon(src: Path, dest_name: str) -> tuple[str, int]:
    icons_dir = REPO_DIR / "icons"
    icons_640_dir = REPO_DIR / "icons-640"
    icons_dir.mkdir(parents=True, exist_ok=True)
    icons_640_dir.mkdir(parents=True, exist_ok=True)

    dst_main = icons_dir / dest_name
    dst_640 = icons_640_dir / dest_name

    with Image.open(src) as im:
        im = im.convert("RGBA")
        im.resize((192, 192), Image.Resampling.LANCZOS).save(dst_main, "PNG")
        im.resize((512, 512), Image.Resampling.LANCZOS).save(dst_640, "PNG")

    return sha256_file(dst_640), dst_640.stat().st_size


def main() -> int:
    if not CONFIG_FILE.is_file():
        print(f"Missing {CONFIG_FILE}. Copy config.yml.example to config.yml first.", file=sys.stderr)
        return 1

    cfg = yaml.safe_load(CONFIG_FILE.read_text(encoding="utf-8"))
    sdk_path = cfg.get("sdk_path", "/home/ambr3/ambr3-dev/tools/android-sdk")
    aapt2 = find_build_tool(sdk_path, "aapt2")
    apksigner = find_build_tool(sdk_path, "apksigner")

    apk_files = sorted(REPO_DIR.glob("*.apk"))
    if not apk_files:
        print(f"No .apk files found in {REPO_DIR}", file=sys.stderr)
        return 1

    now_ms = int(time.time() * 1000)

    # Repo icon
    repo_icon_src = ROOT / cfg.get("repo_icon", "repo-icon.png")
    repo_icon_v2: dict[str, Any] = {}
    if repo_icon_src.is_file():
        icon_sha, icon_size = prepare_icon(repo_icon_src, "repo-icon.png")
        repo_icon_v2 = {
            "en-US": {
                "name": "/icons-640/repo-icon.png",
                "sha256": icon_sha,
                "size": icon_size,
            }
        }

    by_pkg: dict[str, list[dict[str, Any]]] = {}
    for apk_file in apk_files:
        info = inspect_apk(apk_file, aapt2, apksigner)
        by_pkg.setdefault(info["packageName"], []).append(info)

    apps_v1: list[dict[str, Any]] = []
    packages_v1: dict[str, list[dict[str, Any]]] = {}
    packages_v2: dict[str, dict[str, Any]] = {}
    categories_v2: dict[str, dict[str, Any]] = {}

    for pkg_name, apks in sorted(by_pkg.items()):
        apks.sort(key=lambda a: a["versionCode"], reverse=True)
        latest = apks[0]

        meta_file = META_DIR / f"{pkg_name}.yml"
        meta = yaml.safe_load(meta_file.read_text(encoding="utf-8")) if meta_file.is_file() else {}

        name = meta.get("Name") or meta.get("AutoName") or pkg_name
        summary = meta.get("Summary", "")
        description = meta.get("Description", "")
        license_id = meta.get("License", "GPL-3.0-only")
        cats = meta.get("Categories") or ["Utility"]
        for c in cats:
            categories_v2[c] = {"name": {"en-US": c}}

        icon_src = META_DIR / pkg_name / "en-US" / "icon.png"
        icon_name = f"{pkg_name}.{latest['versionCode']}.png"
        icon_entry_v2: dict[str, Any] = {}
        if icon_src.is_file():
            i_sha, i_size = prepare_icon(icon_src, icon_name)
            icon_entry_v2 = {
                "en-US": {
                    "name": f"/icons-640/{icon_name}",
                    "sha256": i_sha,
                    "size": i_size,
                }
            }

        added_min = min(a["added"] for a in apks)
        updated_max = max(a["added"] for a in apks)

        app_v1: dict[str, Any] = {
            "packageName": pkg_name,
            "name": name,
            "summary": summary,
            "description": description,
            "license": license_id,
            "categories": cats,
            "suggestedVersionName": latest["versionName"],
            "suggestedVersionCode": str(latest["versionCode"]),
            "added": added_min,
            "lastUpdated": updated_max,
            "localized": {
                "en-US": {
                    "name": name,
                    "summary": summary,
                    "description": description,
                }
            },
        }
        if meta.get("AuthorName"):
            app_v1["authorName"] = meta["AuthorName"]
        if meta.get("WebSite"):
            app_v1["webSite"] = meta["WebSite"]
        if meta.get("SourceCode"):
            app_v1["sourceCode"] = meta["SourceCode"]
        if meta.get("IssueTracker"):
            app_v1["issueTracker"] = meta["IssueTracker"]
        if icon_src.is_file():
            app_v1["icon"] = icon_name
        apps_v1.append(app_v1)

        packages_v1[pkg_name] = [
            {
                "added": a["added"],
                "apkName": a["apkName"],
                "hash": a["hash"],
                "hashType": "sha256",
                "minSdkVersion": a["minSdkVersion"],
                "targetSdkVersion": a["targetSdkVersion"],
                "packageName": pkg_name,
                "sig": a["sig"],
                "signer": a["signer"],
                "size": a["size"],
                "uses-permission": [[p, None] for p in a["permissions"]],
                "versionCode": a["versionCode"],
                "versionName": a["versionName"],
            }
            for a in apks
        ]

        v2_meta: dict[str, Any] = {
            "added": added_min,
            "lastUpdated": updated_max,
            "categories": cats,
            "license": license_id,
            "name": {"en-US": name},
            "summary": {"en-US": summary},
            "description": {"en-US": description},
            "preferredSigner": latest["signer"],
        }
        if meta.get("AuthorName"):
            v2_meta["authorName"] = meta["AuthorName"]
        if meta.get("WebSite"):
            v2_meta["webSite"] = meta["WebSite"]
        if meta.get("SourceCode"):
            v2_meta["sourceCode"] = meta["SourceCode"]
        if meta.get("IssueTracker"):
            v2_meta["issueTracker"] = meta["IssueTracker"]
        if icon_entry_v2:
            v2_meta["icon"] = icon_entry_v2

        v2_versions: dict[str, Any] = {}
        for a in apks:
            v2_versions[a["hash"]] = {
                "added": a["added"],
                "file": {
                    "name": f"/{a['apkName']}",
                    "sha256": a["hash"],
                    "size": a["size"],
                },
                "manifest": {
                    "versionName": a["versionName"],
                    "versionCode": a["versionCode"],
                    "usesSdk": {
                        "minSdkVersion": a["minSdkVersion"],
                        "targetSdkVersion": a["targetSdkVersion"],
                    },
                    "signer": {"sha256": [a["signer"]]},
                    "usesPermission": [{"name": p} for p in a["permissions"]],
                },
            }

        packages_v2[pkg_name] = {
            "metadata": v2_meta,
            "versions": v2_versions,
        }

    # Build index-v2.json + signed entry.jar
    index_v2 = {
        "repo": {
            "name": {"en-US": cfg["repo_name"]},
            "description": {"en-US": cfg["repo_description"]},
            "icon": repo_icon_v2,
            "address": cfg["repo_url"],
            "timestamp": now_ms,
            "categories": categories_v2,
        },
        "packages": packages_v2,
    }
    index_v2_path = REPO_DIR / "index-v2.json"
    index_v2_bytes = json.dumps(index_v2, ensure_ascii=False, indent=2).encode("utf-8")
    index_v2_path.write_bytes(index_v2_bytes)

    entry_payload = {
        "timestamp": now_ms,
        "version": 20002,
        "index": {
            "name": "/index-v2.json",
            "sha256": hashlib.sha256(index_v2_bytes).hexdigest(),
            "size": len(index_v2_bytes),
            "numPackages": len(packages_v2),
        },
        "diffs": {},
    }
    pack_and_sign_json("entry.json", entry_payload, REPO_DIR / "entry.jar", cfg, apksigner)

    # Build signed index-v1.jar
    index_v1 = {
        "repo": {
            "timestamp": now_ms,
            "version": 20002,
            "name": cfg["repo_name"],
            "icon": "repo-icon.png",
            "address": cfg["repo_url"],
            "description": cfg["repo_description"],
        },
        "requests": {"install": [], "uninstall": []},
        "apps": apps_v1,
        "packages": packages_v1,
    }
    pack_and_sign_json("index-v1.json", index_v1, REPO_DIR / "index-v1.jar", cfg, apksigner)

    print(f"Built signed F-Droid repo ({len(packages_v2)} apps, {len(apk_files)} APKs):")
    for pkg_name, apks in sorted(by_pkg.items()):
        latest = apks[0]
        print(f"  - {pkg_name} v{latest['versionName']} (code {latest['versionCode']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
