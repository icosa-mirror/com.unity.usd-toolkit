#!/usr/bin/env python3
"""Fetch and verify the immutable OpenUSD SDK input for the Icosa native profile."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import zipfile

HERE = Path(__file__).resolve().parent
LOCK = json.loads((HERE / "sdk-lock.json").read_text(encoding="utf-8"))


# Keep the legacy SDK usable until replacement archives have been verified.
SUPPORTED_PROFILES = {
    ("icosaUsd_v0_1", "ICOSA_USD_PLUGINPATH"),
    ("pxrInternal_v0_27_2", "PXR_PLUGINPATH_NAME"),
}
if (LOCK["usd_internal_namespace"], LOCK["plugin_path_variable"]) not in SUPPORTED_PROFILES:
    raise RuntimeError("Unsupported OpenUSD namespace and plugin path variable in SDK lock")


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def input_data(target, artifact):
    pin = LOCK["targets"][target]
    if sha256(artifact) != pin["artifact_sha256"]:
        raise RuntimeError("SDK artifact ZIP does not match its pinned SHA-256")
    archive_name = f"openusd-sdk-{target}.tar.gz"
    with zipfile.ZipFile(artifact) as bundle:
        wanted = {archive_name, f"{archive_name}.sha256", "sdk-manifest.json", "sdk-validation.json"}
        if set(bundle.namelist()) != wanted or len(bundle.namelist()) != len(wanted):
            raise RuntimeError("Unexpected SDK artifact entries")
        manifest_bytes = bundle.read("sdk-manifest.json")
        manifest = json.loads(manifest_bytes)
        validation = json.loads(bundle.read("sdk-validation.json"))
        archive_hash, filename = bundle.read(f"{archive_name}.sha256").decode("utf-8").split()
    if filename != archive_name or len(archive_hash) != 64:
        raise RuntimeError("Invalid SDK archive checksum record")
    for record in (manifest, validation):
        if record.get("source") != LOCK["source"] or record.get("target") != target or record.get("dirty") is not False:
            raise RuntimeError("SDK source/target/clean-source identity does not match the lock")
    if validation.get("archive_sha256") != archive_hash or validation.get("relocated_consumer_compile_link") != "passed":
        raise RuntimeError("SDK has no matching successful relocated-consumer validation")
    for key in ("os", "architecture", "api", "ndk", "deployment_target", "sdk"):
        if key in pin and manifest["configuration"].get(key) != pin[key]:
            raise RuntimeError(f"SDK configuration mismatch: {key}")
    profile = manifest["profile"]
    if (profile.get("usd_linkage") != "static-monolithic" or profile.get("tbb_linkage") != "static" or
            profile.get("usd_internal_namespace") != LOCK["usd_internal_namespace"] or
            profile.get("plugin_path_variable") != LOCK["plugin_path_variable"] or
            any(profile.get(key) is not LOCK["format_plugins"] for key in ("draco", "alembic", "materialx"))):
        raise RuntimeError("Unexpected SDK build profile")
    return manifest_bytes, manifest, archive_name, archive_hash


def verify(target, artifact, sdk, source_root):
    manifest_bytes, manifest, _, _ = input_data(target, artifact)
    if (sdk / "sdk-manifest.json").read_bytes() != manifest_bytes:
        raise RuntimeError("Extracted SDK manifest differs from the pinned artifact")
    actual = {p.relative_to(sdk).as_posix() for p in sdk.rglob("*") if p.is_file()}
    expected = {entry["path"] for entry in manifest["files"]} | {"sdk-manifest.json"}
    if actual != expected or len(expected) != len(manifest["files"]) + 1:
        raise RuntimeError("SDK file inventory changed")
    for entry in manifest["files"]:
        path = (sdk / entry["path"]).resolve()
        if not path.is_relative_to(sdk.resolve()) or path.stat().st_size != entry["size"] or sha256(path) != entry["sha256"]:
            raise RuntimeError(f"SDK file changed or escaped its root: {entry['path']}")
    if source_root:
        for name, expected_blob in manifest["source_inputs"].items():
            blob = subprocess.check_output(["git", "-C", str(source_root), "rev-parse", f"HEAD:{name}"], text=True).strip()
            if blob != expected_blob:
                raise RuntimeError(f"OpenUSD source tree does not match the SDK: {name}")
        changes = subprocess.check_output(["git", "-C", str(source_root), "diff", "--name-only", "HEAD", "--",
                                          *manifest["source_inputs"]], text=True).strip()
        if changes:
            raise RuntimeError("OpenUSD source inputs have local changes")
    print(f"[ToolkitSDK] {target}: pinned artifact, SDK inventory and source inputs verified", flush=True)
    return manifest


def fetch(target, cache):
    cache.mkdir(parents=True, exist_ok=True)
    artifact = cache / "artifact.zip"
    if not artifact.is_file() or sha256(artifact) != LOCK["targets"][target]["artifact_sha256"]:
        temporary = cache / "artifact.download"
        with temporary.open("wb") as output, (cache / "download.log").open("w", encoding="utf-8") as log:
            subprocess.run(["gh", "api", f"repos/{LOCK['repository']}/actions/artifacts/{LOCK['targets'][target]['artifact_id']}/zip"],
                           stdout=output, stderr=log, check=True)
        if sha256(temporary) != LOCK["targets"][target]["artifact_sha256"]:
            raise RuntimeError("Downloaded SDK artifact ZIP does not match its pinned SHA-256")
        temporary.replace(artifact)
    _, _, archive_name, archive_hash = input_data(target, artifact)
    archive = cache / archive_name
    with zipfile.ZipFile(artifact) as bundle, bundle.open(archive_name) as input_stream, archive.open("wb") as output:
        shutil.copyfileobj(input_stream, output)
    if sha256(archive) != archive_hash:
        raise RuntimeError("SDK tar archive checksum mismatch")
    sdk = (cache / "sdk").resolve()
    if not sdk.is_relative_to(cache.resolve()) or sdk == cache.resolve():
        raise RuntimeError("Unsafe SDK extraction directory")
    if sdk.exists():
        shutil.rmtree(sdk)
    sdk.mkdir()
    with tarfile.open(archive, "r:gz") as bundle:
        seen = set()
        for entry in bundle.getmembers():
            if (not entry.isfile() or entry.name in seen or
                    not (sdk / entry.name).resolve().is_relative_to(sdk)):
                raise RuntimeError(f"Unsafe SDK archive entry: {entry.name}")
            seen.add(entry.name)
        bundle.extractall(sdk, filter="data")
    verify(target, artifact, sdk, None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("fetch", "verify"))
    parser.add_argument("--target", required=True, choices=LOCK["targets"])
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--artifact", type=Path)
    parser.add_argument("--sdk-root", type=Path)
    parser.add_argument("--source-root", type=Path)
    args = parser.parse_args()
    if args.command == "fetch":
        if not args.cache:
            parser.error("fetch requires --cache")
        fetch(args.target, args.cache.resolve())
    else:
        if not args.artifact or not args.sdk_root:
            parser.error("verify requires --artifact and --sdk-root")
        verify(args.target, args.artifact.resolve(), args.sdk_root.resolve(), args.source_root)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.SubprocessError, tarfile.TarError, zipfile.BadZipFile, KeyError, ValueError) as error:
        print(f"[ToolkitSDK] {error}", file=sys.stderr)
        sys.exit(1)