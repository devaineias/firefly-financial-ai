#!/usr/bin/env python3
"""Migrate a generated beta.1 public scanner project, not the private deployment."""
import argparse
import re
from pathlib import Path

OLD = "org.fireflyfinancialai.receipt_scanner"
NEW = "org.devaineias.receipt_scanner"
OLD_PATH = OLD.replace(".", "/")
NEW_PATH = NEW.replace(".", "/")


def migrate(root: Path, check: bool) -> None:
    root = root.resolve()
    app = root / "android/app"
    src = app / "src"
    gradles = [p for p in (app / "build.gradle.kts", app / "build.gradle") if p.is_file()]
    pubspec = root / "pubspec.yaml"
    main = src / "main/kotlin" / OLD_PATH
    if len(gradles) != 1 or not pubspec.is_file() or not (main / "MainActivity.kt").is_file():
        raise ValueError("Expected an existing generated beta.1 public Flutter project with the old namespace.")
    if not re.search(r"^name:\s*receipt_scanner\s*$", pubspec.read_text(), re.M):
        raise ValueError("Unexpected Flutter project name.")
    gradle = gradles[0]
    original = gradle.read_text()
    for field in ("namespace", "applicationId"):
        pattern = rf"(?m)^\s*{field}\s*(?:=\s*)?[\"']{re.escape(OLD)}[\"']\s*$"
        if len(re.findall(pattern, original)) != 1:
            raise ValueError(f"Expected one old {field} in the app Gradle file.")

    # Only inspect source/config files. Never read or modify key.properties or a key store.
    candidates = [gradle, pubspec, root / "test-quality.sh"]
    candidates += [p for p in src.rglob("*") if p.is_file() and p.suffix in {".kt", ".java", ".xml"}]
    quality = root / "quality-tests"
    if quality.is_dir():
        candidates += list(quality.glob("*.kt"))
    edits = {}
    moves = []
    for p in candidates:
        if not p.exists():
            continue
        if p.is_symlink() or p.resolve() != p:
            raise ValueError(f"Refusing a symlinked source: {p.relative_to(root)}")
        before = p.read_text()
        after = before.replace(OLD, NEW).replace(OLD_PATH, NEW_PATH)
        if p == pubspec:
            after, n = re.subn(r"^version:.*$", "version: 0.3.1+2", after, flags=re.M)
            if n != 1:
                raise ValueError("Expected exactly one pubspec version.")
        if after != before:
            edits[p] = after
    for p in src.glob("*/**/" + OLD_PATH):
        if not p.is_dir():
            continue
        dest = Path(str(p).replace(OLD_PATH, NEW_PATH))
        if p.resolve() != p or dest.resolve() != dest or dest.exists():
            raise ValueError(f"Unsafe or existing destination: {dest.relative_to(root)}")
        moves.append((p, dest))
    if not any(p == main for p, _ in moves):
        raise ValueError("Old Kotlin package directory not found.")
    for p in edits:
        print("Update", p.relative_to(root))
    for p, dest in moves:
        print("Move", p.relative_to(root), "->", dest.relative_to(root))
    if check:
        print("Dry run only; no files changed.")
        return
    for p, after in edits.items():
        p.write_text(after)
    for p, dest in moves:
        dest.parent.mkdir(parents=True, exist_ok=True)
        p.rename(dest)
        if not any(p.parent.iterdir()):
            p.parent.rmdir()
    print("Namespace migrated. Signing files left untouched. Run flutter clean before rebuilding.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--check", action="store_true", help="Preview without modifying files.")
    args = parser.parse_args()
    try:
        migrate(args.project, args.check)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Migration stopped: {exc}\n")


if __name__ == "__main__":
    main()
