# FHIR Package Profile Comparison

Compare two FHIR NPM package files or unzipped package folders and report which FHIR profiles were added, removed, or changed.

The tool compares FHIR `StructureDefinition` resources by canonical `url`, not by filename. It writes a console summary, a CSV file, a JSON file, and a self-contained interactive HTML report.

## What You Need

- Python 3.10 or newer
- Two FHIR packages to compare
  - package archives such as `.tgz`, `.tar.gz`, or `.tar`
  - or already-unzipped package folders

No third-party Python libraries are required.

## Setup On macOS

1. Install Python 3 if you do not already have it.

   You can check with:

   ```bash
   python3 --version
   ```

2. Clone the repo:

   ```bash
   git clone https://github.com/davidcumming/fhir-package-comparison.git
   cd fhir-package-comparison
   ```

3. Optional but recommended: create a virtual environment.

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

4. Install requirements.

   This project has no external dependencies, but this command is safe and keeps the setup habit simple:

   ```bash
   python3 -m pip install -r requirements.txt
   ```

5. Confirm the script works:

   ```bash
   python3 compare_fhir_packages.py --help
   ```

## Setup On Windows

1. Install Python 3 from [python.org](https://www.python.org/downloads/windows/) or the Microsoft Store.

   During installation, choose the option to add Python to your `PATH` if it is offered.

2. Open PowerShell and check Python:

   ```powershell
   py --version
   ```

3. Clone the repo:

   ```powershell
   git clone https://github.com/davidcumming/fhir-package-comparison.git
   cd fhir-package-comparison
   ```

4. Optional but recommended: create a virtual environment.

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

   If PowerShell blocks activation, run this once in the same PowerShell window:

   ```powershell
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
   .\.venv\Scripts\Activate.ps1
   ```

5. Install requirements.

   This project has no external dependencies, but this command is safe:

   ```powershell
   py -m pip install -r requirements.txt
   ```

6. Confirm the script works:

   ```powershell
   py compare_fhir_packages.py --help
   ```

## Basic Use

The script takes exactly two arguments:

1. the old package path
2. the new package path

Run it from the repo folder.

### macOS Example

```bash
python3 compare_fhir_packages.py "packages/old-package.tgz" "packages/new-package.tgz"
```

### Windows Example

```powershell
py compare_fhir_packages.py "packages\old-package.tgz" "packages\new-package.tgz"
```

You can also compare unzipped folders:

```bash
python3 compare_fhir_packages.py "packages/old-package-folder" "packages/new-package-folder"
```

On Windows:

```powershell
py compare_fhir_packages.py "packages\old-package-folder" "packages\new-package-folder"
```

## Tutorial

1. Create a local folder for your package files:

   macOS:

   ```bash
   mkdir -p packages
   ```

   Windows:

   ```powershell
   mkdir packages
   ```

2. Put your two FHIR packages in that folder.

   Example:

   ```text
   packages/
     old-spec.tgz
     new-spec.tgz
   ```

3. Run the comparison.

   macOS:

   ```bash
   python3 compare_fhir_packages.py "packages/old-spec.tgz" "packages/new-spec.tgz"
   ```

   Windows:

   ```powershell
   py compare_fhir_packages.py "packages\old-spec.tgz" "packages\new-spec.tgz"
   ```

4. Read the console summary.

   You will see counts like:

   ```text
   Old profiles: 35
   New profiles: 35
   Added:        0
   Removed:      0
   Changed:      12
   Unchanged:    23
   Warnings:     old=0 new=0
   ```

5. Open the HTML report.

   macOS:

   ```bash
   open "fhir_package_profile_diff.html"
   ```

   Windows PowerShell:

   ```powershell
   Start-Process "fhir_package_profile_diff.html"
   ```

6. Use the HTML report.

   The report has tabs for:

   - `Changed`
   - `Added`
   - `Removed`

   You can search by URL, title, type, or file path. You can click table headers to sort.

## Output Files

The script writes three files in the folder where you run the command.

### `fhir_package_profile_diff.html`

An interactive browser report. This is usually the best file to open first.

It includes:

- old and new package metadata
- added, removed, changed, and unchanged counts
- searchable and sortable tables
- changed-area indicators for changed profiles
- warnings, if any files were skipped

### `fhir_package_profile_diff.csv`

A spreadsheet-friendly file with one row for each added, removed, or changed profile.

Useful when you want to filter, sort, export, or share the results in Excel.

### `fhir_package_profile_diff.json`

A structured machine-readable report.

Useful if you want another script, pipeline, or AI tool to consume the comparison results.

## Comparison Rules

The tool follows these rules:

- It reads JSON files from both package inputs.
- Inputs can be `.tgz`, `.tar.gz`, `.tar`, or unzipped folders.
- Archive files are read directly. They are not extracted into the repo.
- It skips invalid JSON files and reports warnings.
- It skips non-FHIR JSON files.
- It only compares FHIR resources where `resourceType` is `StructureDefinition`.
- It includes only `StructureDefinition` resources whose `kind` is one of:
  - `resource`
  - `complex-type`
  - `logical`
- It includes profiles and extensions when they match those rules.
- It matches profiles by canonical `url`.
- It does not match by filename.
- It skips `StructureDefinition` resources with no canonical `url` and reports a warning.
- If the same canonical `url` appears more than once in one package, it keeps the first one in deterministic path order and reports a warning.
- It compares normalized JSON content.
- Normalized JSON means object keys are sorted and whitespace is ignored.
- If two profiles have the same canonical `url` but different normalized JSON, the profile is reported as changed.

For every included `StructureDefinition`, the tool captures:

- canonical URL
- name
- title
- version
- type
- kind
- derivation
- baseDefinition
- file path inside the package

For changed profiles, the tool also reports whether these areas changed:

- `snapshot`
- `differential`
- `baseDefinition`
- `type`
- `derivation`

## What Counts As Added, Removed, Changed, Or Unchanged

- `Added`: the canonical URL exists in the new package but not in the old package.
- `Removed`: the canonical URL exists in the old package but not in the new package.
- `Changed`: the canonical URL exists in both packages, but the normalized JSON content is different.
- `Unchanged`: the canonical URL exists in both packages, and the normalized JSON content is the same.

## Common Problems

### `python3` does not work on macOS

Install Python 3, then try again:

```bash
python3 --version
```

### `py` does not work on Windows

Try:

```powershell
python --version
python compare_fhir_packages.py --help
```

If that works, use `python` instead of `py` in the Windows commands.

### The script says no profiles were found

Check that your package actually contains FHIR `StructureDefinition` JSON resources.

The tool does not compare examples, ValueSets, CodeSystems, package metadata, or filenames.

### The output files are overwritten

The script always writes:

- `fhir_package_profile_diff.csv`
- `fhir_package_profile_diff.json`
- `fhir_package_profile_diff.html`

If you want to keep an older report, rename it before running the script again.

## Developer Notes

Run a syntax check:

```bash
python3 -m py_compile compare_fhir_packages.py
```

The project intentionally uses only the Python standard library so it can run in simple environments.
