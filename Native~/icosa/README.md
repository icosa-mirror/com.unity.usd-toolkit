# Icosa native SDK integration

This profile builds the Toolkit native wrapper against the cross-platform SDK from icosa-mirror/OpenUSD. The CI package job assembles the portable Unity 6.6 runtime package from these inputs. See [installation and runtime usage](PACKAGE.md). The assembled package excludes the checked-in upstream desktop plugin payload.

## Pinned inputs

1. Toolkit starting point: f2be8006c749eed001d9b681e1000a50768c1b6b.
2. OpenUSD SDK: source c6141ba56c24c78dd9b01ae7f2b62ff5703f83af, [SDK workflow run 50631415024](https://github.com/icosa-mirror/OpenUSD/actions/runs/50631415024).
3. sdk-lock.json pins each target's GitHub artifact ID and ZIP SHA-256. The fetcher additionally checks the tar checksum, successful SDK validation record, clean source identity, target configuration, exact file inventory and hashes.
4. CMake rechecks SDK provenance before compilation. The OpenUSD source's recorded Git object IDs must match the SDK, and the Toolkit's existing 29-file inflater hash gate remains enabled. This profile does not use USD_TOOLKIT_SKIP_SOURCE_PROVENANCE.
5. These inputs are GitHub Actions artifacts and can expire. Before expiry, migrate them to an explicitly published, checksum-pinned SDK release or update the lock to a newly verified SDK run. Do not silently fall back to another run or an unverified local build.

## Native build

1. Run the Icosa native SDK builds workflow on dev. It covers Windows x64, Linux x64, both macOS architectures, iOS device/simulator ARM64 and Android ARM64/x64.
2. For a local build, fetch with python Native~/icosa/sdk.py fetch --target TARGET --cache CACHE, then run python Native~/icosa/build.py --target TARGET --cache CACHE --source-root OPENUSD_SOURCE. Use the same pinned toolchain/deployment settings as sdk-lock.json.
3. The OpenUSD source can be the recorded source commit or another clean checkout with identical recorded core/build input Git objects. It supplies the inflater source; SDK headers/libraries come from the verified archive.
4. Output is _native/TARGET/artifact, with full logs under _native/TARGET/logs. No local output or SDK archive is committed.
5. The default unity dependency profile retains its original pinned-source provenance gate. Select RUSD_OPENUSD_PROFILE=icosa for this SDK path; the build entry point supplies the SDK target, root and artifact ZIP.

## Native changes

1. Statically embed OpenUSD/TBB in desktop and Android shared wrappers, retaining registration objects and hiding the embedded SDK symbols.
2. Build a static Toolkit wrapper for iOS. Its artifact includes the matching USD/TBB static dependencies separately; the final application must link/retain all required inputs.
3. Use the Draco writer header from the verified static SDK when its format plugins are enabled. The stock Unity profile uses its patched shared-library export.
4. Skip the legacy shared-TBB header and global runtime-ABI check for the embedded profile. Keep that check for the stock shared-library profile.
5. Preserve the RUsd native API version and existing C signatures. The native smoke test and generated Unity runtime use the plugin path variable pinned in sdk-lock.json.

### Updating the SDK

1. Verify all eight archives from one clean OpenUSD SDK run. Update the source commit, run ID, artifact IDs and ZIP hashes together. CI checks out the inflater source at the locked commit.
2. Copy usd_internal_namespace and plugin_path_variable from the verified manifest profile into the lock. The current OpenUSD 0.27.2 profile uses pxrInternal_v0_27_2 and PXR_PLUGINPATH_NAME.
3. Set format_plugins to true only for a complete SDK matrix with Alembic, Draco and MaterialX enabled. The verifier checks all three flags against each artifact. The legacy pin keeps format_plugins false.
4. Rebuild native libraries and assemble the package together. The standard variable is process-wide and may also affect other OpenUSD integrations in the same application.

## Checks and limits

1. Every target compiles the wrapper and a consumer, then inspects the native binary for the declared API functions. Android checks architecture, embedded USD/TBB dependencies and 16 KB LOAD alignment. iOS links with dead stripping and checks device/simulator metadata.
2. Desktop consumers execute from the staged artifact, with relative library search paths. They export/reopen USDA and USDC meshes/materials, package/read USDZ, resolve the exact PNG asset bytes and decode a known PNG pixel through the native image codec.
3. Mobile execution is not claimed. There is no Unity player, APK, Xcode app or device test in this phase.
4. The assembled UPM archive includes desktop Editor tools, optional Recorder integration, portable managed bindings, iOS static-link processing, Android resource extraction and a matching payload manifest. Install the built archive rather than the source Git URL. Player builds, stripping and device execution remain separate integration checks.
5. The uncompressed native image path is checked. This does not validate mobile GPU compression, Unity shaders, packed material channels, rendering fidelity, animation or physics behaviour.
6. SDK provenance checks do not claim a fresh upstream security scan. Existing release/scanning gates still apply; these native artifacts are development candidates, not a published release.
## Historical native baseline before format plugins

1. [CI run 46300421318](https://github.com/icosa-mirror/com.unity.usd-toolkit/actions/runs/46300421318) passed all eight targets at Toolkit source **f03da60e79e83ed4beefa3d43ec78b86df52d50a**. It consumed the previous SDK source **0133a7953516ca00e457bc4b9dc4d2d43bf19c19**.
2. Windows x64, Linux x64, macOS ARM64 and macOS Intel executed the staged native consumer successfully: USDA/USDC mesh/material/texture-asset round trips, USDZ texture bytes and native PNG decoding.
3. Android ARM64/x64 passed wrapper/consumer compilation and linking, C API inspection, embedded-dependency checks and 16 KB ELF alignment checks. iOS device/simulator ARM64 passed static wrapper/consumer linking with release dead stripping and platform metadata inspection. Mobile execution remains unverified.
4. All targets checked the 121 declared C API functions. Eight toolkit-native-TARGET artifacts and eight toolkit-logs-TARGET artifacts were uploaded. The native manifests bind each candidate to its Toolkit source, SDK source and pinned input artifact digest.
5. These results cover the native build/CI phase. The portable UPM package is assembled by the additional package job described in [PACKAGE.md](PACKAGE.md); native checks alone do not establish mobile Unity player or device support.