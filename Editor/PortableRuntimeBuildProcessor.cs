using System;
using System.IO;
using System.Reflection;
using UnityEditor;
using UnityEditor.Build;
#if UNITY_IOS
using UnityEditor.Callbacks;
using UnityEditor.iOS.Xcode;
#endif

namespace Unity.USDToolkit.Editor
{
    public sealed class PortableRuntimeBuildProcessor : BuildPlayerProcessor
    {
        public override int callbackOrder => 0;

        public override void PrepareForBuild(BuildPlayerContext context)
        {
            string root = UsdRuntimePayload.PackageRoot;
            string runtime = Path.Combine(root, UsdRuntimePayload.ResourceDirectory);
            var manifest = UsdRuntimePayload.LoadManifest(File.ReadAllBytes(Path.Combine(runtime, UsdRuntimePayload.ManifestName)));
            foreach (var resource in manifest.resources)
                UsdRuntimePayload.VerifyFile(Path.Combine(runtime, "resources"), resource);
            BuildTarget target = context.BuildPlayerOptions.target;
            if (target == BuildTarget.Android)
            {
                var architectures = PlayerSettings.Android.targetArchitectures;
                var supported = AndroidArchitecture.ARM64 | AndroidArchitecture.X86_64;
                if ((architectures & ~supported) != 0 || architectures == AndroidArchitecture.None)
                    throw new BuildFailedException("USD Toolkit supports Android ARM64 and x64.");
                if ((architectures & AndroidArchitecture.ARM64) != 0) VerifyAndroid(root, manifest, "android-arm64", "aarch64-linux-android");
                if ((architectures & AndroidArchitecture.X86_64) != 0) VerifyAndroid(root, manifest, "android-x64", "x86_64-linux-android");
            }
            else
            {
                string name;
                switch (target)
                {
                    case BuildTarget.StandaloneWindows64: name = "windows-x64"; break;
                    case BuildTarget.StandaloneLinux64: name = "linux-x64"; break;
                    case BuildTarget.StandaloneOSX: name = "macos"; break;
                    case BuildTarget.iOS: name = IosTarget(); break;
                    default: throw new BuildFailedException($"USD Toolkit has no native payload for {target}.");
                }
                VerifyTarget(root, manifest, name);
            }
            context.AddAdditionalPathToStreamingAssets(runtime, UsdRuntimePayload.StreamingDirectory);
        }

        private static void VerifyTarget(string root, UsdPayloadManifest manifest, string name)
        {
            foreach (var file in UsdRuntimePayload.FindTarget(manifest, name).files)
                UsdRuntimePayload.VerifyFile(root, file);
        }

        private static void VerifyAndroid(string root, UsdPayloadManifest manifest, string name, string triple)
        {
            VerifyTarget(root, manifest, name);
            Type settings = Type.GetType("UnityEditor.Android.AndroidExternalToolsSettings, UnityEditor.Android.Extensions");
            string ndk = settings?.GetProperty("ndkRootPath", BindingFlags.Public | BindingFlags.Static)?.GetValue(null) as string;
            if (string.IsNullOrEmpty(ndk))
                throw new BuildFailedException("USD Toolkit could not locate Unity's Android NDK. Install Android Build Support for Unity 6.6.");
            string properties = Path.Combine(ndk, "source.properties");
            if (!File.Exists(properties) || !File.ReadAllText(properties).Contains("27.2.12479018"))
                throw new BuildFailedException("USD Toolkit requires Android NDK 27.2.12479018, matching its native SDK.");
            string[] runtimes = Directory.GetFiles(Path.Combine(ndk, "toolchains", "llvm", "prebuilt"),
                                                   "libc++_shared.so", SearchOption.AllDirectories);
            string match = null;
            foreach (string path in runtimes)
                if (path.Replace('\\', '/').EndsWith($"/sysroot/usr/lib/{triple}/libc++_shared.so", StringComparison.Ordinal))
                    match = path;
            var payload = UsdRuntimePayload.FindTarget(manifest, name);
            if (match == null || UsdRuntimePayload.HashFile(match) != payload.cxxRuntimeSha256)
                throw new BuildFailedException($"USD Toolkit's {name} C++ runtime does not match Unity's selected NDK.");
        }

        private static string IosTarget()
        {
#if UNITY_IOS
            return PlayerSettings.iOS.sdkVersion == iOSSdkVersion.SimulatorSDK ? "ios-simulator-arm64" : "ios-arm64";
#else
            throw new BuildFailedException("Switch the active build target to iOS before exporting its Xcode project.");
#endif
        }

#if UNITY_IOS
        [PostProcessBuild(1000)]
        private static void LinkIos(BuildTarget target, string output)
        {
            if (target != BuildTarget.iOS) return;
            string package = UsdRuntimePayload.PackageRoot;
            string runtime = Path.Combine(package, UsdRuntimePayload.ResourceDirectory);
            var manifest = UsdRuntimePayload.LoadManifest(File.ReadAllBytes(Path.Combine(runtime, UsdRuntimePayload.ManifestName)));
            var native = UsdRuntimePayload.FindTarget(manifest, IosTarget());
            string projectPath = PBXProject.GetPBXProjectPath(output);
            var project = new PBXProject();
            project.ReadFromFile(projectPath);
            string framework = project.GetUnityFrameworkTargetGuid();
            foreach (var file in native.files)
            {
                UsdRuntimePayload.VerifyFile(package, file);
                string relative = $"Libraries/IcosaUsdToolkit/{Path.GetFileName(file.path)}";
                string destination = Path.Combine(output, relative);
                Directory.CreateDirectory(Path.GetDirectoryName(destination));
                File.Copy(Path.Combine(package, file.path), destination, true);
                if (string.IsNullOrEmpty(project.FindFileGuidByProjectPath(relative)))
                    project.AddFile(relative, relative, PBXSourceTree.Source);
                project.UpdateBuildProperty(framework, "OTHER_LDFLAGS",
                    new[] { $"-force_load \"$(PROJECT_DIR)/{relative}\"" }, null);
            }
            project.AddFrameworkToProject(framework, "CoreFoundation.framework", false);
            project.SetBuildProperty(framework, "ARCHS", "arm64");
            project.SetBuildProperty(project.GetUnityMainTargetGuid(), "ARCHS", "arm64");
            project.WriteToFile(projectPath);
        }
#endif
    }
}