#!/usr/bin/env python3
# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

"""Build, scan, and verify saved Configuration packages without publication."""

import argparse
import ast
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from datetime import UTC, date, datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
VERSION = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-(alpha|beta|rc)\.(0|[1-9]\d*))?")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
IMAGE = re.compile(r"(?:[a-z0-9.-]+(?::[0-9]+)?/)*[a-zA-Z0-9_.-]+:[a-zA-Z0-9_.-]+(?:@sha256:[0-9a-f]{64})?")
REPOSITORY = "ghcr.io/versioneer-tech/provider-storage"
PACKAGES = ("api", "minio", "aws", "otc", "ovh", "cloudferro")
LOCKFILES = ("scripts/requirements.txt", "docs/requirements.txt", "tools/requirements.txt")
TEST_LOCKFILES = ("tests/requirements.txt",)
VULNERABILITY_EXCEPTIONS = ROOT / "scripts/vulnerability-exceptions.json"
ADVISORY = re.compile(r"(?:CVE-[0-9]{4}-[0-9]{4,}|GHSA(?:-[a-z0-9]{4}){3})")


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(arguments, **kwargs):
    return subprocess.run([str(argument) for argument in arguments], check=True, **kwargs)


def tool(name):
    return ROOT / "build/tools" / name


def registry_query(*arguments):
    for attempt in range(3):
        try:
            return run([tool("crane"), *arguments], stdout=subprocess.PIPE, text=True, timeout=90).stdout
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))


def registry_digest(reference):
    digest = registry_query("digest", "--platform", "linux/amd64", reference).strip()
    if not DIGEST.fullmatch(digest):
        raise ValueError(f"Invalid external image digest: {reference}")
    return digest


def immutable_image(reference):
    tagged, _, digest = reference.partition("@")
    if not DIGEST.fullmatch(digest):
        raise ValueError(f"Unpinned image: {reference}")
    return tagged.rsplit(":", 1)[0] + "@" + registry_digest(reference)


def scan_command(arguments, log):
    # A bounded retry handles registry and vulnerability database interruptions.
    for attempt in range(3):
        with log.open("a") as output:
            result = subprocess.run([str(argument) for argument in arguments], stdout=output, stderr=subprocess.STDOUT)
        if result.returncode == 0:
            return
        if attempt < 2:
            time.sleep(2 * (attempt + 1))
    raise subprocess.CalledProcessError(result.returncode, arguments)


def source_paths(source):
    private = {".aws", ".docker", ".kube", ".ssh", ".config", ".git-credentials", ".netrc", ".npmrc", ".pypirc"}
    output = run(["git", "ls-files", "--cached", "--others", "--exclude-standard",
                  *["--exclude=" + name for name in sorted(private)], "-z"],
                 cwd=source, capture_output=True).stdout
    paths = sorted({Path(name.decode()) for name in output.split(b"\0") if name})
    if any(any(part in private for part in path.parts) or path.name.endswith((".kubeconfig", ".key", ".pem")) or path.name in {"kubeconfig", ".env"} or path.name.startswith(".env.") for path in paths):
        raise ValueError("A credential store is tracked or unignored; source checks cannot read it")
    # Never copy local tool state or follow a link into a credential directory.
    return [path for path in paths if not path.is_absolute() and ".." not in path.parts
            and path.parts[0] not in {".git", ".codex", ".aws", ".agents", "build", "dist", "site", ".venv"}
            and not any((source / Path(*path.parts[:index])).is_symlink() for index in range(1, len(path.parts) + 1))
            and (source / path).is_file()]


def unpack_source(archive, destination):
    with tarfile.open(archive) as bundle:
        for member in bundle:
            path = Path(member.name)
            if not member.isfile() or path.is_absolute() or ".." in path.parts:
                raise ValueError("Unsafe source archive member")
            target = destination / path
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.extractfile(member) as stream, target.open("wb") as output:
                shutil.copyfileobj(stream, output)


def package_manifests(source, backend, version):
    metadata = yaml.safe_load((source / backend / "crossplane.yaml").read_text().replace("<!version!>", version))
    path = source / "xrd.yaml" if backend == "api" else source / backend / "composition.yaml"
    return [metadata, yaml.safe_load(path.read_text())]


def check_package(archive, source, backend, version):
    found = []
    with tarfile.open(archive) as bundle:
        manifests = json.load(bundle.extractfile("manifest.json"))
        if len(manifests) != 1:
            raise ValueError("Expected one Configuration image")
        for layer in manifests[0]["Layers"]:
            with tarfile.open(fileobj=bundle.extractfile(layer)) as contents:
                for member in contents:
                    if not member.isfile() or member.name not in {"package.yaml", ".up/examples.yaml"}:
                        raise ValueError("Unexpected package content")
                    data = contents.extractfile(member).read()
                    if member.name == "package.yaml":
                        found.extend(item for item in yaml.safe_load_all(data) if item is not None)
                    elif list(yaml.safe_load_all(data)):
                        raise ValueError("Examples are outside this release package")
    expected = package_manifests(source, backend, version)
    for item in found:
        # Crossplane adds controller status during encoding; status is not a package input.
        if item["kind"] == "CompositeResourceDefinition":
            item.pop("status", None)
    key = lambda item: (item["apiVersion"], item["kind"], item["metadata"]["name"])
    if sorted(found, key=key) != sorted(expected, key=key):
        raise ValueError("Package does not match its source manifests")


def external_images(source, scope="all"):
    references = set()
    for path in (source / "composition").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                value = node.value
                # Bare host:port settings are not container image defaults.
                if IMAGE.fullmatch(value) and ("/" in value or re.fullmatch(
                        r"(?:python|nginx|registry|alpine|busybox):[\w.-]+(?:@sha256:[0-9a-f]{64})?", value)):
                    references.add(value)
    for backend in PACKAGES[1:]:
        directory = source / backend / "dependencies"
        # A missing required manifest must still fail the inventory check.
        paths = {directory / "functions.yaml", directory / "02-providers.yaml"}
        paths.update(path for path in directory.rglob("*")
                     if path.is_file() and path.suffix in {".yml", ".yaml"})
        for path in sorted(paths):
            for document in yaml.safe_load_all(path.read_text()):
                if document and document.get("spec", {}).get("package"):
                    references.add(document["spec"]["package"])
    lock = source / "scripts/components.json"
    pins = json.loads(lock.read_text()) if lock.exists() else {}
    references.update(pins["images"][name] for name in pins.get("runtimeImages", []))
    runtime = references.copy()
    if lock.exists():
        references.update(pins["images"].values())
    for path in (source / "tests").rglob("*Dockerfile"):
        references.update(re.findall(r"(?m)^FROM\s+(\S+)", path.read_text()))
    kind = yaml.safe_load((source / "tests/integration/manifests/kind.yaml").read_text())
    references.update(node["image"] for node in kind["nodes"])
    for directory in ("tests/integration", "tests/vcluster", "tests/s3", "examples"):
        for path in (source / directory).rglob("*"):
            if not path.is_file() or path.suffix not in (".yaml", ".yml", ".bash", ".py"):
                continue
            text = path.read_text()
            if path.suffix == ".py":
                for node in ast.walk(ast.parse(text)):
                    if isinstance(node, ast.Dict):
                        references.update(value.value for key, value in zip(node.keys, node.values)
                                          if isinstance(key, ast.Constant) and key.value == "image"
                                          and isinstance(value, ast.Constant) and isinstance(value.value, str)
                                          and IMAGE.fullmatch(value.value))
            else:
                references.update(reference for reference in re.findall(
                    r"(?m)^\s*image:\s*['\"]?([^\s'\"]+)", text) if IMAGE.fullmatch(reference))
                references.update(reference for reference in re.findall(
                    r"IMAGE:=([^}]+)", text) if IMAGE.fullmatch(reference))
    if not references:
        raise ValueError("No default runtime dependencies found")
    if scope == "production":
        return sorted(runtime)
    if scope == "test":
        return sorted(references - runtime)
    return sorted(references)


def prepare(source, destination, version, commit, allow_dirty=False, scope="production"):
    if not VERSION.fullmatch(version) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("A release version and full source commit are required")
    head = run(["git", "rev-parse", "HEAD"], cwd=source, capture_output=True, text=True).stdout.strip()
    if head != commit:
        raise ValueError("The source commit does not match the checkout")
    dirty = bool(run(["git", "status", "--porcelain"], cwd=source, capture_output=True).stdout)
    if dirty and not allow_dirty:
        raise ValueError("Release candidates require a clean worktree")
    destination.mkdir(parents=True, exist_ok=False)
    run([sys.executable, source / "scripts/build-composition.py", "--check"])
    packages = {}
    for backend in PACKAGES:
        filename = f"storage-{backend}.xpkg"
        with tempfile.TemporaryDirectory(prefix="storage-package-") as temporary:
            package = Path(temporary)
            manifests = package_manifests(source, backend, version)
            (package / "package.yaml").write_text(yaml.safe_dump_all(manifests, sort_keys=False))
            run([tool("crossplane"), "xpkg", "build", "--package-root", package,
                 "--examples-root", package / "examples", "--package-file", destination / filename])
        check_package(destination / filename, source, backend, version)
        digest = run([tool("crane"), "digest", "--tarball", destination / filename],
                     capture_output=True, text=True).stdout.strip()
        if not DIGEST.fullmatch(digest):
            raise ValueError("Invalid package manifest digest")
        packages[backend] = {"image": REPOSITORY + "/" + backend, "image_digest": digest,
                             "file": filename, "sbom": backend + ".cdx.json"}
        inputs = [f"{backend}/crossplane.yaml", "xrd.yaml" if backend == "api" else f"{backend}/composition.yaml"]
        write_json(destination / (backend + ".cdx.json"), {
            "bomFormat": "CycloneDX", "specVersion": "1.6", "version": 1,
            "metadata": {"timestamp": datetime.now(UTC).isoformat(), "component": {
                "type": "container", "name": "provider-storage-" + backend, "version": version,
                "bom-ref": packages[backend]["image"] + "@" + digest,
                "hashes": [{"alg": "SHA-256", "content": checksum(destination / filename)}]},
                "properties": [{"name": "versioneer.at/source-commit", "value": commit}]},
            "components": [{"type": "file", "name": name,
                            "hashes": [{"alg": "SHA-256", "content": checksum(source / name)}]}
                           for name in inputs],
        })
    with tarfile.open(destination / "source.tar.gz", "w:gz") as bundle:
        for path in source_paths(source):
            bundle.add(source / path, arcname=str(path), recursive=False)
    images = []
    runtime_images = set(external_images(source, "production"))
    for reference in external_images(source, scope):
        images.append({"declared": reference, "immutable": immutable_image(reference),
                       "usage": "runtime" if reference in runtime_images else "test"})
    write_json(destination / "external-components.json", images)
    write_json(destination / "package.cdx.json", {
        "bomFormat": "CycloneDX", "specVersion": "1.6", "version": 1,
        "metadata": {"timestamp": datetime.now(UTC).isoformat(), "component": {
            "type": "application", "name": "provider-storage", "version": version},
            "properties": [{"name": "versioneer.at/source-commit", "value": commit}]},
        "components": [{"type": "container", "name": "provider-storage-" + backend, "version": version,
                        "bom-ref": item["image"] + "@" + item["image_digest"],
                        "hashes": [{"alg": "SHA-256", "content": checksum(destination / item["file"])}]}
                       for backend, item in packages.items()],
    })
    files = {"source.tar.gz", "package.cdx.json", "external-components.json"}
    files.update(item[key] for item in packages.values() for key in ("file", "sbom"))
    write_json(destination / "security-manifest.json", {
        "schema": 2, "scope": scope, "version": version, "commit": commit, "worktree_dirty": dirty,
        "repository": REPOSITORY, "packages": packages,
        "files": {name: checksum(destination / name) for name in sorted(files)},
        "coverage": {
            "package": "Six Configuration packages: source manifests and embedded Python; no executable service",
            "source": "Build, documentation, and security-tool Python locks; test dependencies are checked before full units",
            "external": "Pinned provider/function packages, Crossplane, and lifecycle image on Linux AMD64",
            "platform_inputs": json.loads((source / "scripts/components.json").read_text())["artifacts"],
            "limits": "Cloud services, operator overrides, host tools, deployed state, and other image platforms are outside this inventory",
        },
    })


def image_scopes(images, scope="production"):
    if any(item.get("usage") not in {"runtime", "test"} for item in images):
        raise ValueError("Missing external image usage")
    usage = "runtime" if scope == "production" else "test"
    return [(f"external-{index:02d}", item) for index, item in enumerate(images) if item["usage"] == usage]


def candidate_files():
    return {"source.tar.gz", "package.cdx.json", "external-components.json",
            *(f"storage-{backend}.xpkg" for backend in PACKAGES),
            *(backend + ".cdx.json" for backend in PACKAGES)}


def check_sbom(path, commit, manifest_hash=None):
    value = json.loads(path.read_text())
    if value.get("bomFormat") != "CycloneDX" or not value.get("components"):
        raise ValueError("Missing CycloneDX dependency inventory")
    properties = {item["name"]: item["value"] for item in value.get("metadata", {}).get("properties", [])}
    if properties.get("versioneer.at/source-commit") != commit:
        raise ValueError("SBOM source commit does not match")
    if manifest_hash and properties.get("versioneer.at/manifest-sha256") != manifest_hash:
        raise ValueError("SBOM candidate identity does not match")
    return value


def verify(candidate, reports=None, version=None, commit=None, allow_dirty=False):
    manifest = json.loads((candidate / "security-manifest.json").read_text())
    if manifest.get("schema") != 2 or manifest.get("repository") != REPOSITORY:
        raise ValueError("Unsupported security manifest")
    if not VERSION.fullmatch(manifest["version"]) or not re.fullmatch(r"[0-9a-f]{40}", manifest["commit"]):
        raise ValueError("Invalid release identity")
    if version and manifest["version"] != version or commit and manifest["commit"] != commit:
        raise ValueError("Release identity does not match")
    if manifest["worktree_dirty"] and not allow_dirty:
        raise ValueError("A dirty candidate cannot be published")
    if set(manifest["files"]) != candidate_files() or set(manifest["packages"]) != set(PACKAGES):
        raise ValueError("Missing candidate inventory")
    for name, expected in manifest["files"].items():
        if checksum(candidate / name) != expected:
            raise ValueError(f"Candidate checksum does not match: {name}")
    check_sbom(candidate / "package.cdx.json", manifest["commit"])
    for backend, item in manifest["packages"].items():
        sbom = check_sbom(candidate / item["sbom"], manifest["commit"])
        component = sbom["metadata"].get("component", {})
        if (component.get("bom-ref") != item["image"] + "@" + item["image_digest"] or
                component.get("hashes") != [{"alg": "SHA-256", "content": manifest["files"][item["file"]]}]):
            raise ValueError("Package SBOM does not identify its archive")
        if (item.get("image") != REPOSITORY + "/" + backend or item.get("file") != f"storage-{backend}.xpkg"
                or item.get("sbom") != backend + ".cdx.json" or not DIGEST.fullmatch(item.get("image_digest", ""))):
            raise ValueError("Invalid package identity")
        actual = run([tool("crane"), "digest", "--tarball", candidate / item["file"]],
                     capture_output=True, text=True).stdout.strip()
        if actual != item["image_digest"]:
            raise ValueError("Package manifest digest does not match")
    if reports is not None:
        summary = json.loads((reports / "scan-summary.json").read_text())
        if (manifest.get("scope") != "production" or summary.get("scope") != "production" or not summary.get("passed")
                or summary["manifest_sha256"] != checksum(candidate / "security-manifest.json")):
            raise ValueError("Scan evidence does not approve this candidate")
        images = json.loads((candidate / "external-components.json").read_text())
        scopes = {"source", *[name for name, _ in image_scopes(images)]}
        required_reports = {f"{scope}{suffix}" for scope in scopes for suffix in (".json", ".cdx.json")}
        required_reports.update({"secrets.json", "secret-assessment.json", VULNERABILITY_EXCEPTIONS.name})
        required_reports.update(name.replace("/", "-") + ".json" for name in LOCKFILES)
        if not required_reports <= summary.get("files", {}).keys() or scopes != summary["scopes"].keys():
            raise ValueError("Incomplete scan report or SBOM inventory")
        if summary.get("errors") or any(item["blocking"] for item in summary["scopes"].values()):
            raise ValueError("Blocking findings remain in scan evidence")
        for name, expected in summary["files"].items():
            if Path(name).name != name or checksum(reports / name) != expected:
                raise ValueError("Scan evidence changed")
        for scope in scopes:
            check_sbom(reports / (scope + ".cdx.json"), manifest["commit"], summary["manifest_sha256"])
        for name in LOCKFILES:
            audit = json.loads((reports / (name.replace("/", "-") + ".json")).read_text())
            if not audit.get("dependencies") or any(item.get("vulns") or item.get("skip_reason") for item in audit["dependencies"]):
                raise ValueError("Native dependency audit is missing or has findings")
        if json.loads((reports / "secret-assessment.json").read_text()).get("unresolved") != 0:
            raise ValueError("Unresolved secret findings remain")
        verify_scan_policy(summary, reports, images)
    return manifest


def parse_vulnerability_exceptions(data):
    policy = json.loads(data)
    if (not isinstance(policy, dict) or set(policy) != {"schema", "exceptions"} or
            policy["schema"] != 5 or not isinstance(policy["exceptions"], list)):
        raise ValueError("Invalid vulnerability acceptance policy")
    exceptions = {}
    required = {"type", "scope", "accepted_on", "accepted_by"}
    vulnerability_fields = {"severity", "advisories"}
    dependency_fields = ("dependencies_sha256", "package", "installed_version")
    for entry in policy["exceptions"]:
        if not isinstance(entry, dict) or entry.get("type") not in ("image", "dependency"):
            raise ValueError("Invalid vulnerability exception type")
        dependency = entry["type"] == "dependency"
        fields = required | vulnerability_fields | set(dependency_fields) if dependency else required
        optional = {"accepted_reason"}
        if not dependency:
            optional.update(vulnerability_fields | {"end_of_life_os"})
        if not fields <= entry.keys() or entry.keys() - fields - optional:
            raise ValueError("Invalid vulnerability exception fields")
        advisories = entry.get("advisories", [])
        if not isinstance(advisories, list) or not advisories and "end_of_life_os" not in entry:
            raise ValueError("Vulnerability exceptions need CVE or GHSA advisories")
        severity = entry.get("severity")
        if (advisories or "severity" in entry) and (
                severity not in ("HIGH", "CRITICAL") or dependency and severity != "HIGH"):
            raise ValueError("Invalid vulnerability exception severity")
        scope = entry["scope"]
        if (not isinstance(scope, str) or
                not (dependency and scope == "source" or re.fullmatch(r"[^@\s]+@sha256:[0-9a-f]{64}", scope))):
            raise ValueError("Vulnerability exceptions require an immutable image or source scope")
        accepted_on, accepted_by = entry["accepted_on"], entry["accepted_by"]
        if not isinstance(accepted_on, str) or date.fromisoformat(accepted_on).isoformat() != accepted_on:
            raise ValueError("Vulnerability exceptions need an acceptance date (YYYY-MM-DD)")
        if not isinstance(accepted_by, str) or not re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+", accepted_by):
            raise ValueError("Vulnerability exceptions need an accepted_by email address")
        if "accepted_reason" in entry and (
                not isinstance(entry["accepted_reason"], str) or not entry["accepted_reason"].strip()):
            raise ValueError("An optional acceptance reason must be non-empty text")

        if "end_of_life_os" in entry:
            os_acceptance = entry["end_of_life_os"]
            if (not isinstance(os_acceptance, dict) or set(os_acceptance) != {"family", "version"} or
                    any(not isinstance(value, str) or not value.strip() for value in os_acceptance.values())):
                raise ValueError("OS acceptance requires a family and version")
            key = (scope, "EOSL", os_acceptance["family"], os_acceptance["version"])
            if key in exceptions:
                raise ValueError(f"Duplicate image OS exception: {scope} {key[2]} {key[3]}")
            exceptions[key] = {**os_acceptance, "scope": scope, "accepted_on": accepted_on, "accepted_by": accepted_by}

        identity = ()
        if dependency:
            if any(not isinstance(entry[field], str) or not entry[field].strip() for field in dependency_fields):
                raise ValueError("Incomplete dependency exception")
            if not re.fullmatch(r"[0-9a-f]{64}", entry["dependencies_sha256"]):
                raise ValueError("Invalid dependency exception checksum")
            identity = tuple(entry[field] for field in dependency_fields)
        for advisory in advisories:
            if not isinstance(advisory, str) or not ADVISORY.fullmatch(advisory):
                raise ValueError("Invalid vulnerability advisory identifier")
            key = (scope, severity, advisory, *identity)
            if key in exceptions:
                raise ValueError(f"Duplicate vulnerability exception: {scope} {severity} {advisory}")
            exceptions[key] = entry
    return exceptions


def dependency_checksum(scope, report):
    # Bind reviews to dependencies, not report paths or the future release commit.
    packages = sorted(json.dumps({
        "type": result.get("Type"), "class": result.get("Class"),
        "purl": (package.get("Identifier") or {}).get("PURL"),
        **{key: package.get(key) for key in ("Name", "Version", "Epoch", "Release", "Arch",
                                           "SrcName", "SrcVersion", "SrcEpoch", "SrcRelease")},
    }, sort_keys=True) for result in report.get("Results") or [] for package in result.get("Packages") or [])
    os_info = report.get("Metadata", {}).get("OS") or {}
    identity = {"scope": scope, "packages": packages,
                "os": {key: os_info.get(key) for key in ("Family", "Name")}}
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


def verify_scan_policy(summary, reports, images, today=None):
    policy = VULNERABILITY_EXCEPTIONS.read_bytes()
    if summary["files"].get(VULNERABILITY_EXCEPTIONS.name) != hashlib.sha256(policy).hexdigest():
        raise ValueError("Vulnerability exception policy changed; rescan the candidate")
    exceptions = parse_vulnerability_exceptions(policy)
    today = today or datetime.now(UTC).date()
    targets = [("source", "source")] + [(label, image["immutable"]) for label, image in image_scopes(images)]
    for label, scope in targets:
        data = json.loads((reports / f"{label}.json").read_text())
        if assess(data, scope, exceptions, today)["blocking"]:
            raise ValueError(f"Unaccepted findings remain: {label}")


class UnsupportedImageOS(ValueError):
    """Keep package findings visible when the OS itself blocks release."""

    def __init__(self, os_info, assessment):
        super().__init__(f"Image OS has reached end of support: {os_info['Family']} {os_info['Name']}")
        self.assessment = assessment


def assess(report, scope="source", exceptions=None, today=None):
    results = report.get("Results") or []
    packages = [package for result in results for package in result.get("Packages") or []]
    if not packages:
        raise ValueError("Missing dependency inventory")
    os_info = report.get("Metadata", {}).get("OS") or {}
    if scope != "source":
        if os_info and (not os_info.get("Family") or not os_info.get("Name") or not any(
                result.get("Class") == "os-pkgs" and result.get("Packages") for result in results)):
            raise ValueError("Missing image OS package inventory")
        go_packages = [package for result in results if result.get("Type") == "gobinary"
                       for package in result.get("Packages") or []]
        if go_packages and not any(package.get("Name") == "stdlib" and package.get("Version") for package in go_packages):
            raise ValueError("Missing Go standard library inventory")
        # Scratch provider images may contain Go packages without an OS database.
        if not os_info and not any(result.get("Type") == "gobinary" for result in results):
            raise ValueError("Image has neither OS nor Go runtime inventory")
    today = today or datetime.now(UTC).date()
    exceptions = exceptions or {}
    digest = dependency_checksum(scope, report)
    assessment = {"packages": len(packages), "dependencies_sha256": digest,
                  "blocking": [], "accepted": [], "unfixed_high": []}
    for result in results:
        for vulnerability in result.get("Vulnerabilities") or []:
            severity = vulnerability["Severity"]
            if severity not in ("HIGH", "CRITICAL"):
                continue
            finding = {**vulnerability, "Target": result.get("Target", "")}
            has_fix = bool((finding.get("FixedVersion") or "").strip())
            key = (scope, severity, finding["VulnerabilityID"])
            if severity == "HIGH" and not has_fix:
                # An unfixed HIGH requires the exact package and dependency inventory.
                assessment["unfixed_high"].append(finding)
                key += (digest, finding.get("PkgName"), finding.get("InstalledVersion"))
            entry = exceptions.get(key)
            if (entry and date.fromisoformat(entry["accepted_on"]) <= today and
                    (not has_fix or entry.get("accepted_reason"))):
                assessment["accepted"].append({**finding, "exception": entry})
            else:
                assessment["blocking"].append(finding)
    if scope != "source" and os_info.get("EOSL"):
        entry = exceptions.get((scope, "EOSL", os_info["Family"], os_info["Name"]))
        if not entry or date.fromisoformat(entry["accepted_on"]) > today:
            raise UnsupportedImageOS(os_info, assessment)
        assessment["accepted_os"] = entry
    return assessment


def write_scan_summary(reports, summary):
    scopes = summary["scopes"]
    labels = {f"external-{index:02d}": (item["declared"].split("@")[0], item["usage"])
              for index, item in enumerate(summary.get("external_components", []))}
    labels["source"] = ("Source dependencies", "source")
    advisory = summary.get("scope") == "test"
    result = "PASS" if summary["passed"] else "REVIEW" if advisory and not summary["errors"] else "FAIL"
    column = "Policy findings" if advisory else "Blocking"
    lines = ["# Security scan", "", "Scope: " + summary.get("scope", "production"), "",
             "Result: **" + result + "**" + (" (advisory)" if result == "REVIEW" else ""), "",
             "Counts are package occurrences. The first two counts already include unfixed HIGH findings.", "",
             f"| Image or source | Use | {column} | Accepted | Unfixed HIGH |", "| --- | --- | ---: | ---: | ---: |"]
    for scope, assessment in scopes.items():
        label, usage = labels.get(scope, (scope, "unknown"))
        lines.append(f"| `{label}` | {usage} | {len(assessment['blocking'])} | "
                     f"{len(assessment.get('accepted', []))} | {len(assessment['unfixed_high'])} |")
    totals = [sum(len(value.get(key, [])) for value in scopes.values())
              for key in ("blocking", "accepted", "unfixed_high")]
    lines.append(f"| **Total** | | **{totals[0]}** | **{totals[1]}** | **{totals[2]}** |")
    if findings := summary.get("test_audit_findings"):
        lines.extend(["", "## Python audit advisories", "",
                      *[f"- `{path}` has {count} advisory occurrence(s)."
                        for path, count in findings.items()]])
    accepted_os = [item["accepted_os"] for item in scopes.values() if "accepted_os" in item]
    if accepted_os:
        lines.extend(["", "## Accepted OS end of support", "",
                      *[f"- `{entry['scope']}` ({entry['family']} {entry['version']})"
                        for entry in accepted_os]])
    if summary["errors"]:
        lines.extend(["", "## Errors", "", *["- " + error for error in summary["errors"]]])
    lines.extend(["", "See scan-summary.json and the scope reports for immutable digests, findings, checksums, and acceptance details."])
    (reports / "summary.md").write_text("\n".join(lines) + "\n")


def scan(candidate, reports, allow_dirty=False, scope="production"):
    reports.mkdir(parents=True, exist_ok=False)
    summary = {"passed": False, "manifest_sha256": "", "scope": scope,
               "scopes": {}, "errors": [], "scanned_at": datetime.now(UTC).isoformat()}
    try:
        exceptions = {}
        today = datetime.now(UTC).date()
        if scope == "production":
            policy = VULNERABILITY_EXCEPTIONS.read_bytes()
            (reports / VULNERABILITY_EXCEPTIONS.name).write_bytes(policy)
            exceptions = parse_vulnerability_exceptions(policy)
        summary["manifest_sha256"] = checksum(candidate / "security-manifest.json")
        manifest = verify(candidate, allow_dirty=allow_dirty)
        if manifest.get("scope") != scope:
            raise ValueError("Candidate and scan scopes do not match")
        summary.update(version=manifest["version"], commit=manifest["commit"],
                       package_digests={name: item["image_digest"] for name, item in manifest["packages"].items()})
        shutil.copyfile(candidate / "security-manifest.json", reports / "security-manifest.json")
        with tempfile.TemporaryDirectory(prefix="storage-scan-") as temporary:
            source = Path(temporary) / "source"
            unpack_source(candidate / "source.tar.gz", source)
            for backend, item in manifest["packages"].items():
                check_package(candidate / item["file"], source, backend, manifest["version"])
            images = json.loads((candidate / "external-components.json").read_text())
            runtime = set(external_images(source, "production"))
            expected = set(external_images(source, scope))
            declared = {item["declared"] for item in images}
            mismatches = {
                "missing": sorted(expected - declared),
                "unexpected": sorted(declared - expected),
                "wrong usage": sorted(item["declared"] for item in images
                                      if item.get("usage") != ("runtime" if item["declared"] in runtime else "test")),
            }
            if any(mismatches.values()):
                detail = "; ".join(f"{name}: {', '.join(values)}" for name, values in mismatches.items() if values)
                raise ValueError(f"External image inventory does not match source usage ({detail})")
            if len(images) != len(declared):
                raise ValueError("Duplicate declared images in the external inventory")
            for item in images:
                if immutable_image(item["declared"]) != item["immutable"]:
                    raise ValueError(f"External image digest does not match the declared pin: {item['declared']}")
            summary["external_components"] = images
            shutil.copyfile(candidate / "external-components.json", reports / "external-components.json")
            locks = LOCKFILES if scope == "production" else TEST_LOCKFILES
            # Scan the group exports; the shared uv lock also contains test-only dependencies.
            source_args = (["fs", "--skip-dirs", str(source / "tests"),
                            "--skip-files", str(source / "uv.lock"), str(source)] if scope == "production"
                           else ["fs", str(source / "tests")])
            targets = [("source", source_args, "source")] + [
                (label, ["image", "--image-src", "remote", "--platform", "linux/amd64", item["immutable"]], item["immutable"])
                for label, item in image_scopes(images, scope)]
            for label, arguments, finding_scope in targets:
                try:
                    report = reports / f"{label}.json"
                    print(f"Scanning {label}", flush=True)
                    scan_command([tool("trivy"), *arguments, "--config", "/dev/null", "--ignorefile", "/dev/null",
                         "--cache-dir", ROOT / "build/trivy-cache", "--no-progress",
                         "--scanners", "vuln", "--list-all-pkgs",
                         "--format", "json", "--output", report, "--exit-code", "0", "--timeout", "15m"],
                         reports / f"{label}.log")
                    data = json.loads(report.read_text())
                    run([tool("trivy"), "convert", "--format", "cyclonedx", "--output",
                         reports / f"{label}.cdx.json", report])
                    sbom = json.loads((reports / f"{label}.cdx.json").read_text())
                    if sbom.get("bomFormat") != "CycloneDX" or not sbom.get("components"):
                        raise ValueError("Missing CycloneDX dependency inventory")
                    sbom.setdefault("metadata", {}).setdefault("properties", []).extend([
                        {"name": "versioneer.at/source-commit", "value": manifest["commit"]},
                        {"name": "versioneer.at/manifest-sha256", "value": summary["manifest_sha256"]},
                        {"name": "versioneer.at/scan-scope", "value": label},
                    ])
                    write_json(reports / f"{label}.cdx.json", sbom)
                    assessment = assess(data, finding_scope, exceptions, today)
                    if label == "source":
                        for name in locks:
                            suffix = name if scope == "production" else name.removeprefix("tests/")
                            if not any(item.get("Target", "").endswith(suffix) and item.get("Packages")
                                       for item in data.get("Results", [])):
                                raise ValueError(f"Missing source dependency inventory: {name}")
                    summary["scopes"][label] = assessment
                except UnsupportedImageOS as error:
                    summary["scopes"][label] = error.assessment
                    summary["errors"].append(f"{label} ({finding_scope}): {error}")
                except (ValueError, OSError, subprocess.CalledProcessError) as error:
                    summary["errors"].append(f"{label}: {error}")
            if scope == "production" and check_secrets(source, reports):
                summary["errors"].append("Unresolved secret findings or scanner error")
            for name in locks:
                label = name.replace("/", "-")
                report = reports / f"{label}.json"
                result = subprocess.run([sys.executable, "-m", "pip_audit", "--disable-pip", "--require-hashes",
                                         "--cache-dir", str(ROOT / "build/pip-audit-cache"),
                                         "-r", str(source / name), "--format", "json", "--output", str(report)],
                                        stdout=subprocess.DEVNULL)
                if not report.is_file():
                    summary["errors"].append(f"Missing native dependency audit report: {name}")
                    continue
                audit = json.loads(report.read_text())
                dependencies = audit.get("dependencies") if isinstance(audit, dict) else None
                if not isinstance(dependencies, list) or not dependencies or any(
                        not isinstance(item, dict) or not isinstance(item.get("vulns"), list) or item.get("skip_reason")
                        for item in dependencies):
                    summary["errors"].append(f"Missing native dependency inventory: {name}")
                    continue
                findings = sum(len(item["vulns"]) for item in dependencies)
                if result.returncode != int(bool(findings)):
                    summary["errors"].append(f"Python audit exit status does not match the report: {name}")
                elif scope == "test" and findings:
                    summary.setdefault("test_audit_findings", {})[name] = findings
                elif findings:
                    summary["errors"].append(f"Python audit failed: {name}")
        summary["scanner"] = json.loads(run([tool("trivy"), "--cache-dir", ROOT / "build/trivy-cache", "--version", "--format", "json"],
                                           capture_output=True, text=True).stdout)
        summary["tools"] = {name: spec["version"] for name, spec in
                            json.loads((ROOT / "scripts/tools.json").read_text()).items()}
        summary["pip_audit"] = run([sys.executable, "-m", "pip_audit", "--version"], capture_output=True, text=True).stdout.strip()
        summary["passed"] = not summary["errors"] and not summary.get("test_audit_findings") and not any(
            value["blocking"] for value in summary["scopes"].values())
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as error:
        summary["errors"].append(str(error))
    finally:
        write_scan_summary(reports, summary)
        summary["files"] = {path.name: checksum(path) for path in sorted(reports.iterdir())
                            if path.is_file() and path.name != "scan-summary.json"}
        write_json(reports / "scan-summary.json", summary)
    print(json.dumps({"passed": summary["passed"], "errors": summary["errors"],
                      "blocking": {name: len(value["blocking"]) for name, value in summary["scopes"].items()},
                      "accepted": {name: len(value["accepted"]) for name, value in summary["scopes"].items()}}))
    return int(bool(summary["errors"]) if scope == "test" else not summary["passed"])


def check_files(source, reports):
    reports.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="storage-files-") as temporary:
        snapshot = Path(temporary)
        for path in source_paths(source):
            target = snapshot / path
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / path, target)
        return check_secrets(snapshot, reports)


def secret_is_fixture(finding, source, exceptions):
    relative = Path(finding["File"]).relative_to(source)
    rule = exceptions.get(relative.as_posix(), {})
    return (finding["RuleID"] in rule.get("rules", []) and
            rule.get("sha256") == checksum(source / relative))


def check_secrets(source, reports):
    result = subprocess.run([str(tool("gitleaks")), "dir", str(source), "--redact", "--report-format", "json",
                             "--report-path", str(reports / "secrets.json")])
    if result.returncode not in (0, 1) or not (reports / "secrets.json").is_file():
        return 1
    exceptions = json.loads((source / "scripts/secret-fixtures.json").read_text())
    findings = json.loads((reports / "secrets.json").read_text())
    unresolved = [finding for finding in findings if not secret_is_fixture(finding, source, exceptions)]
    write_json(reports / "secret-assessment.json", {"unresolved": len(unresolved),
               "reviewed_fixture_matches": len(findings) - len(unresolved)})
    print(f"Secret scan: {len(unresolved)} unresolved matches; {len(findings) - len(unresolved)} reviewed fixture matches")
    return 1 if unresolved else 0


def select_releases(releases, tags=""):
    releases = [item for item in releases if not item.get("draft") and VERSION.fullmatch(item["tag_name"])]
    by_tag = {item["tag_name"]: item for item in releases}
    if tags.strip():
        selected = list(dict.fromkeys(tag.strip() for tag in tags.split(",")))
        if any(tag not in by_tag for tag in selected):
            raise ValueError("Unknown or unpublished release tag")
    else:
        def base(tag):
            return tuple(map(int, VERSION.fullmatch(tag).groups()[:3]))
        stable = [tag for tag in by_tag if "-" not in tag and not by_tag[tag].get("prerelease")]
        latest = max(stable, key=base) if stable else None
        selected = [latest] if latest else []
        candidates = [tag for tag in by_tag if "-rc." in tag and
                      (not latest or base(tag) > base(latest))]
        if candidates:
            selected.append(max(candidates, key=lambda tag: (*base(tag), int(tag.rsplit(".", 1)[1]))))
    if not selected:
        raise ValueError("No published release evidence exists; publish a release before scheduled scans")
    return {"include": [{"tag": tag} for tag in selected]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prepare_parser = sub.add_parser("prepare")
    prepare_parser.add_argument("--source", type=Path, default=ROOT)
    prepare_parser.add_argument("--version", required=True)
    prepare_parser.add_argument("--commit", required=True)
    for name in ("prepare", "scan", "verify"):
        child = prepare_parser if name == "prepare" else sub.add_parser(name)
        child.add_argument("--candidate", type=Path, default=ROOT / "build/candidate")
        child.add_argument("--allow-dirty", action="store_true")
        if name != "prepare":
            child.add_argument("--reports", type=Path, default=ROOT / "build/security")
        if name in {"prepare", "scan"}:
            child.add_argument("--scope", choices=("production", "test"), default="production")
    releases = sub.add_parser("releases")
    releases.add_argument("--tags", default="")
    files = sub.add_parser("files")
    files.add_argument("--source", type=Path, default=ROOT)
    files.add_argument("--reports", type=Path, default=ROOT / "build/file-security")
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args.source.resolve(), args.candidate.resolve(), args.version, args.commit, args.allow_dirty, args.scope)
    elif args.command == "scan":
        return scan(args.candidate.resolve(), args.reports.resolve(), args.allow_dirty, args.scope)
    elif args.command == "verify":
        verify(args.candidate.resolve(), args.reports.resolve(), allow_dirty=args.allow_dirty)
    elif args.command == "files":
        return check_files(args.source.resolve(), args.reports.resolve())
    else:
        data = json.load(sys.stdin)
        if data and isinstance(data[0], list):
            data = [item for page in data for item in page]
        print(json.dumps(select_releases(data, args.tags)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
