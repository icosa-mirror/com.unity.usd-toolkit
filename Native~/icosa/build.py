#!/usr/bin/env python3
"""Build and inspect the Toolkit native wrapper against a locked Icosa SDK."""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

import sdk

HERE = Path(__file__).resolve().parent
NATIVE = HERE.parent
REPO = NATIVE.parent


def windows_environment():
    env = os.environ.copy()
    if platform.system() != "Windows":
        return env
    locator = Path(env.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Microsoft Visual Studio/Installer/vswhere.exe"
    install = subprocess.check_output([str(locator), "-latest", "-version", "[17.0,18.0)", "-products", "*",
                                      "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                                      "-property", "installationPath"], text=True).strip()
    if not install:
        raise RuntimeError("MSVC 2022 x64 tools were not found")
    version = max((p.name for p in (Path(install)/"VC/Tools/MSVC").iterdir() if p.is_dir()),
                  key=lambda v: tuple(map(int,v.split("."))))
    batch = Path(install)/"VC/Auxiliary/Build/vcvars64.bat"
    output = subprocess.check_output(f'cmd.exe /d /s /c ""{batch}" -vcvars_ver={version} >nul && set"',
                                     text=True, encoding="utf-8", errors="replace")
    for line in output.splitlines():
        key, sep, value = line.partition("=")
        if sep and key:
            env[key.upper()] = value
    return env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=sdk.LOCK["targets"], required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--work-root", type=Path, default=REPO/"_native")
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    cfg = sdk.LOCK["targets"][args.target]
    root = args.work_root.resolve()/args.target
    build = root/"build"
    logs = root/"logs"
    artifact = root/"artifact"
    logs.mkdir(parents=True,exist_ok=True)
    build.mkdir(parents=True,exist_ok=True)
    if not artifact.resolve().is_relative_to(root.resolve()):
        raise RuntimeError("Unsafe artifact output")
    if artifact.exists():
        shutil.rmtree(artifact)
    artifact.mkdir()
    env = windows_environment()
    def call(command, name):
        command = list(map(str,command))
        command[0] = shutil.which(command[0],path=env.get("PATH",env.get("Path"))) or command[0]
        log = logs/f"{name}.log"
        with log.open("w",encoding="utf-8") as stream:
            result = subprocess.run(command,env=env,stdout=stream,stderr=subprocess.STDOUT)
        print(f"[ToolkitBuild] {name}: exit {result.returncode}; {log}",flush=True)
        if result.returncode:
            lines = log.read_text(encoding="utf-8",errors="replace").splitlines()
            selected = [line[:600] for line in lines if any(x in line for x in ("error:","error ","Error","FAILED","fatal","FAIL"))]
            print("\n".join((selected or lines[-10:])[:16]),file=sys.stderr)
            raise RuntimeError(f"{name} failed; see {log}")
        return log.read_text(encoding="utf-8",errors="replace")
    cache = args.cache.resolve()
    sdk_root = cache/"sdk"
    flags = ["-G","Ninja","-DCMAKE_BUILD_TYPE=Release","-DRUSD_OPENUSD_PROFILE=icosa",
             f"-DRUSD_ICOSA_TARGET={args.target}",f"-DRUSD_ICOSA_SDK_ROOT={sdk_root.as_posix()}",
             f"-DRUSD_ICOSA_ARTIFACT={(cache/'artifact.zip').as_posix()}",
             f"-DOPENUSD_ROOT={(sdk_root/'usd').as_posix()}",f"-DOPENUSD_SRC={args.source_root.resolve().as_posix()}"]
    if cfg["os"] == "windows":
        flags += ["-DCMAKE_C_FLAGS_RELEASE=/O2 /DNDEBUG /Z7","-DCMAKE_CXX_FLAGS_RELEASE=/O2 /DNDEBUG /Z7",
                  "-DCMAKE_SHARED_LINKER_FLAGS=/DEBUG /OPT:REF /OPT:ICF"]
    else:
        debug = "-g1" if cfg["os"] == "linux" else "-gline-tables-only"
        flags += [f"-DCMAKE_C_FLAGS_RELEASE=-O3 -DNDEBUG {debug}",f"-DCMAKE_CXX_FLAGS_RELEASE=-O3 -DNDEBUG {debug}"]
    if cfg["os"] in ("macos","ios"):
        flags += [f"-DCMAKE_OSX_ARCHITECTURES={cfg['architecture']}",f"-DCMAKE_OSX_DEPLOYMENT_TARGET={cfg['deployment_target']}"]
    if cfg["os"] == "ios":
        flags += ["-DCMAKE_SYSTEM_NAME=iOS",f"-DCMAKE_OSX_SYSROOT={cfg['sdk']}"]
    if cfg["os"] == "android":
        ndk = Path(env.get("ANDROID_NDK_ROOT") or env.get("ANDROID_NDK_HOME") or "")
        if cfg["ndk"] not in (ndk/"source.properties").read_text(encoding="utf-8"):
            raise RuntimeError("Android NDK does not match the SDK pin")
        flags += [f"-DCMAKE_TOOLCHAIN_FILE={ndk.as_posix()}/build/cmake/android.toolchain.cmake",
                  f"-DANDROID_ABI={cfg['architecture']}",f"-DANDROID_PLATFORM=android-{cfg['api']}",
                  "-DANDROID_STL=c++_shared","-DANDROID_SUPPORT_FLEXIBLE_PAGE_SIZES=ON"]
    if cfg["os"] in ("android","ios"):
        flags += ["-DCMAKE_FIND_ROOT_PATH_MODE_PACKAGE=BOTH","-DCMAKE_FIND_USE_PACKAGE_REGISTRY=OFF"]
    call(["cmake","-S",NATIVE,"-B",build,*flags],"configure")
    call(["cmake","--build",build,"--parallel",args.jobs],"build")
    name = {"windows":"UnityUSDToolkitNative.dll","linux":"libUnityUSDToolkitNative.so",
            "macos":"UnityUSDToolkitNative.dylib","ios":"libUnityUSDToolkitNative.a",
            "android":"libUnityUSDToolkitNative.so"}[cfg["os"]]
    library = build/name
    shutil.copy2(library,artifact/name)
    executable = "ToolkitNativeSmoke.exe" if cfg["os"] == "windows" else "ToolkitNativeSmoke"
    shutil.copy2(build/executable,artifact/executable)
    shutil.copytree(sdk_root/"usd/lib/usd",artifact/"resources")
    shutil.copytree(sdk_root/"notices",artifact/"notices")
    shutil.copy2(REPO/"LICENSE.md",artifact/"notices/Unity-Toolkit-LICENSE.md")
    shutil.copy2(NATIVE/"include/unity_usd_toolkit_native.h",artifact/"unity_usd_toolkit_native.h")
    if cfg["os"] == "android":
        shutil.copytree(sdk_root/"runtime",artifact/"runtime")
    if cfg["os"] == "ios":
        (artifact/"static-dependencies").mkdir()
        for line in (build / "sdk-archives.txt").read_text(encoding="utf-8").splitlines():
            archive = Path(line).resolve()
            if archive.suffix != ".a" or not archive.is_relative_to(sdk_root.resolve()):
                raise RuntimeError(f"Expected a static SDK archive: {archive}")
            shutil.copy2(archive, artifact / "static-dependencies")
    if cfg["os"] == "windows":
        shutil.copy2(build/"UnityUSDToolkitNative.pdb",artifact/"UnityUSDToolkitNative.pdb")
        report=call(["dumpbin","/DEPENDENTS","/EXPORTS",artifact/name],"binary-inspection")
    elif cfg["os"] in ("macos","ios"):
        report=call(["nm","-g",artifact/name],"binary-inspection")
        if cfg["os"] == "macos":
            dependencies=call(["otool","-L",artifact/name],"dependencies")
            if re.search(r"(libusd|libtbb)",dependencies,re.IGNORECASE):
                raise RuntimeError("Unexpected shared USD/TBB dependency")
        else:
            info=call(["xcrun","vtool","-show-build",artifact/executable],"platform")
            expected="IOSSIMULATOR" if cfg["sdk"]=="iphonesimulator" else "IOS"
            if not re.search(rf"platform\s+{expected}\s",info):
                raise RuntimeError("Incorrect iOS device/simulator platform")
    else:
        tool = "readelf"
        if cfg["os"] == "android":
            tools=list((ndk/"toolchains/llvm/prebuilt").glob("*/bin/llvm-readelf*"))
            tool=next(path for path in tools if path.suffix in ("",".exe"))
        report=call([tool,"-W","-h","-l","-d","--dyn-syms",artifact/name],"binary-inspection")
        if re.search(r"NEEDED.*(?:libusd|libtbb)",report,re.IGNORECASE):
            raise RuntimeError("Unexpected shared USD/TBB dependency")
        machine="AArch64" if cfg["architecture"]=="arm64-v8a" else "X86-64"
        if machine not in report:
            raise RuntimeError("Unexpected ELF architecture")
        if cfg["os"]=="android":
            loads=[line.split()[-1] for line in report.splitlines() if line.lstrip().startswith("LOAD ")]
            if not loads or any(int(value,16)<16384 for value in loads):
                raise RuntimeError("Android wrapper is not 16 KB-compatible")
    api=re.findall(r"^RUSD_API.*?\b(RUsd_\w+)\(",(NATIVE/"include/unity_usd_toolkit_native.h").read_text(encoding="utf-8"),re.MULTILINE)
    missing=[name for name in api if name not in report]
    if missing:
        raise RuntimeError(f"Missing C API functions: {missing[:8]}")
    if cfg["os"]=="windows" and re.search(r"^\s+(?:usd|tbb).*\.dll\s*$",report,re.IGNORECASE|re.MULTILINE):
        raise RuntimeError("Unexpected shared USD/TBB dependency")
    desktop = cfg["os"] in ("windows","linux","macos")
    if desktop:
        env[sdk.LOCK["plugin_path_variable"]]=(artifact/"resources").as_posix()+"/"
        try:
            call([artifact/executable, artifact/"roundtrip"], "runtime-smoke")
        except RuntimeError:
            # Keep the generated fixture with the log for cross-platform diagnosis.
            if (artifact / "roundtrip").is_dir():
                shutil.copytree(artifact / "roundtrip", logs / "roundtrip", dirs_exist_ok=True)
            raise
    if (REPO/".git").exists():
        source=subprocess.check_output(["git","-C",REPO,"rev-parse","HEAD"],text=True).strip()
        dirty=bool(subprocess.check_output(["git","-C",REPO,"status","--porcelain"],text=True).strip())
    else:
        source="uncommitted-local-probe"
        dirty=True
    if os.environ.get("GITHUB_ACTIONS")=="true" and dirty:
        raise RuntimeError("CI native artifacts require committed clean Toolkit source")
    metadata={"schema":1,"target":args.target,"toolkit_source":source,"dirty":dirty,
              "sdk_source":sdk.LOCK["source"],"sdk_run":sdk.LOCK["run_id"],
              "sdk_artifact_sha256":cfg["artifact_sha256"],"native_api":18,"api_functions_checked":len(api),
              "library":name,"library_sha256":sdk.sha256(artifact/name),
              "consumer_compile_link":"passed","binary_inspection":"passed",
              "desktop_runtime":"passed" if desktop else "not-run",
              "unity":"not-run","mobile_execution":"not-run"}
    metadata["files"]=[{"path":p.relative_to(artifact).as_posix(),"sha256":sdk.sha256(p)}
                       for p in sorted(artifact.rglob("*")) if p.is_file()]
    (artifact/"native-manifest.json").write_text(json.dumps(metadata,indent=2)+"\n",encoding="utf-8")
    print(f"[ToolkitBuild] {args.target}: native build/inspection passed; desktop runtime={metadata['desktop_runtime']}",flush=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError,RuntimeError,subprocess.SubprocessError) as error:
        print(f"[ToolkitBuild] {error}",file=sys.stderr)
        sys.exit(1)