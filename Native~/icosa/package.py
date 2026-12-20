#!/usr/bin/env python3
"""Assemble one desktop Editor and cross-platform runtime UPM package from a coherent native CI matrix."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import uuid

from sdk import LOCK

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def entries(root):
    return [{"path": p.relative_to(root).as_posix(), "sha256": digest(p), "size": p.stat().st_size}
            for p in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix()) if p.is_file()]


def meta(relative, target=None):
    guid = uuid.uuid5(uuid.NAMESPACE_URL, f"https://github.com/icosa-mirror/com.unity.usd-toolkit/{relative}").hex
    header = f"fileFormatVersion: 2\nguid: {guid}\n"
    if target is None:
        importer = "MonoImporter" if relative.endswith(".cs") else "AssemblyDefinitionImporter" if relative.endswith(".asmdef") else "DefaultImporter"
        extra = "  serializedVersion: 2\n  defaultReferences: []\n  executionOrder: 0\n  icon: {instanceID: 0}\n" if importer == "MonoImporter" else ""
        return f"{header}{importer}:\n  externalObjects: {{}}\n{extra}  userData: \n  assetBundleName: \n  assetBundleVariant: \n"
    os_name = "macos" if target == "macos" else LOCK["targets"][target]["os"]
    cpu = "AnyCPU" if target == "macos" else "ARM64" if target == "android-arm64" else "x86_64"
    editor = os_name in ("windows", "linux", "macos")
    editor_os = {"windows": "Windows", "linux": "Linux", "macos": "OSX"}.get(os_name, "AnyOS")
    player = {"windows": "Win64", "linux": "Linux64", "macos": "OSXUniversal", "android": "Android"}[os_name]
    rows = []
    for name in ("Win", "Win64", "Linux64", "OSXUniversal", "Android", "iOS"):
        enabled = name == player
        rows.append(f"    {name}:\n      enabled: {int(enabled)}\n      settings:\n        CPU: {cpu if enabled else 'None'}")
    platforms = "\n".join(rows)
    return f"""{header}PluginImporter:
  externalObjects: {{}}
  serializedVersion: 3
  iconMap: {{}}
  executionOrder: {{}}
  defineConstraints: []
  isPreloaded: 0
  isOverridable: 1
  isExplicitlyReferenced: 0
  validateReferences: 1
  platformData:
    Any:
      enabled: 0
      settings: {{}}
    Editor:
      enabled: {int(editor)}
      settings:
        CPU: {cpu}
        DefaultValueInitialized: true
        OS: {editor_os}
{platforms}
  userData:
  assetBundleName:
  assetBundleVariant:
"""


def verify_inputs(artifacts, expected_source):
    found = {}
    for file in artifacts.rglob("native-manifest.json"):
        record = json.loads(file.read_text(encoding="utf-8"))
        target = record["target"]
        if target in found or target not in LOCK["targets"]:
            raise RuntimeError("Duplicate or unknown native target")
        if (record["toolkit_source"] != expected_source or record["sdk_source"] != LOCK["source"] or
                record["sdk_artifact_sha256"] != LOCK["targets"][target]["artifact_sha256"] or record["dirty"]):
            raise RuntimeError("Native source/SDK identity mismatch")
        if record["native_api"] != 18 or record["consumer_compile_link"] != "passed" or record["binary_inspection"] != "passed":
            raise RuntimeError("Native target did not pass its checks")
        if LOCK["targets"][target]["os"] in ("windows", "linux", "macos") and record["desktop_runtime"] != "passed":
            raise RuntimeError("Desktop runtime check did not pass")
        root = file.parent.resolve()
        expected = {entry["path"] for entry in record["files"]}
        actual = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()} - {"native-manifest.json"}
        if expected != actual or len(expected) != len(record["files"]):
            raise RuntimeError("Native artifact inventory changed")
        for entry in record["files"]:
            path = (root / entry["path"]).resolve()
            if not path.is_relative_to(root) or digest(path) != entry["sha256"]:
                raise RuntimeError(f"Native artifact checksum/path mismatch: {entry['path']}")
        if digest(root / record["library"]) != record["library_sha256"]:
            raise RuntimeError("Native library differs from its manifest")
        found[target] = (record, root)
    if set(found) != set(LOCK["targets"]):
        raise RuntimeError(f"Missing native targets: {sorted(set(LOCK['targets']) - set(found))}")
    return found


def generated_profile(build_id, manifest_hash):
    return f"""namespace Unity.USDToolkit
{{
    internal static class UsdRuntimeBuildProfile
    {{
        internal static readonly bool IsAssembled = true;
        internal const string PackageName = "org.icosa.usd-toolkit";
        internal const string PluginPathVariable = "{LOCK['plugin_path_variable']}";
        internal const string BuildId = "{build_id}";
        internal const string ManifestSha256 = "{manifest_hash}";
        internal const string ExpectedOpenUsdVersion = "0.27.2";
        internal const int ExpectedNativeApi = 18;
    }}
}}
"""


def editor_contents(source):
    # Only the legacy SDK needs the optional format importers suppressed.
    if source.name == "Unity.USDToolkit.Editor.asmdef" and not LOCK["format_plugins"]:
        assembly = json.loads(source.read_text(encoding="utf-8"))
        assembly["versionDefines"].append({
            "name": "org.icosa.usd-toolkit", "expression": "", "define": "USD_TOOLKIT_NO_FORMAT_PLUGINS"
        })
        return f"{json.dumps(assembly, indent=2)}\n".encode()
    return source.read_bytes()


def copy_editor(package):
    # Preserve the upstream importer GUIDs and Recorder's optional assembly.
    shutil.copy2(REPO / "Editor.meta", package)
    shutil.copytree(REPO / "Editor", package / "Editor", ignore=shutil.ignore_patterns("__pycache__"))
    assembly = Path("Editor/Unity.USDToolkit.Editor.asmdef")
    (package / assembly).write_bytes(editor_contents(REPO / assembly))


def assemble(args):
    native = verify_inputs(args.artifacts.resolve(), args.expected_source)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    package = output / "package"
    if package.exists():
        if not package.resolve().is_relative_to(output):
            raise RuntimeError("Unsafe package output")
        shutil.rmtree(package)
    package.mkdir()
    shutil.copytree(REPO / "Runtime", package / "Runtime", ignore=shutil.ignore_patterns("Plugins", "Plugins.meta", "__pycache__"))
    copy_editor(package)
    shutil.copy2(REPO / "LICENSE.md", package)
    notices = package / "ThirdPartyNotices~"
    if (REPO / "ThirdPartyNotices~/licenses").exists():
        shutil.copytree(REPO / "ThirdPartyNotices~/licenses", notices / "upstream-licenses")
    for _, root in native.values():
        for file in (root / "notices").rglob("*"):
            if not file.is_file():
                continue
            dest = notices / file.relative_to(root / "notices")
            # Notices retain their original encoding; only checkout EOL differences are normalized.
            contents = file.read_bytes().replace(b"\r\n", b"\n")
            if dest.exists() and dest.read_bytes() != contents:
                raise RuntimeError(f"Conflicting dependency notice: {dest.name}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(contents)
    resources = package / "NativeResources~/Runtime/resources"
    reference = native["windows-x64"][1] / "resources"
    wanted = entries(reference)
    for _, root in native.values():
        if entries(root / "resources") != wanted:
            raise RuntimeError("Native schema resources differ across targets")
    shutil.copytree(reference, resources)
    targets = []
    plugins = {}
    def add_target(target, paths, cxx_hash=""):
        files = []
        for role, src, relative in paths:
            dest = package / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            files.append({"role": role, "path": relative, "sha256": digest(dest), "size": dest.stat().st_size})
        targets.append({"target": target, "library": Path(paths[0][2]).name, "files": files, "cxxRuntimeSha256": cxx_hash})
    for target, folder in (("windows-x64", "Windows/x86_64"), ("linux-x64", "Linux/x86_64"),
                           ("android-arm64", "Android/arm64-v8a"), ("android-x64", "Android/x86_64")):
        record, root = native[target]
        relative = f"Runtime/Plugins/{folder}/{record['library']}"
        cxx = digest(root / "runtime/libc++_shared.so") if target.startswith("android-") else ""
        add_target(target, [("wrapper", root / record["library"], relative)], cxx)
        plugins[relative] = target
    mac = package / "Runtime/Plugins/macOS/UnityUSDToolkitNative.dylib"
    mac.parent.mkdir(parents=True, exist_ok=True)
    inputs = [native[target][1] / native[target][0]["library"] for target in ("macos-arm64", "macos-x64")]
    subprocess.run(["xcrun", "lipo", "-create", *map(str, inputs), "-output", str(mac)], check=True)
    subprocess.run(["xcrun", "lipo", str(mac), "-verify_arch", "arm64", "x86_64"], check=True)
    for arch, original in zip(("arm64", "x86_64"), inputs):
        thin = output / f"verify-macos-{arch}.dylib"
        subprocess.run(["xcrun", "lipo", str(mac), "-thin", arch, "-output", str(thin)], check=True)
        if digest(thin) != digest(original):
            raise RuntimeError("Universal macOS slice differs from its tested input")
        thin.unlink()
    relative = mac.relative_to(package).as_posix()
    targets.append({"target": "macos", "library": mac.name, "files": [{"role": "wrapper", "path": relative, "sha256": digest(mac), "size": mac.stat().st_size}], "cxxRuntimeSha256": ""})
    plugins[relative] = "macos"
    for target in ("ios-arm64", "ios-simulator-arm64"):
        record, root = native[target]
        files = [("wrapper", root / record["library"], f"NativeResources~/Native/{target}/{record['library']}")]
        roles = {"libusd_m.a": "core", "libtbb.a": "tbb"}
        for archive in sorted((root / "static-dependencies").glob("*.a")):
            files.append((roles.get(archive.name, "format"), archive,
                          f"NativeResources~/Native/{target}/{archive.name}"))
        add_target(target, files)
    identity = {"schema": 1, "source": args.expected_source, "sdkSource": LOCK["source"], "resources": wanted,
                "targets": sorted(targets, key=lambda target: target["target"])}
    build_id = hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    manifest = dict(identity, buildId=build_id)
    manifest_path = package / "NativeResources~/Runtime/payload-manifest.json"
    write_json(manifest_path, manifest)
    (package / "Runtime/Portable/UsdRuntimeBuildProfile.g.cs").write_text(generated_profile(build_id, digest(manifest_path)), encoding="utf-8", newline="\n")
    info = json.loads((REPO / "package.json").read_text(encoding="utf-8"))
    info["version"] = f"{info['version']}.g{args.expected_source[:12]}"
    info["author"] = {"name": "Icosa", "url": "https://github.com/icosa-mirror/com.unity.usd-toolkit"}
    write_json(package / "package.json", info)
    documentation = package / "Documentation~"
    documentation.mkdir()
    guide = (HERE / "PACKAGE.md").read_text(encoding="utf-8")
    state = "enabled" if LOCK["format_plugins"] else "disabled"
    (documentation / "index.md").write_text(
        f"{guide}\nAlembic, Draco and MaterialX in this build are **{state}**.\n", encoding="utf-8", newline="\n")
    for path in sorted(package.rglob("*")):
        if any(part.endswith("~") for part in path.relative_to(package).parts) or path.suffix == ".meta":
            continue
        relative = path.relative_to(package).as_posix()
        metadata = path.with_name(f"{path.name}.meta")
        if relative in plugins or not metadata.exists():
            if path.is_dir():
                guid = uuid.uuid5(uuid.NAMESPACE_URL, f"https://github.com/icosa-mirror/com.unity.usd-toolkit/{relative}").hex
                metadata.write_text(f"fileFormatVersion: 2\nguid: {guid}\nfolderAsset: yes\nDefaultImporter:\n  externalObjects: {{}}\n", encoding="utf-8", newline="\n")
            else:
                metadata.write_text(meta(relative, plugins.get(relative)), encoding="utf-8", newline="\n")
    inventory = entries(package)
    archive = output / f"{info['name']}-{info['version']}.tgz"
    with archive.open("wb") as raw:
        with gzip.GzipFile(fileobj=raw, filename="", mode="wb", mtime=0, compresslevel=6) as compressed:
            with tarfile.open(fileobj=compressed, mode="w") as bundle:
                for entry in inventory:
                    path = package / entry["path"]
                    item = bundle.gettarinfo(str(path), arcname=f"package/{entry['path']}")
                    item.uid = item.gid = item.mtime = 0
                    item.uname = item.gname = ""
                    with path.open("rb") as data:
                        bundle.addfile(item, data)
    archive_hash = digest(archive)
    (output / f"{archive.name}.sha256").write_text(f"{archive_hash}  {archive.name}\n", encoding="utf-8")
    validation = {"source": args.expected_source, "sdk_source": LOCK["source"], "build_id": build_id,
                  "package": info["name"], "version": info["version"], "archive": archive.name,
                  "archive_sha256": archive_hash, "bytes": archive.stat().st_size,
                  "native_targets": sorted(native), "packaged_targets": [target["target"] for target in manifest["targets"]],
                  "manifest_sha256": digest(manifest_path), "files": inventory,
                  "unity_editor": "not-run", "player_build": "not-run", "mobile_execution": "not-run"}
    write_json(output / "package-manifest.json", validation)
    verify_archive(archive)
    print(f"[ToolkitPackage] assembled and verified {archive.name}; {archive.stat().st_size} bytes; all eight native inputs coherent")


def verify_archive(archive):
    with tarfile.open(archive, "r:gz") as bundle:
        members = bundle.getmembers()
        names = [member.name for member in members]
        if len(set(names)) != len(names) or any(not member.isfile() or not member.name.startswith("package/") or ".." in Path(member.name).parts for member in members):
            raise RuntimeError("Invalid UPM archive entries")
        info = json.load(bundle.extractfile("package/package.json"))
        if info["name"] != "org.icosa.usd-toolkit" or info["unity"] != "6000.6" or info["samples"]:
            raise RuntimeError("Unexpected portable package identity or authoring samples")
        manifest_bytes = bundle.extractfile("package/NativeResources~/Runtime/payload-manifest.json").read()
        manifest = json.loads(manifest_bytes)
        profile = bundle.extractfile("package/Runtime/Portable/UsdRuntimeBuildProfile.g.cs").read().decode()
        if hashlib.sha256(manifest_bytes).hexdigest() not in profile or manifest["buildId"] not in profile or "IsAssembled = true" not in profile:
            raise RuntimeError("Managed assembly build profile does not bind the payload manifest")
        if f'PluginPathVariable = "{LOCK["plugin_path_variable"]}";' not in profile:
            raise RuntimeError("Managed plugin path variable differs from the SDK lock")
        for entry in manifest["resources"]:
            data = bundle.extractfile(f"package/NativeResources~/Runtime/resources/{entry['path']}").read()
            if len(data) != entry["size"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
                raise RuntimeError("Packaged resource checksum mismatch")
        for target in manifest["targets"]:
            for entry in target["files"]:
                with bundle.extractfile(f"package/{entry['path']}") as data:
                    actual = hashlib.file_digest(data, "sha256").hexdigest()
                if actual != entry["sha256"]:
                    raise RuntimeError("Packaged native checksum mismatch")
            if target["target"].startswith("ios-"):
                roles = sorted(entry["role"] for entry in target["files"])
                expected = ["core", "wrapper", "tbb"] + ["format"] * (4 if LOCK["format_plugins"] else 0)
                if roles != sorted(expected) or (LOCK["format_plugins"] and not any(
                        Path(entry["path"]).name == "libMaterialX.a" for entry in target["files"])):
                    raise RuntimeError("iOS static dependencies are incomplete")
            else:
                path = target["files"][0]["path"]
                metadata = bundle.extractfile(f"package/{path}.meta").read().decode()
                if metadata != meta(path, target["target"]):
                    raise RuntimeError("Native plugin platform metadata changed")
        guids = []
        for name in names:
            if name.endswith(".meta"):
                import re
                found = re.search(r"^guid: ([0-9a-f]{32})$", bundle.extractfile(name).read().decode(), re.MULTILINE)
                if found:
                    guids.append(found.group(1))
        if len(guids) != len(set(guids)):
            raise RuntimeError("Duplicate Unity GUIDs in the package")
        if any("/Plugins/" in name and name.endswith("libc++_shared.so") for name in names):
            raise RuntimeError("Android C++ runtime must come from Unity's verified selected NDK")
        for source in (REPO / "Editor").rglob("*"):
            if source.suffix in (".cs", ".asmdef", ".meta"):
                entry = f"package/{source.relative_to(REPO).as_posix()}"
                if entry not in names or bundle.extractfile(entry).read() != editor_contents(source):
                    raise RuntimeError(f"Missing or changed Editor package file: {entry}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("assemble")
    build.add_argument("--artifacts", type=Path, required=True)
    build.add_argument("--output", type=Path, required=True)
    build.add_argument("--expected-source", required=True)
    verify = sub.add_parser("verify")
    verify.add_argument("archive", type=Path)
    args = parser.parse_args()
    if args.command == "assemble":
        assemble(args)
    else:
        verify_archive(args.archive)
        print("[ToolkitPackage] archive verification passed")


if __name__ == "__main__":
    main()