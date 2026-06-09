#!/usr/bin/env python3
"""Compare FHIR profiles across two FHIR NPM packages.

The script accepts two package paths, each either a tar/tgz archive or an
unzipped package folder. It compares StructureDefinition resources by canonical
URL and writes console, CSV, JSON, and self-contained HTML reports.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import sys
import tarfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable


INCLUDED_STRUCTURE_DEFINITION_KINDS = {"resource", "complex-type", "logical"}
CHANGE_FLAG_FIELDS = ("snapshot", "differential", "baseDefinition", "type", "derivation")

CSV_OUTPUT_NAME = "fhir_package_profile_diff.csv"
JSON_OUTPUT_NAME = "fhir_package_profile_diff.json"
HTML_OUTPUT_NAME = "fhir_package_profile_diff.html"


class PackageReadError(Exception):
    """Raised when a package path cannot be read."""


@dataclass(frozen=True)
class JsonFile:
    path: str
    text: str
    read_error: str | None = None


@dataclass
class ProfileRecord:
    url: str
    name: str | None
    title: str | None
    version: str | None
    type: str | None
    kind: str | None
    derivation: str | None
    base_definition: str | None
    file_path: str
    resource: dict[str, Any]
    normalized_json: str

    @classmethod
    def from_resource(cls, resource: dict[str, Any], file_path: str, url: str) -> "ProfileRecord":
        return cls(
            url=url,
            name=string_or_none(resource.get("name")),
            title=string_or_none(resource.get("title")),
            version=string_or_none(resource.get("version")),
            type=string_or_none(resource.get("type")),
            kind=string_or_none(resource.get("kind")),
            derivation=string_or_none(resource.get("derivation")),
            base_definition=string_or_none(resource.get("baseDefinition")),
            file_path=file_path,
            resource=resource,
            normalized_json=normalize_json(resource),
        )

    def to_report_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "name": self.name,
            "title": self.title,
            "version": self.version,
            "type": self.type,
            "kind": self.kind,
            "derivation": self.derivation,
            "baseDefinition": self.base_definition,
            "file_path": self.file_path,
        }


@dataclass
class PackageReadResult:
    input_path: Path
    profiles: dict[str, ProfileRecord]
    package_metadata: dict[str, Any]
    warnings: list[str]
    counts: dict[str, int]

    def summary_dict(self) -> dict[str, Any]:
        return {
            "input": str(self.input_path.resolve()),
            "metadata": self.package_metadata,
            "json_files": self.counts["json_files"],
            "fhir_resources": self.counts["fhir_resources"],
            "structure_definitions_seen": self.counts["structure_definitions_seen"],
            "profiles": len(self.profiles),
            "duplicates_skipped": self.counts["duplicates_skipped"],
            "warnings": len(self.warnings),
        }


def string_or_none(value: Any) -> str | None:
    if isinstance(value, str):
        return value
    return None


def normalize_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compare FHIR StructureDefinition profiles in two FHIR package archives or folders.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python3 compare_fhir_packages.py old-package.tgz new-package.tgz\n"
            "  python3 compare_fhir_packages.py ./old-unzipped-package ./new-unzipped-package\n"
            "  python3 compare_fhir_packages.py \\\n"
            "    /path/to/ca.infoway.io.psca-2.1.0-dft.tar \\\n"
            "    /path/to/ca.infoway.io.psca-2.1.1-dft.tar\n"
        ),
    )
    parser.add_argument("old_package_path", help="Old FHIR package path: .tgz/.tar/.tar.gz or folder")
    parser.add_argument("new_package_path", help="New FHIR package path: .tgz/.tar/.tar.gz or folder")
    return parser.parse_args(argv)


def iter_folder_json_files(folder_path: Path) -> Iterable[JsonFile]:
    for json_path in sorted(folder_path.rglob("*.json"), key=lambda p: p.relative_to(folder_path).as_posix()):
        if not json_path.is_file():
            continue
        relative_path = json_path.relative_to(folder_path).as_posix()
        try:
            yield JsonFile(path=relative_path, text=json_path.read_text(encoding="utf-8-sig"))
        except OSError as exc:
            yield JsonFile(path=relative_path, text="", read_error=f"could not read JSON file: {exc}")
        except UnicodeDecodeError as exc:
            yield JsonFile(path=relative_path, text="", read_error=f"could not decode JSON file as UTF-8: {exc}")


def iter_archive_json_files(archive_path: Path) -> Iterable[JsonFile]:
    try:
        with tarfile.open(archive_path, "r:*") as archive:
            members = sorted(
                (member for member in archive.getmembers() if member.isfile()),
                key=lambda member: member.name,
            )
            for member in members:
                if not member.name.lower().endswith(".json"):
                    continue
                extracted = archive.extractfile(member)
                if extracted is None:
                    yield JsonFile(path=member.name, text="", read_error="could not read tar member")
                    continue
                raw = extracted.read()
                try:
                    text = raw.decode("utf-8-sig")
                except UnicodeDecodeError as exc:
                    yield JsonFile(
                        path=member.name,
                        text="",
                        read_error=f"could not decode archive member as UTF-8: {exc}",
                    )
                    continue
                yield JsonFile(path=member.name, text=text)
    except (tarfile.TarError, OSError) as exc:
        raise PackageReadError(f"Could not read archive '{archive_path}': {exc}") from exc


def iter_package_json_files(package_path: Path) -> Iterable[JsonFile]:
    if not package_path.exists():
        raise PackageReadError(f"Input path does not exist: {package_path}")
    if package_path.is_dir():
        return iter_folder_json_files(package_path)
    if package_path.is_file():
        if not tarfile.is_tarfile(package_path):
            raise PackageReadError(
                f"Input file is not a readable tar/tgz FHIR package archive: {package_path}"
            )
        return iter_archive_json_files(package_path)
    raise PackageReadError(f"Input path is neither a folder nor a regular file: {package_path}")


def read_package(package_path: Path, label: str) -> PackageReadResult:
    warnings: list[str] = []
    profiles: dict[str, ProfileRecord] = {}
    package_metadata: dict[str, Any] = {}
    counts = {
        "json_files": 0,
        "invalid_json_files": 0,
        "fhir_resources": 0,
        "structure_definitions_seen": 0,
        "structure_definitions_excluded_by_kind": 0,
        "structure_definitions_missing_url": 0,
        "duplicates_skipped": 0,
    }

    try:
        json_files = iter_package_json_files(package_path)
        for json_file in json_files:
            counts["json_files"] += 1
            if json_file.read_error:
                counts["invalid_json_files"] += 1
                warnings.append(f"{label}: {json_file.read_error} at {json_file.path}")
                continue
            try:
                parsed = json.loads(json_file.text)
            except json.JSONDecodeError as exc:
                counts["invalid_json_files"] += 1
                warnings.append(f"{label}: invalid JSON skipped at {json_file.path}: {exc.msg}")
                continue

            if not isinstance(parsed, dict):
                continue

            if json_file.path.split("/")[-1] == "package.json" and not package_metadata:
                package_metadata = package_metadata_from(parsed)

            resource_type = parsed.get("resourceType")
            if not isinstance(resource_type, str):
                continue

            counts["fhir_resources"] += 1
            if resource_type != "StructureDefinition":
                continue

            counts["structure_definitions_seen"] += 1
            kind = parsed.get("kind")
            if kind not in INCLUDED_STRUCTURE_DEFINITION_KINDS:
                counts["structure_definitions_excluded_by_kind"] += 1
                continue

            url = parsed.get("url")
            if not isinstance(url, str) or not url.strip():
                counts["structure_definitions_missing_url"] += 1
                warnings.append(f"{label}: StructureDefinition without canonical url skipped at {json_file.path}")
                continue
            canonical_url = url.strip()

            if canonical_url in profiles:
                counts["duplicates_skipped"] += 1
                warnings.append(
                    f"{label}: duplicate canonical url skipped at {json_file.path}; "
                    f"first occurrence kept from {profiles[canonical_url].file_path}: {canonical_url}"
                )
                continue

            profiles[canonical_url] = ProfileRecord.from_resource(parsed, json_file.path, canonical_url)
    except PackageReadError:
        raise
    except OSError as exc:
        raise PackageReadError(f"Could not read package '{package_path}': {exc}") from exc

    return PackageReadResult(
        input_path=package_path,
        profiles=profiles,
        package_metadata=package_metadata,
        warnings=warnings,
        counts=counts,
    )


def package_metadata_from(parsed_package_json: dict[str, Any]) -> dict[str, Any]:
    metadata: dict[str, Any] = {}
    for key in ("name", "version", "title", "description", "canonical", "url", "fhirVersions"):
        if key in parsed_package_json:
            metadata[key] = parsed_package_json[key]
    dependencies = parsed_package_json.get("dependencies")
    if isinstance(dependencies, dict):
        metadata["dependencies"] = dependencies
    return metadata


def compare_packages(old: PackageReadResult, new: PackageReadResult) -> dict[str, Any]:
    old_urls = set(old.profiles)
    new_urls = set(new.profiles)
    added_urls = sorted(new_urls - old_urls)
    removed_urls = sorted(old_urls - new_urls)
    common_urls = old_urls & new_urls
    changed_urls = sorted(
        url for url in common_urls if old.profiles[url].normalized_json != new.profiles[url].normalized_json
    )
    unchanged_count = len(common_urls) - len(changed_urls)

    added = [new.profiles[url].to_report_dict() for url in added_urls]
    removed = [old.profiles[url].to_report_dict() for url in removed_urls]
    changed = [
        changed_profile_report(old.profiles[url], new.profiles[url])
        for url in changed_urls
    ]

    generated_at = dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds")
    counts = {
        "old_profiles": len(old.profiles),
        "new_profiles": len(new.profiles),
        "added": len(added),
        "removed": len(removed),
        "changed": len(changed),
        "unchanged": unchanged_count,
        "old_warnings": len(old.warnings),
        "new_warnings": len(new.warnings),
    }

    return {
        "generated_at": generated_at,
        "old_package": old.summary_dict(),
        "new_package": new.summary_dict(),
        "counts": counts,
        "warnings": {
            "old": old.warnings,
            "new": new.warnings,
        },
        "added": added,
        "removed": removed,
        "changed": changed,
        "unchanged_count": unchanged_count,
    }


def changed_profile_report(old_profile: ProfileRecord, new_profile: ProfileRecord) -> dict[str, Any]:
    changes = {
        f"{field}_changed": old_profile.resource.get(field) != new_profile.resource.get(field)
        for field in CHANGE_FLAG_FIELDS
    }
    return {
        "url": old_profile.url,
        "old": old_profile.to_report_dict(),
        "new": new_profile.to_report_dict(),
        "changes": changes,
    }


def csv_rows(report: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for profile in report["added"]:
        rows.append(csv_row("added", old_profile=None, new_profile=profile, changes=None))
    for profile in report["removed"]:
        rows.append(csv_row("removed", old_profile=profile, new_profile=None, changes=None))
    for profile in report["changed"]:
        rows.append(
            csv_row(
                "changed",
                old_profile=profile["old"],
                new_profile=profile["new"],
                changes=profile["changes"],
            )
        )
    return rows


def csv_row(
    status: str,
    old_profile: dict[str, Any] | None,
    new_profile: dict[str, Any] | None,
    changes: dict[str, bool] | None,
) -> dict[str, Any]:
    chosen = new_profile or old_profile or {}
    changes = changes or {}
    return {
        "status": status,
        "canonical_url": chosen.get("url", ""),
        "old_name": value_for_csv(old_profile, "name"),
        "new_name": value_for_csv(new_profile, "name"),
        "old_title": value_for_csv(old_profile, "title"),
        "new_title": value_for_csv(new_profile, "title"),
        "old_version": value_for_csv(old_profile, "version"),
        "new_version": value_for_csv(new_profile, "version"),
        "old_type": value_for_csv(old_profile, "type"),
        "new_type": value_for_csv(new_profile, "type"),
        "old_kind": value_for_csv(old_profile, "kind"),
        "new_kind": value_for_csv(new_profile, "kind"),
        "old_derivation": value_for_csv(old_profile, "derivation"),
        "new_derivation": value_for_csv(new_profile, "derivation"),
        "old_baseDefinition": value_for_csv(old_profile, "baseDefinition"),
        "new_baseDefinition": value_for_csv(new_profile, "baseDefinition"),
        "old_file_path": value_for_csv(old_profile, "file_path"),
        "new_file_path": value_for_csv(new_profile, "file_path"),
        "snapshot_changed": bool_for_csv(changes.get("snapshot_changed")),
        "differential_changed": bool_for_csv(changes.get("differential_changed")),
        "baseDefinition_changed": bool_for_csv(changes.get("baseDefinition_changed")),
        "type_changed": bool_for_csv(changes.get("type_changed")),
        "derivation_changed": bool_for_csv(changes.get("derivation_changed")),
    }


def value_for_csv(profile: dict[str, Any] | None, key: str) -> str:
    if not profile:
        return ""
    value = profile.get(key)
    if value is None:
        return ""
    return str(value)


def bool_for_csv(value: Any) -> str:
    if value is True:
        return "true"
    if value is False:
        return "false"
    return ""


def write_csv(report: dict[str, Any], output_path: Path) -> None:
    rows = csv_rows(report)
    fieldnames = [
        "status",
        "canonical_url",
        "old_name",
        "new_name",
        "old_title",
        "new_title",
        "old_version",
        "new_version",
        "old_type",
        "new_type",
        "old_kind",
        "new_kind",
        "old_derivation",
        "new_derivation",
        "old_baseDefinition",
        "new_baseDefinition",
        "old_file_path",
        "new_file_path",
        "snapshot_changed",
        "differential_changed",
        "baseDefinition_changed",
        "type_changed",
        "derivation_changed",
    ]
    with output_path.open("w", encoding="utf-8", newline="") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def write_json(report: dict[str, Any], output_path: Path) -> None:
    with output_path.open("w", encoding="utf-8") as json_file:
        json.dump(report, json_file, indent=2, ensure_ascii=False)
        json_file.write("\n")


def write_html(report: dict[str, Any], output_path: Path) -> None:
    report_json = json.dumps(report, ensure_ascii=False).replace("</", "<\\/")
    html_text = HTML_TEMPLATE.replace("__REPORT_JSON__", report_json)
    output_path.write_text(html_text, encoding="utf-8")


def print_console_summary(report: dict[str, Any], output_paths: dict[str, Path]) -> None:
    counts = report["counts"]
    print("FHIR package profile diff")
    print("=" * 29)
    print(f"Old profiles: {counts['old_profiles']}")
    print(f"New profiles: {counts['new_profiles']}")
    print(f"Added:        {counts['added']}")
    print(f"Removed:      {counts['removed']}")
    print(f"Changed:      {counts['changed']}")
    print(f"Unchanged:    {counts['unchanged']}")
    print(f"Warnings:     old={counts['old_warnings']} new={counts['new_warnings']}")
    print()
    print("Output files:")
    for label, path in output_paths.items():
        absolute_path = str(path.resolve())
        print(f"- {label}: {absolute_path}")
        print(f"  open \"{absolute_path}\"")
        print(f"  open -R \"{absolute_path}\"")
        print(f"  printf '%s' \"{absolute_path}\" | pbcopy")


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    old_path = Path(args.old_package_path).expanduser()
    new_path = Path(args.new_package_path).expanduser()

    try:
        old = read_package(old_path, "old")
        new = read_package(new_path, "new")
    except PackageReadError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if not old.profiles:
        print(f"Error: no included StructureDefinition profiles found in old package: {old_path}", file=sys.stderr)
        return 3
    if not new.profiles:
        print(f"Error: no included StructureDefinition profiles found in new package: {new_path}", file=sys.stderr)
        return 3

    report = compare_packages(old, new)
    output_paths = {
        "CSV": Path.cwd() / CSV_OUTPUT_NAME,
        "JSON": Path.cwd() / JSON_OUTPUT_NAME,
        "HTML": Path.cwd() / HTML_OUTPUT_NAME,
    }

    write_csv(report, output_paths["CSV"])
    write_json(report, output_paths["JSON"])
    write_html(report, output_paths["HTML"])
    print_console_summary(report, output_paths)
    return 0


HTML_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>FHIR Package Profile Diff</title>
  <style>
    :root {
      color-scheme: light;
      --bg: #f7f8fb;
      --surface: #ffffff;
      --surface-muted: #f1f5f9;
      --text: #172033;
      --muted: #64748b;
      --border: #d9e1ec;
      --accent: #2457c5;
      --accent-soft: #eaf0ff;
      --added: #0f7a4f;
      --added-soft: #e7f7ef;
      --removed: #b42318;
      --removed-soft: #ffedea;
      --changed: #9a5b00;
      --changed-soft: #fff4d6;
      --shadow: 0 18px 50px rgba(15, 23, 42, 0.08);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }

    * {
      box-sizing: border-box;
    }

    body {
      margin: 0;
      background: var(--bg);
      color: var(--text);
      font-size: 15px;
      line-height: 1.5;
    }

    button,
    input {
      font: inherit;
    }

    .shell {
      width: min(1440px, calc(100% - 40px));
      margin: 0 auto;
      padding: 28px 0 44px;
    }

    .report-header {
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto;
      gap: 24px;
      align-items: start;
      margin-bottom: 22px;
    }

    h1 {
      margin: 0;
      font-size: clamp(28px, 4vw, 44px);
      line-height: 1.05;
      letter-spacing: 0;
    }

    .subtitle {
      margin: 10px 0 0;
      color: var(--muted);
      max-width: 880px;
    }

    .generated {
      padding: 12px 14px;
      border: 1px solid var(--border);
      background: var(--surface);
      border-radius: 8px;
      color: var(--muted);
      white-space: nowrap;
      box-shadow: var(--shadow);
    }

    .metadata-grid,
    .summary-grid {
      display: grid;
      gap: 14px;
    }

    .metadata-grid {
      grid-template-columns: repeat(2, minmax(0, 1fr));
      margin-bottom: 18px;
    }

    .summary-grid {
      grid-template-columns: repeat(4, minmax(0, 1fr));
      margin-bottom: 18px;
    }

    .panel,
    .summary-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      box-shadow: var(--shadow);
    }

    .panel {
      padding: 18px;
    }

    .panel h2 {
      margin: 0 0 12px;
      font-size: 16px;
      letter-spacing: 0;
    }

    .metadata-list {
      display: grid;
      grid-template-columns: 120px minmax(0, 1fr);
      gap: 7px 12px;
      margin: 0;
    }

    .metadata-list dt {
      color: var(--muted);
    }

    .metadata-list dd {
      margin: 0;
      overflow-wrap: anywhere;
    }

    .summary-card {
      padding: 16px;
    }

    .summary-label {
      color: var(--muted);
      font-size: 13px;
      text-transform: uppercase;
      letter-spacing: 0.08em;
    }

    .summary-value {
      display: block;
      margin-top: 6px;
      font-size: 34px;
      font-weight: 760;
      line-height: 1;
    }

    .summary-card.added .summary-value {
      color: var(--added);
    }

    .summary-card.removed .summary-value {
      color: var(--removed);
    }

    .summary-card.changed .summary-value {
      color: var(--changed);
    }

    .tabs-panel {
      overflow: hidden;
    }

    .toolbar {
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      align-items: center;
      justify-content: space-between;
      padding: 14px;
      border-bottom: 1px solid var(--border);
      background: var(--surface);
    }

    .tabs {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
    }

    .tab-button {
      border: 1px solid var(--border);
      background: var(--surface-muted);
      color: var(--text);
      border-radius: 8px;
      padding: 8px 12px;
      cursor: pointer;
      min-height: 38px;
    }

    .tab-button.active {
      color: var(--accent);
      border-color: #b8c8f6;
      background: var(--accent-soft);
    }

    .search {
      width: min(360px, 100%);
      min-height: 38px;
      padding: 8px 11px;
      border: 1px solid var(--border);
      border-radius: 8px;
      background: #fff;
      color: var(--text);
    }

    .table-status {
      padding: 12px 16px;
      color: var(--muted);
      border-bottom: 1px solid var(--border);
      background: #fbfcff;
    }

    .table-wrap {
      overflow: auto;
      background: var(--surface);
    }

    table {
      width: 100%;
      min-width: 980px;
      border-collapse: collapse;
    }

    th,
    td {
      padding: 13px 14px;
      border-bottom: 1px solid var(--border);
      text-align: left;
      vertical-align: top;
    }

    th {
      color: var(--muted);
      font-size: 12px;
      text-transform: uppercase;
      letter-spacing: 0.08em;
      background: #fbfcff;
      position: sticky;
      top: 0;
      z-index: 1;
      cursor: pointer;
      user-select: none;
      white-space: nowrap;
    }

    tbody tr:hover {
      background: #f9fbff;
    }

    .profile-title {
      font-weight: 700;
      color: var(--text);
      overflow-wrap: anywhere;
    }

    .url {
      margin-top: 4px;
      color: var(--muted);
      font-size: 13px;
      overflow-wrap: anywhere;
    }

    code {
      display: inline-block;
      max-width: 100%;
      color: #344054;
      background: #f3f6fb;
      border: 1px solid #e1e7f0;
      border-radius: 6px;
      padding: 2px 6px;
      overflow-wrap: anywhere;
    }

    .stack {
      display: grid;
      gap: 5px;
    }

    .muted {
      color: var(--muted);
    }

    .chips {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
    }

    .chip {
      display: inline-flex;
      align-items: center;
      min-height: 26px;
      padding: 3px 8px;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: var(--surface-muted);
      color: #344054;
      font-size: 12px;
      font-weight: 650;
    }

    .chip.changed {
      border-color: #e7c56f;
      background: var(--changed-soft);
      color: #7a4300;
    }

    .chip.added {
      border-color: #b8e5cc;
      background: var(--added-soft);
      color: var(--added);
    }

    .chip.removed {
      border-color: #ffc8c0;
      background: var(--removed-soft);
      color: var(--removed);
    }

    .warnings {
      margin-top: 18px;
    }

    .warning-list {
      margin: 0;
      padding-left: 20px;
      color: #5f3d00;
    }

    .empty {
      padding: 30px;
      color: var(--muted);
      text-align: center;
    }

    @media (max-width: 820px) {
      .shell {
        width: min(100% - 24px, 1440px);
        padding-top: 18px;
      }

      .report-header,
      .metadata-grid,
      .summary-grid {
        grid-template-columns: 1fr;
      }

      .generated {
        white-space: normal;
      }

      .toolbar {
        align-items: stretch;
      }

      .tabs,
      .search {
        width: 100%;
      }
    }
  </style>
</head>
<body>
  <script type="application/json" id="report-data">__REPORT_JSON__</script>
  <main class="shell">
    <header class="report-header">
      <div>
        <h1>FHIR Package Profile Diff</h1>
        <p class="subtitle">StructureDefinition profiles are matched by canonical URL. Changed profiles are detected by normalized JSON comparison.</p>
      </div>
      <div class="generated" id="generatedAt"></div>
    </header>

    <section class="metadata-grid" id="metadataGrid" aria-label="Package metadata"></section>

    <section class="summary-grid" aria-label="Diff summary">
      <article class="summary-card added">
        <span class="summary-label">Added</span>
        <strong class="summary-value" id="summaryAdded">0</strong>
      </article>
      <article class="summary-card removed">
        <span class="summary-label">Removed</span>
        <strong class="summary-value" id="summaryRemoved">0</strong>
      </article>
      <article class="summary-card changed">
        <span class="summary-label">Changed</span>
        <strong class="summary-value" id="summaryChanged">0</strong>
      </article>
      <article class="summary-card">
        <span class="summary-label">Unchanged</span>
        <strong class="summary-value" id="summaryUnchanged">0</strong>
      </article>
    </section>

    <section class="panel tabs-panel" aria-label="Profile diff table">
      <div class="toolbar">
        <nav class="tabs" aria-label="Diff views">
          <button class="tab-button active" type="button" data-tab="changed">Changed <span id="tabChanged">0</span></button>
          <button class="tab-button" type="button" data-tab="added">Added <span id="tabAdded">0</span></button>
          <button class="tab-button" type="button" data-tab="removed">Removed <span id="tabRemoved">0</span></button>
        </nav>
        <input class="search" id="searchInput" type="search" placeholder="Search URL, title, type, path">
      </div>
      <div class="table-status" id="tableStatus"></div>
      <div class="table-wrap" id="tableWrap"></div>
    </section>

    <section class="panel warnings" aria-label="Warnings">
      <h2>Warnings</h2>
      <div id="warningsBody"></div>
    </section>
  </main>

  <script>
    const report = JSON.parse(document.getElementById("report-data").textContent);
    const state = {
      tab: "changed",
      query: "",
      sortKey: "title",
      sortDir: 1
    };

    const changeFields = [
      "snapshot_changed",
      "differential_changed",
      "baseDefinition_changed",
      "type_changed",
      "derivation_changed"
    ];

    function text(value) {
      return value === null || value === undefined || value === "" ? "" : String(value);
    }

    function escapeHtml(value) {
      return text(value)
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll('"', "&quot;")
        .replaceAll("'", "&#39;");
    }

    function titleFor(profile) {
      return text(profile.title) || text(profile.name) || text(profile.url);
    }

    function typeLine(profile) {
      const parts = [profile.type, profile.kind, profile.derivation].filter(Boolean);
      return parts.length ? parts.join(" / ") : "Not specified";
    }

    function profileSearchBlob(row) {
      return JSON.stringify(row).toLowerCase();
    }

    function metadataValue(value) {
      if (Array.isArray(value)) return value.join(", ");
      if (value && typeof value === "object") {
        return Object.entries(value).map(([key, val]) => `${key}: ${val}`).join("; ");
      }
      return text(value);
    }

    function renderMetadataCard(label, pkg) {
      const metadata = pkg.metadata || {};
      const keys = ["name", "version", "title", "canonical", "fhirVersions", "dependencies", "input"];
      const rows = keys.map((key) => {
        const value = key === "input" ? pkg.input : metadata[key];
        return `
          <dt>${escapeHtml(key)}</dt>
          <dd>${value ? escapeHtml(metadataValue(value)) : '<span class="muted">Not specified</span>'}</dd>
        `;
      }).join("");
      return `
        <article class="panel">
          <h2>${escapeHtml(label)}</h2>
          <dl class="metadata-list">${rows}</dl>
        </article>
      `;
    }

    function renderSummary() {
      document.getElementById("generatedAt").textContent = `Generated ${report.generated_at}`;
      document.getElementById("summaryAdded").textContent = report.counts.added;
      document.getElementById("summaryRemoved").textContent = report.counts.removed;
      document.getElementById("summaryChanged").textContent = report.counts.changed;
      document.getElementById("summaryUnchanged").textContent = report.counts.unchanged;
      document.getElementById("tabChanged").textContent = report.counts.changed;
      document.getElementById("tabAdded").textContent = report.counts.added;
      document.getElementById("tabRemoved").textContent = report.counts.removed;
      document.getElementById("metadataGrid").innerHTML =
        renderMetadataCard("Old Package", report.old_package) +
        renderMetadataCard("New Package", report.new_package);
    }

    function currentRows() {
      if (state.tab === "changed") {
        return report.changed.map((item) => ({
          status: "changed",
          title: titleFor(item.new),
          url: item.url,
          old: item.old,
          new: item.new,
          changes: item.changes,
          search: profileSearchBlob(item)
        }));
      }
      if (state.tab === "added") {
        return report.added.map((profile) => ({
          status: "added",
          title: titleFor(profile),
          url: profile.url,
          profile,
          search: profileSearchBlob(profile)
        }));
      }
      return report.removed.map((profile) => ({
        status: "removed",
        title: titleFor(profile),
        url: profile.url,
        profile,
        search: profileSearchBlob(profile)
      }));
    }

    function sortRows(rows) {
      const key = state.sortKey;
      return [...rows].sort((a, b) => {
        const av = text(sortValue(a, key)).toLowerCase();
        const bv = text(sortValue(b, key)).toLowerCase();
        return av.localeCompare(bv, undefined, { numeric: true }) * state.sortDir;
      });
    }

    function sortValue(row, key) {
      if (key === "title") return row.title;
      if (key === "url") return row.url;
      if (key === "type") return row.new?.type || row.old?.type || row.profile?.type;
      if (key === "version") return row.new?.version || row.old?.version || row.profile?.version;
      if (key === "path") return row.new?.file_path || row.old?.file_path || row.profile?.file_path;
      if (key === "changes") {
        return changeFields.filter((field) => row.changes?.[field]).join(" ");
      }
      return "";
    }

    function changedChips(changes) {
      const active = changeFields.filter((field) => changes[field]);
      if (!active.length) {
        return '<span class="chip">metadata or other JSON</span>';
      }
      return active.map((field) => {
        const label = field.replace("_changed", "");
        return `<span class="chip changed">${escapeHtml(label)}</span>`;
      }).join("");
    }

    function renderChangedTable(rows) {
      return `
        <table>
          <thead>
            <tr>
              <th data-sort="title">Profile</th>
              <th data-sort="version">Versions</th>
              <th data-sort="type">Classification</th>
              <th data-sort="changes">Changed Areas</th>
              <th data-sort="path">Package Paths</th>
            </tr>
          </thead>
          <tbody>
            ${rows.map((row) => `
              <tr>
                <td>
                  <div class="profile-title">${escapeHtml(row.title)}</div>
                  <div class="url">${escapeHtml(row.url)}</div>
                </td>
                <td>
                  <div class="stack">
                    <div><span class="muted">Old:</span> ${escapeHtml(row.old.version || "not specified")}</div>
                    <div><span class="muted">New:</span> ${escapeHtml(row.new.version || "not specified")}</div>
                  </div>
                </td>
                <td>
                  <div class="stack">
                    <div>${escapeHtml(typeLine(row.new))}</div>
                    <div class="muted">${escapeHtml(row.new.baseDefinition || "No baseDefinition")}</div>
                  </div>
                </td>
                <td><div class="chips">${changedChips(row.changes)}</div></td>
                <td>
                  <div class="stack">
                    <div><span class="muted">Old:</span> <code>${escapeHtml(row.old.file_path)}</code></div>
                    <div><span class="muted">New:</span> <code>${escapeHtml(row.new.file_path)}</code></div>
                  </div>
                </td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      `;
    }

    function renderAddedRemovedTable(rows) {
      return `
        <table>
          <thead>
            <tr>
              <th data-sort="title">Profile</th>
              <th data-sort="version">Version</th>
              <th data-sort="type">Classification</th>
              <th data-sort="path">Package Path</th>
            </tr>
          </thead>
          <tbody>
            ${rows.map((row) => `
              <tr>
                <td>
                  <div class="profile-title">${escapeHtml(row.title)}</div>
                  <div class="url">${escapeHtml(row.url)}</div>
                </td>
                <td>${escapeHtml(row.profile.version || "not specified")}</td>
                <td>
                  <div class="stack">
                    <div>${escapeHtml(typeLine(row.profile))}</div>
                    <div class="muted">${escapeHtml(row.profile.baseDefinition || "No baseDefinition")}</div>
                  </div>
                </td>
                <td><code>${escapeHtml(row.profile.file_path)}</code></td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      `;
    }

    function renderTable() {
      const allRows = currentRows();
      const filteredRows = state.query
        ? allRows.filter((row) => row.search.includes(state.query))
        : allRows;
      const rows = sortRows(filteredRows);
      const total = allRows.length;
      const label = state.tab.charAt(0).toUpperCase() + state.tab.slice(1);
      document.getElementById("tableStatus").textContent =
        `${label}: showing ${rows.length} of ${total} profile${total === 1 ? "" : "s"}`;

      if (!rows.length) {
        document.getElementById("tableWrap").innerHTML = '<div class="empty">No matching profiles in this view.</div>';
        return;
      }

      document.getElementById("tableWrap").innerHTML =
        state.tab === "changed" ? renderChangedTable(rows) : renderAddedRemovedTable(rows);
      document.querySelectorAll("th[data-sort]").forEach((header) => {
        header.addEventListener("click", () => {
          const key = header.dataset.sort;
          if (state.sortKey === key) {
            state.sortDir *= -1;
          } else {
            state.sortKey = key;
            state.sortDir = 1;
          }
          renderTable();
        });
      });
    }

    function renderWarnings() {
      const warnings = [
        ...report.warnings.old.map((item) => `Old: ${item}`),
        ...report.warnings.new.map((item) => `New: ${item}`)
      ];
      document.getElementById("warningsBody").innerHTML = warnings.length
        ? `<ul class="warning-list">${warnings.map((warning) => `<li>${escapeHtml(warning)}</li>`).join("")}</ul>`
        : '<p class="muted">No warnings were reported while reading the package JSON files.</p>';
    }

    document.querySelectorAll(".tab-button").forEach((button) => {
      button.addEventListener("click", () => {
        state.tab = button.dataset.tab;
        state.sortKey = "title";
        state.sortDir = 1;
        document.querySelectorAll(".tab-button").forEach((candidate) => {
          candidate.classList.toggle("active", candidate === button);
        });
        renderTable();
      });
    });

    document.getElementById("searchInput").addEventListener("input", (event) => {
      state.query = event.target.value.trim().toLowerCase();
      renderTable();
    });

    renderSummary();
    renderWarnings();
    renderTable();
  </script>
</body>
</html>
"""


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
