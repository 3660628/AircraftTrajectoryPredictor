#!/usr/bin/env python3
"""Validate bilingual documentation structure and local Markdown links."""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import unquote

ENGLISH_ANCHOR = '<a id="english"></a>'
CHINESE_ANCHOR = '<a id="简体中文"></a>'
CANONICAL_COMPATIBILITY_PAIRS = (
    ("README.md", "README.zh-CN.md"),
    ("docs/index.md", "docs/index.zh-CN.md"),
    ("docs/TUTORIAL.md", "docs/TUTORIAL.zh-CN.md"),
    ("docs/MODEL_ASSUMPTIONS.md", "docs/MODEL_ASSUMPTIONS.zh-CN.md"),
    ("docs/VALIDATION.md", "docs/VALIDATION.zh-CN.md"),
    ("docs/CIVIL_OBSERVATION_VALIDATION.md", "docs/CIVIL_OBSERVATION_VALIDATION.zh-CN.md"),
    ("docs/EXTERNAL_DATA.md", "docs/EXTERNAL_DATA.zh-CN.md"),
    ("docs/observation-data.md", "docs/observation-data.zh-CN.md"),
    ("docs/LOW_ALTITUDE_ENVIRONMENT.md", "docs/LOW_ALTITUDE_ENVIRONMENT.zh-CN.md"),
    ("docs/UAS_PLATFORMS.md", "docs/UAS_PLATFORMS.zh-CN.md"),
    ("docs/UAS_SIX_DOF.md", "docs/UAS_SIX_DOF.zh-CN.md"),
    ("docs/UAS_CALIBRATION.md", "docs/UAS_CALIBRATION.zh-CN.md"),
    ("docs/UAS_MODEL_CARD.md", "docs/UAS_MODEL_CARD.zh-CN.md"),
    ("docs/UAS_DATA_CARD.md", "docs/UAS_DATA_CARD.zh-CN.md"),
    ("tests/LEGACY_TEST_INVENTORY.md", "tests/LEGACY_TEST_INVENTORY.zh-CN.md"),
    ("FlightDynamics/Home/Environment/DATA_LICENSE.md", "FlightDynamics/Home/Environment/DATA_LICENSE.zh-CN.md"),
    ("web/README.md", "web/README.zh-CN.md"),
)
STANDALONE_BILINGUAL = ("docs/superpowers/specs/2026-07-27-bada-database-design.md",)
EXCLUDED_PARTS = {
    ".git", ".mypy_cache", ".pytest_cache", ".ruff_cache", "__pycache__",
    "BADADATAbase", "Bada381DataFiles", "ExternalDataLake", "node_modules",
    "dist", "build", "vendor", "vendors", "third_party", "third-party",
    ".tox", ".venv", "venv", "site-packages",
}
NAVIGATION = {
    "README.md": {"docs/index.md", "web/README.md"},
    "docs/index.md": {"README.md", "docs/TUTORIAL.md", "web/README.md"},
}
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
LINK_RE = re.compile(r"(?<!!)\[[^\]\n]+\]\(\s*(?:<([^>]+)>|([^\s)]+))(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?\s*\)")
HTML_LINK_RE = re.compile(r"<a\b[^>]*\bhref\s*=\s*([\"'])(.*?)\1", re.IGNORECASE)
EXPLICIT_ANCHOR_RE = re.compile(r"<(?:a|span)\b[^>]*\b(?:id|name)\s*=\s*([\"'])(.*?)\1", re.IGNORECASE)
HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")


def _relative(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _without_fenced_code(text: str) -> str:
    kept: list[str] = []
    fence: tuple[str, int] | None = None
    for line in text.splitlines():
        match = FENCE_RE.match(line)
        if match:
            marker = match.group(1)
            if fence is None:
                fence = (marker[0], len(marker))
            elif marker[0] == fence[0] and len(marker) >= fence[1]:
                fence = None
            kept.append("")
        elif fence is None:
            kept.append(line)
        else:
            kept.append("")
    visible = "\n".join(kept)
    visible = re.sub(r"<!--.*?-->", "", visible, flags=re.DOTALL)
    return re.sub(r"(`+)(?:(?!\1).)*?\1", "", visible)


def _github_slug(heading: str) -> str:
    heading = re.sub(r"<[^>]+>", "", heading)
    heading = re.sub(r"[`*_~]", "", heading).strip().lower()
    heading = re.sub(r"[^\w\- ]", "", heading, flags=re.UNICODE)
    return re.sub(r"[\s-]+", "-", heading).strip("-")


def anchors(text: str) -> set[str]:
    visible = _without_fenced_code(text)
    result = {unquote(match.group(2)) for match in EXPLICIT_ANCHOR_RE.finditer(visible)}
    counts: Counter[str] = Counter()
    for line in visible.splitlines():
        match = HEADING_RE.match(line)
        if not match:
            continue
        base = _github_slug(match.group(1))
        if not base:
            continue
        suffix = counts[base]
        counts[base] += 1
        result.add(base if suffix == 0 else f"{base}-{suffix}")
    return result


def _links(text: str) -> list[str]:
    visible = _without_fenced_code(text)
    links = [(match.group(1) or match.group(2)) for match in LINK_RE.finditer(visible)]
    links.extend(match.group(2) for match in HTML_LINK_RE.finditer(visible))
    return links


def markdown_files(root: Path) -> list[Path]:
    return sorted(
        path for path in root.rglob("*.md")
        if not any(part in EXCLUDED_PARTS for part in path.relative_to(root).parts)
        and not any(part.startswith(".") and part not in {".github"} for part in path.relative_to(root).parts)
    )


def _validate_bilingual(path: Path, root: Path) -> list[str]:
    rel = _relative(path, root)
    if not path.is_file():
        return [f"{rel}: missing canonical bilingual document"]
    text = path.read_text(encoding="utf-8")
    english = text.find(ENGLISH_ANCHOR)
    chinese = text.find(CHINESE_ANCHOR)
    errors = []
    if english < 0:
        errors.append(f'{rel}: missing {ENGLISH_ANCHOR}')
    if chinese < 0:
        errors.append(f'{rel}: missing {CHINESE_ANCHOR}')
    if english >= 0 and chinese >= 0 and english >= chinese:
        errors.append(f"{rel}: English section must precede Simplified Chinese section")
    return errors


def _validate_compatibility(canonical: Path, compatibility: Path, root: Path) -> list[str]:
    rel = _relative(compatibility, root)
    if not compatibility.is_file():
        return [f"{rel}: missing Simplified Chinese compatibility page"]
    text = compatibility.read_text(encoding="utf-8")
    nonblank = [line for line in text.splitlines() if line.strip()]
    errors = []
    if len(text) > 1200 or len(nonblank) > 12:
        errors.append(f"{rel}: compatibility page is too long ({len(nonblank)} nonblank lines)")
    expected = canonical.name + "#简体中文"
    matching = []
    for target in _links(text):
        decoded = unquote(target)
        if decoded.startswith(("http://", "https://", "mailto:")):
            continue
        target_path, separator, fragment = decoded.partition("#")
        resolved = (compatibility.parent / target_path).resolve() if target_path else compatibility.resolve()
        if resolved == canonical.resolve() and separator and fragment == "简体中文":
            matching.append(target)
    if len(matching) != 1:
        errors.append(f"{rel}: must contain exactly one link to {expected}")
    return errors


def _validate_link(source: Path, target: str, root: Path) -> list[str]:
    rel = _relative(source, root)
    target = target.strip()
    if not target or target.startswith(("http://", "https://", "mailto:", "tel:", "data:", "javascript:")):
        return []
    decoded = unquote(target)
    path_text, separator, fragment = decoded.partition("#")
    path_text = path_text.split("?", 1)[0]
    destination = source if not path_text else (source.parent / path_text).resolve()
    try:
        destination.relative_to(root.resolve())
    except ValueError:
        return [f"{rel}: local link escapes repository: {target}"]
    if not destination.exists():
        return [f"{rel}: broken local link {target} (missing {_relative(destination, root)})"]
    if separator and fragment:
        if not destination.is_file() or destination.suffix.lower() != ".md":
            return [f"{rel}: fragment target is not Markdown: {target}"]
        available = anchors(destination.read_text(encoding="utf-8"))
        if fragment not in available:
            return [f"{rel}: missing fragment #{fragment} in {_relative(destination, root)}"]
    return []


def validate_repository(root: Path, *, pairs=CANONICAL_COMPATIBILITY_PAIRS, standalone=STANDALONE_BILINGUAL) -> list[str]:
    root = root.resolve()
    errors: list[str] = []
    for canonical_name, compatibility_name in pairs:
        canonical = root / canonical_name
        compatibility = root / compatibility_name
        errors.extend(_validate_bilingual(canonical, root))
        errors.extend(_validate_compatibility(canonical, compatibility, root))
    for name in standalone:
        errors.extend(_validate_bilingual(root / name, root))

    files = markdown_files(root)
    for source in files:
        text = source.read_text(encoding="utf-8")
        for target in _links(text):
            errors.extend(_validate_link(source, target, root))

    for source_name, required_targets in NAVIGATION.items():
        source = root / source_name
        if not source.is_file():
            errors.append(f"{source_name}: missing key navigation document")
            continue
        resolved_targets = set()
        for link in _links(source.read_text(encoding="utf-8")):
            path_text = unquote(link).partition("#")[0].split("?", 1)[0]
            if path_text and not path_text.startswith(("http://", "https://")):
                candidate = (source.parent / path_text).resolve()
                try:
                    resolved_targets.add(candidate.relative_to(root).as_posix())
                except ValueError:
                    pass
        for target in sorted(required_targets - resolved_targets):
            errors.append(f"{source_name}: key navigation is missing a link to {target}")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args(argv)
    errors = validate_repository(args.root)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        print(f"documentation check failed with {len(errors)} error(s)", file=sys.stderr)
        return 1
    print(f"documentation check passed ({len(markdown_files(args.root.resolve()))} Markdown files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
