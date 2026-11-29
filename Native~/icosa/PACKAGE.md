# USD Toolkit runtime package

This is the Icosa runtime fork of Unity USD Toolkit for **Unity 6.6**. It uses one pinned OpenUSD SDK across Windows x64, Linux x64, universal macOS, Android ARM64/x64 and iOS ARM64. iOS Simulator support is ARM64 only.

## Install and use

1. Download the **toolkit-upm-candidate** artifact from a successful Icosa native SDK builds run on dev.
2. In Unity Package Manager, install the contained org.icosa.usd-toolkit .tgz. Install the built archive rather than the source Git URL; the archive includes verified native inputs and its generated runtime identity.
3. The package preserves the Unity.USDToolkit namespace and existing import/export API. It replaces the official Toolkit package; both use the same assembly names.
4. Initialize on Unity's main thread, then import. Await initialization before USD operations on Android:

        await Unity.USDToolkit.UsdRuntime.InitializeAsync();
        var imported = await Unity.USDToolkit.UsdImporter.ImportAsync(path);

5. Export with textures enabled when needed:

        Unity.USDToolkit.UsdExporter.ExportGameObject(
            imported.RootObject,
            System.IO.Path.Combine(UnityEngine.Application.persistentDataPath, "scene.usdz"),
            new Unity.USDToolkit.UsdExportOptions { ExportTextures = true });

6. Keep the active render pipeline's lit shader in the player through a material included in the build or the project's shader inclusion settings. Runtime imports cannot recover a shader removed by build stripping.
7. Candidate versions include their source commit suffix. The package manifest and generated runtime build ID identify the native inputs and common schema resources.

## Platforms and textures

1. Windows/Linux players use x64 native plugins. macOS uses a universal ARM64/x64 plugin.
2. Android supports ARM64 and x64 with NDK 27.2.12479018. The build processor verifies Unity's selected NDK runtime against the pinned native input, and Unity supplies libc++_shared.so. The package avoids adding a competing copy.
3. iOS links its selected device/simulator static wrapper, USD and TBB archives into UnityFramework. The processor retains registrations and entry points and adds CoreFoundation. Both device and simulator use ARM64.
4. Schema resources are staged automatically into StreamingAssets. Android initialization extracts checksummed resources into an application cache identified by the package build ID.
5. Mobile texture imports initially use RGBA instead of the desktop DXT path. This preserves the existing material/texture conversion but uses more memory than mobile GPU compression. ASTC/ETC2 selection needs later device measurements and implementation.
6. The SDK profile excludes MaterialX, Alembic and Draco native dependencies. The Toolkit's existing runtime conversion code remains; a build does not establish full shader or material parity for every source asset.

## Integrity and scope

1. The generated assembly profile binds the resource/native manifest by SHA-256. Resources and desktop native libraries are verified before USD initialization; build processors verify selected native inputs before Unity packages them.
2. Android and iOS native code is protected by the application signature after packaging/linking. Runtime checks verify the native API/OpenUSD versions. Input file hashes are checked before Unity's stripping/linking, rather than treating the transformed mobile binary as byte-identical to its input.
3. This package includes runtime code and the required build processors. Editor asset importers, authoring menus, Recorder interfaces and UI samples are omitted.
4. Native CI and archive verification are separate from Unity Editor import, player build, render-pipeline testing and device execution. Use the candidate's CI logs and artifact manifests for its exact build/check evidence.
5. The Unity Companion License and upstream/dependency notices are included. The stock upstream SBOM is not copied as a claim about this different native profile.

## Reproduce the Editor smoke check

1. Install a built candidate in a disposable Unity 6.6 project using the built-in render pipeline.
2. Copy Tests~/PortablePackageSmoke.cs from the fork into Assets/Editor, then run PortablePackageSmoke.Run through Unity's batch execute-method option.
3. Install Android Build Support with NDK 27.2.12479018 for the selected-NDK checks. The fixture checks native initialization, plugin metadata, mesh/material/texture-asset round trips and the absence of Editor asset importers. It does not build a player or compare rendered images.
4. Output goes to the project's SmokeOutput directory; log entries use the [ToolkitPackageSmoke] prefix.