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
EXCEPTIONS = ROOT / "scripts/vulnerability-exceptions.json"
FINDING_FIELDS = ("Target", "VulnerabilityID", "PkgName", "InstalledVersion", "Severity", "FixedVersion")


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


def registry_digest(reference):
    for attempt in range(3):
        try:
            result = run([tool("crane"), "digest", "--platform", "linux/amd64", reference],
                         capture_output=True, text=True, timeout=90)
            digest = result.stdout.strip()
            if not DIGEST.fullmatch(digest):
                raise ValueError(f"Invalid external image digest: {reference}")
            return digest
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))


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
        for name in ("functions.yaml", "02-providers.yaml"):
            for document in yaml.safe_load_all((source / backend / "dependencies" / name).read_text()):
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
        if "@sha256:" not in reference:
            raise ValueError(f"Unpinned image: {reference}")
        resolved = registry_digest(reference)
        repository = reference.split("@")[0].rsplit(":", 1)[0]
        images.append({"declared": reference, "immutable": repository + "@" + resolved,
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
        required = {f"{scope}{suffix}" for scope in scopes for suffix in (".json", ".cdx.json")}
        required.update({"secrets.json", "secret-assessment.json", EXCEPTIONS.name})
        required.update(name.replace("/", "-") + ".json" for name in LOCKFILES)
        if not required <= summary.get("files", {}).keys() or scopes != summary["scopes"].keys():
            raise ValueError("Incomplete scan report or SBOM inventory")
        if summary.get("errors") or any(item["blocking"] or item.get("unreviewed_high") for item in summary["scopes"].values()):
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


def finding_identity(finding):
    return tuple(finding.get(key, "") or "" for key in FINDING_FIELDS)


def load_exceptions(path=None):
    policy = json.loads((path or EXCEPTIONS).read_text())
    if policy.get("schema") != 1 or not isinstance(policy.get("exceptions"), list):
        raise ValueError("Invalid vulnerability exception policy")
    fields = ("owner", "accepted_on", "expires_on", "tracking")
    if any(not isinstance(policy.get(key), str) or not policy[key].strip() for key in fields):
        raise ValueError("Incomplete vulnerability exception assessment")
    start, end = date.fromisoformat(policy["accepted_on"]), date.fromisoformat(policy["expires_on"])
    if not 0 < (end - start).days <= 31:
        raise ValueError("Exception periods must be at most 31 days")
    records = {}
    for item in policy["exceptions"]:
        reference = item.get("image", "")
        if not re.fullmatch(r"[^@\s]+@sha256:[0-9a-f]{64}", reference):
            raise ValueError("Exceptions require an immutable image")
        if reference in records:
            raise ValueError("Duplicate image exception")
        for key in ("reason", "mitigation", "declared"):
            if not isinstance(item.get(key), str) or not item[key].strip():
                raise ValueError("Incomplete image exception assessment")
        if not item.get("sources") or any(not isinstance(url, str) or not url.startswith("https://") for url in item["sources"]):
            raise ValueError("Image exceptions require upstream evidence")
        findings = item.get("findings")
        if not isinstance(findings, list):
            raise ValueError("Missing exception finding list")
        identities = set()
        for finding in findings:
            if (set(finding) != set(FINDING_FIELDS) or
                    any(not isinstance(finding[key], str) for key in FINDING_FIELDS) or
                    any(not finding[key].strip() for key in FINDING_FIELDS if key != "FixedVersion") or
                    finding["Severity"] not in {"HIGH", "CRITICAL"}):
                raise ValueError("Exceptions require an exact finding identity")
            identity = finding_identity(finding)
            if identity in identities:
                raise ValueError("Duplicate finding exception")
            identities.add(identity)
        os_info = item.get("unsupported_os")
        if os_info is not None and (not isinstance(os_info, dict) or set(os_info) != {"Family", "Name"} or
                                   any(not isinstance(value, str) or not value.strip() for value in os_info.values())):
            raise ValueError("Unsupported OS exceptions require an exact family and version")
        if not identities and os_info is None:
            raise ValueError("Empty image exception")
        metadata = {key: policy[key] for key in fields}
        metadata.update({key: item[key] for key in ("image", "declared", "reason", "mitigation", "sources")})
        records[reference] = {"metadata": metadata, "findings": identities, "unsupported_os": os_info}
    return records


def evaluate(report, reference, records, today=None):
    today = today or datetime.now(UTC).date()
    record = records.get(reference) if reference is not None else None
    active = bool(record and date.fromisoformat(record["metadata"]["accepted_on"]) <= today <
                  date.fromisoformat(record["metadata"]["expires_on"]))
    allowed_os = record["unsupported_os"] if active else None
    assessment = assess(report, image=reference is not None, permitted_os=allowed_os)
    result = {**assessment, "blocking": [], "accepted": [], "unreviewed_high": [], "accepted_os": []}
    if report.get("Metadata", {}).get("OS", {}).get("EOSL") and reference is not None:
        result["accepted_os"].append({"os": allowed_os, "exception": record["metadata"]})
    for category, rejected in (("blocking", "blocking"), ("unfixed_high", "unreviewed_high")):
        for finding in assessment[category]:
            if active and finding_identity(finding) in record["findings"]:
                result["accepted"].append({**finding, "exception": record["metadata"]})
            else:
                result[rejected].append(finding)
    return result


def verify_scan_policy(summary, reports, images, today=None):
    policy_hash = checksum(EXCEPTIONS)
    if (summary.get("exceptions_sha256") != policy_hash or summary["files"].get(EXCEPTIONS.name) != policy_hash):
        raise ValueError("Vulnerability exceptions changed; rescan the candidate")
    records = load_exceptions()
    targets = [("source", None)] + [(scope, image["immutable"]) for scope, image in image_scopes(images)]
    for scope, reference in targets:
        current = evaluate(json.loads((reports / f"{scope}.json").read_text()), reference, records, today)
        if current["blocking"] or current["unreviewed_high"]:
            raise ValueError(f"Blocking findings or expired exceptions: {scope}")


def assess(report, image=False, permitted_os=None):
    results = report.get("Results") or []
    packages = [package for result in results for package in result.get("Packages") or []]
    if not packages:
        raise ValueError("Missing dependency inventory")
    if image:
        os_info = report.get("Metadata", {}).get("OS") or {}
        if os_info.get("EOSL") and {key: os_info.get(key) for key in ("Family", "Name")} != permitted_os:
            raise ValueError("Image OS has reached end of support")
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
    vulnerabilities = [{**item, "Target": result.get("Target", "")} for result in results
                       for item in result.get("Vulnerabilities") or []]
    blocking = [item for item in vulnerabilities if item["Severity"] == "CRITICAL" or
                item["Severity"] == "HIGH" and (item.get("FixedVersion") or "").strip()]
    deferred = [item for item in vulnerabilities if item["Severity"] == "HIGH" and
                not (item.get("FixedVersion") or "").strip()]
    return {"packages": len(packages), "blocking": blocking, "unfixed_high": deferred}


def write_scan_summary(reports, summary):
    labels = {f"external-{index:02d}": (item["declared"].split("@")[0], item["usage"])
              for index, item in enumerate(summary.get("external_components", []))}
    labels["source"] = ("Source dependencies", "source")
    advisory = summary.get("scope") == "test"
    result = "PASS" if summary["passed"] else "REVIEW" if advisory and not summary["errors"] else "FAIL"
    lines = ["# Security scan", "", "Scope: " + summary.get("scope", "production"), "", "Result: **" + result + "**", "",
             "| Image or source | Use | Blocking | Accepted findings | Unfixed HIGH | Needs assessment | Accepted unsupported OS |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: |"]
    for scope, assessment in summary["scopes"].items():
        label, usage = labels.get(scope, (scope, "unknown"))
        lines.append(f"| `{label}` | {usage} | {len(assessment['blocking'])} | {len(assessment['accepted'])} | "
                     f"{len(assessment['unfixed_high'])} | {len(assessment.get('unreviewed_high', []))} | "
                     f"{len(assessment.get('accepted_os', []))} |")
    if summary["errors"]:
        lines.extend(["", "## Errors", "", *["- " + error for error in summary["errors"]]])
    expiries = sorted({item["exception"]["expires_on"] for value in summary["scopes"].values()
                       for item in value.get("accepted", []) + value.get("accepted_os", [])})
    if expiries:
        lines.extend(["", "Temporary exceptions expire on: " + ", ".join(expiries) + "."])
    lines.extend(["", "Counts are package occurrences. Accepted findings remain present. Full reports retain every severity.",
                  "See scan-summary.json for immutable digests, assessments, scanner data, and checksums."])
    (reports / "summary.md").write_text("\n".join(lines) + "\n")


def scan(candidate, reports, allow_dirty=False, scope="production"):
    reports.mkdir(parents=True, exist_ok=False)
    summary = {"passed": False, "manifest_sha256": "", "scope": scope,
               "scopes": {}, "errors": [], "scanned_at": datetime.now(UTC).isoformat()}
    try:
        records = load_exceptions() if scope == "production" else {}
        if scope == "production":
            shutil.copyfile(EXCEPTIONS, reports / EXCEPTIONS.name)
            summary["exceptions_sha256"] = checksum(EXCEPTIONS)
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
            if ({item["declared"] for item in images} != set(external_images(source, scope)) or
                    any(item.get("usage") != ("runtime" if item["declared"] in runtime else "test") for item in images)):
                raise ValueError("External image inventory does not match source usage")
            summary["external_components"] = images
            shutil.copyfile(candidate / "external-components.json", reports / "external-components.json")
            locks = LOCKFILES if scope == "production" else TEST_LOCKFILES
            # Scan the group exports; the shared uv lock also contains test-only dependencies.
            source_args = (["fs", "--skip-dirs", str(source / "tests"),
                            "--skip-files", str(source / "uv.lock"), str(source)] if scope == "production"
                           else ["fs", str(source / "tests")])
            targets = [("source", source_args, None)] + [
                (label, ["image", "--image-src", "remote", "--platform", "linux/amd64", item["immutable"]], item["immutable"])
                for label, item in image_scopes(images, scope)]
            for label, arguments, reference in targets:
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
                    assessment = evaluate(data, reference, records)
                    if label == "source":
                        for name in locks:
                            suffix = name if scope == "production" else name.removeprefix("tests/")
                            if not any(item.get("Target", "").endswith(suffix) and item.get("Packages")
                                       for item in data.get("Results", [])):
                                raise ValueError(f"Missing source dependency inventory: {name}")
                    summary["scopes"][label] = assessment
                except (ValueError, OSError, subprocess.CalledProcessError) as error:
                    summary["errors"].append(f"{label}: {error}")
            if scope == "production" and check_secrets(source, reports):
                summary["errors"].append("Unresolved secret findings or scanner error")
            for name in locks:
                label = name.replace("/", "-")
                result = subprocess.run([sys.executable, "-m", "pip_audit", "--disable-pip", "--require-hashes",
                                         "--cache-dir", str(ROOT / "build/pip-audit-cache"),
                                         "-r", str(source / name), "--format", "json", "--output", str(reports / f"{label}.json")],
                                        stdout=subprocess.DEVNULL)
                if result.returncode:
                    audit = json.loads((reports / f"{label}.json").read_text())
                    has_findings = any(item.get("vulns") for item in audit.get("dependencies", []))
                    if scope != "test" or result.returncode != 1 or not has_findings:
                        summary["errors"].append(f"Python audit failed: {name}")
        summary["scanner"] = json.loads(run([tool("trivy"), "--cache-dir", ROOT / "build/trivy-cache", "--version", "--format", "json"],
                                           capture_output=True, text=True).stdout)
        summary["tools"] = {name: spec["version"] for name, spec in
                            json.loads((ROOT / "scripts/tools.json").read_text()).items()}
        summary["pip_audit"] = run([sys.executable, "-m", "pip_audit", "--version"], capture_output=True, text=True).stdout.strip()
        summary["passed"] = not summary["errors"] and not any(
            value["blocking"] or value["unreviewed_high"] for value in summary["scopes"].values())
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        summary["errors"].append(str(error))
    finally:
        write_scan_summary(reports, summary)
        summary["files"] = {path.name: checksum(path) for path in sorted(reports.iterdir())
                            if path.is_file() and path.name != "scan-summary.json"}
        write_json(reports / "scan-summary.json", summary)
    print(json.dumps({"passed": summary["passed"], "errors": summary["errors"],
                      "blocking": {name: len(value["blocking"]) for name, value in summary["scopes"].items()},
                      "accepted": {name: len(value["accepted"]) for name, value in summary["scopes"].items()}}))
    return 0 if summary["passed"] else 1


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


def select_releases(releases, tags="", published_tags=()):
    drafts = {item["tag_name"] for item in releases if item.get("draft")}
    releases = [item for item in releases if not item.get("draft") and VERSION.fullmatch(item["tag_name"])]
    by_tag = {item["tag_name"]: item for item in releases}
    for tag in published_tags:
        if tag not in drafts and VERSION.fullmatch(tag):
            by_tag.setdefault(tag, {"tag_name": tag, "prerelease": "-" in tag})
    if tags.strip():
        selected = list(dict.fromkeys(tag.strip() for tag in tags.split(",")))
        if any(tag not in by_tag for tag in selected):
            raise ValueError("Unknown or unpublished release tag")
    else:
        def base(tag):
            return tuple(map(int, VERSION.fullmatch(tag).groups()[:3]))
        supported = list(by_tag)
        stable = [tag for tag in by_tag if "-" not in tag and not by_tag[tag].get("prerelease")]
        latest = max(stable, key=base) if stable else None
        selected = [latest] if latest in supported else []
        candidates = [tag for tag in supported if "-rc." in tag and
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
    releases.add_argument("--published-tags-file", type=Path)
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
        published = args.published_tags_file.read_text().splitlines() if args.published_tags_file else []
        print(json.dumps(select_releases(data, args.tags, published)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
