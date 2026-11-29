using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Tasks;
using UnityEngine;
using UnityEngine.Networking;

namespace Unity.USDToolkit
{
    /// <summary>Initialize on Unity's main thread before USD use. Await this on Android.</summary>
    public static class UsdRuntime
    {
        private static Task initialization;
        public static Task InitializeAsync()
        {
            if (initialization == null || initialization.IsFaulted || initialization.IsCanceled)
                initialization = InitializeCoreAsync();
            return initialization;
        }

        private static async Task InitializeCoreAsync()
        {
            await UsdRuntimePayload.PrepareAsync();
            UsdExporter.GetRuntimeInfo();
        }
    }

    [Serializable]
    internal sealed class UsdPayloadFile
    {
        public string path;
        public string sha256;
        public long size;
        public string role;
    }

    [Serializable]
    internal sealed class UsdPayloadTarget
    {
        public string target;
        public string library;
        public UsdPayloadFile[] files;
        public string cxxRuntimeSha256;
    }

    [Serializable]
    internal sealed class UsdPayloadManifest
    {
        public int schema;
        public string buildId;
        public string source;
        public string sdkSource;
        public UsdPayloadFile[] resources;
        public UsdPayloadTarget[] targets;
    }

    internal static class UsdRuntimePayload
    {
        internal const string StreamingDirectory = "IcosaUsdToolkit";
        internal const string ResourceDirectory = "NativeResources~/Runtime";
        internal const string ManifestName = "payload-manifest.json";
        internal static string ResourceRoot { get; private set; }
        internal static UsdPayloadManifest Manifest { get; private set; }
        private static bool nativeVerified;

        internal static bool IsMobilePlayer
        {
            get
            {
#if (UNITY_ANDROID || UNITY_IOS) && !UNITY_EDITOR
                return true;
#else
                return false;
#endif
            }
        }

        internal static string RuntimeTarget
        {
            get
            {
#if UNITY_EDITOR_WIN || (UNITY_STANDALONE_WIN && !UNITY_EDITOR)
                if (RuntimeInformation.ProcessArchitecture != Architecture.X64)
                    throw new PlatformNotSupportedException("USD Toolkit requires Windows x64.");
                return "windows-x64";
#elif UNITY_EDITOR_OSX || (UNITY_STANDALONE_OSX && !UNITY_EDITOR)
                return "macos";
#elif UNITY_EDITOR_LINUX || (UNITY_STANDALONE_LINUX && !UNITY_EDITOR)
                if (RuntimeInformation.ProcessArchitecture != Architecture.X64)
                    throw new PlatformNotSupportedException("USD Toolkit requires Linux x64.");
                return "linux-x64";
#elif UNITY_ANDROID
                switch (RuntimeInformation.ProcessArchitecture)
                {
                    case Architecture.Arm64: return "android-arm64";
                    case Architecture.X64: return "android-x64";
                    default: throw new PlatformNotSupportedException("USD Toolkit requires Android ARM64 or x64.");
                }
#elif UNITY_IOS
                return "ios-arm64";
#else
                throw new PlatformNotSupportedException("USD Toolkit supports Windows, Linux, macOS, iOS and Android.");
#endif
            }
        }

        internal static string PackageRoot
        {
            get
            {
#if UNITY_EDITOR
                var package = UnityEditor.PackageManager.PackageInfo.FindForAssembly(typeof(UsdRuntime).Assembly);
                if (package == null)
                    throw new InvalidOperationException("USD Toolkit package location was not found.");
                return package.resolvedPath;
#else
                throw new InvalidOperationException("PackageRoot is an Editor-only operation.");
#endif
            }
        }

        private static string InputRoot
        {
            get
            {
#if UNITY_EDITOR
                return Path.Combine(PackageRoot, ResourceDirectory);
#else
                return Path.Combine(Application.streamingAssetsPath, StreamingDirectory);
#endif
            }
        }

        internal static UsdPayloadManifest LoadManifest(byte[] bytes)
        {
            if (!UsdRuntimeBuildProfile.IsAssembled)
                throw new InvalidOperationException("Install the built org.icosa.usd-toolkit UPM archive from CI. The source checkout has no assembled runtime payload.");
            if (bytes.Length > 1024 * 1024 || Hash(bytes) != UsdRuntimeBuildProfile.ManifestSha256)
                throw new InvalidDataException("USD Toolkit payload manifest is missing or changed.");
            var manifest = JsonUtility.FromJson<UsdPayloadManifest>(Encoding.UTF8.GetString(bytes));
            if (manifest == null || manifest.schema != 1 || manifest.buildId != UsdRuntimeBuildProfile.BuildId ||
                manifest.resources == null || manifest.resources.Length == 0 || manifest.targets == null)
                throw new InvalidDataException("USD Toolkit payload identity is invalid.");
            var names = new HashSet<string>(StringComparer.Ordinal);
            foreach (var entry in manifest.resources)
            {
                Validate(entry);
                if (!names.Add(entry.path))
                    throw new InvalidDataException("Duplicate USD resource entry.");
            }
            names.Clear();
            foreach (var target in manifest.targets)
            {
                if (target == null || string.IsNullOrEmpty(target.target) || !names.Add(target.target) ||
                    target.files == null || target.files.Length == 0)
                    throw new InvalidDataException("Invalid USD native target entry.");
                foreach (var file in target.files) Validate(file);
            }
            return manifest;
        }

        internal static UsdPayloadTarget FindTarget(UsdPayloadManifest manifest, string name)
        {
            foreach (var target in manifest.targets)
                if (target.target == name) return target;
            throw new PlatformNotSupportedException($"USD Toolkit payload has no native target {name}.");
        }

        internal static void Validate(UsdPayloadFile entry)
        {
            if (entry == null || string.IsNullOrEmpty(entry.path) || Path.IsPathRooted(entry.path) ||
                entry.path.IndexOf('\\') >= 0 || entry.path.IndexOf(':') >= 0 || entry.size < 0 ||
                entry.sha256 == null || entry.sha256.Length != 64)
                throw new InvalidDataException("Invalid USD payload entry.");
            foreach (char c in entry.sha256)
                if ((c < '0' || c > '9') && (c < 'a' || c > 'f'))
                    throw new InvalidDataException("Invalid USD payload checksum.");
            foreach (string part in entry.path.Split('/'))
                if (part.Length == 0 || part == "." || part == "..")
                    throw new InvalidDataException("USD payload paths must stay inside their directory.");
        }

        internal static string Hash(byte[] bytes)
        {
            using (var sha = SHA256.Create())
                return BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-", "").ToLowerInvariant();
        }

        internal static string HashFile(string file)
        {
            using (var stream = File.OpenRead(file))
            using (var sha = SHA256.Create())
                return BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
        }

        internal static void VerifyFile(string root, UsdPayloadFile entry)
        {
            Validate(entry);
            string path = Path.Combine(root, entry.path);
            if (!File.Exists(path) || new FileInfo(path).Length != entry.size || HashFile(path) != entry.sha256)
                throw new InvalidDataException($"USD payload file is missing or changed: {entry.path}");
        }

        private static void VerifyResources(string root, UsdPayloadManifest manifest)
        {
            var expected = new HashSet<string>(StringComparer.Ordinal);
            foreach (var entry in manifest.resources)
            {
                VerifyFile(root, entry);
                expected.Add(entry.path);
            }
            foreach (string file in Directory.GetFiles(root, "*", SearchOption.AllDirectories))
            {
                string relative = file.Substring(root.Length).TrimStart(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar).Replace('\\', '/');
                if (!expected.Contains(relative) && !relative.EndsWith(".partial", StringComparison.Ordinal))
                    throw new InvalidDataException($"Unexpected file inside USD schema resources: {relative}");
            }
        }

        private static void SetReady(string root, UsdPayloadManifest manifest)
        {
            VerifyResources(root, manifest);
            Directory.CreateDirectory(Application.temporaryCachePath);
#if (UNITY_ANDROID || UNITY_IOS) && !UNITY_EDITOR
            Environment.SetEnvironmentVariable("TMPDIR", Application.temporaryCachePath);
#endif
            ResourceRoot = root;
            Manifest = manifest;
        }

        internal static void EnsureReady()
        {
            if (Manifest != null) return;
            if (!UsdRuntimeBuildProfile.IsAssembled)
                throw new InvalidOperationException("Install the built org.icosa.usd-toolkit UPM archive from CI.");
            string root = InputRoot;
            if (root.Contains("://"))
                throw new InvalidOperationException("Await UsdRuntime.InitializeAsync() on Unity's main thread before importing or exporting USD on Android.");
            var manifest = LoadManifest(File.ReadAllBytes(Path.Combine(root, ManifestName)));
            SetReady(Path.Combine(root, "resources"), manifest);
        }

        internal static async Task PrepareAsync()
        {
            if (Manifest != null) return;
            if (!UsdRuntimeBuildProfile.IsAssembled)
                throw new InvalidOperationException("Install the built org.icosa.usd-toolkit UPM archive from CI.");
            string input = InputRoot;
            var manifest = LoadManifest(await ReadAsync($"{input}/{ManifestName}"));
            if (!input.Contains("://"))
            {
                SetReady(Path.Combine(input, "resources"), manifest);
                return;
            }
            string root = Path.Combine(Application.persistentDataPath, StreamingDirectory, manifest.buildId, "resources");
            Directory.CreateDirectory(root);
            foreach (var entry in manifest.resources)
            {
                string destination = Path.Combine(root, entry.path);
                if (File.Exists(destination) && new FileInfo(destination).Length == entry.size &&
                    HashFile(destination) == entry.sha256) continue;
                byte[] bytes = await ReadAsync($"{input}/resources/{entry.path}");
                if (bytes.LongLength != entry.size || Hash(bytes) != entry.sha256)
                    throw new InvalidDataException($"USD resource checksum failed: {entry.path}");
                Directory.CreateDirectory(Path.GetDirectoryName(destination));
                string temporary = $"{destination}.{Guid.NewGuid():N}.partial";
                try
                {
                    File.WriteAllBytes(temporary, bytes);
                    if (File.Exists(destination)) File.Delete(destination);
                    File.Move(temporary, destination);
                }
                finally
                {
                    if (File.Exists(temporary)) File.Delete(temporary);
                }
            }
            SetReady(root, manifest);
        }

        private static async Task<byte[]> ReadAsync(string path)
        {
            if (!path.Contains("://")) return File.ReadAllBytes(path);
            using (var request = UnityWebRequest.Get(path))
            {
                var operation = request.SendWebRequest();
                while (!operation.isDone) await Task.Yield();
                if (request.result != UnityWebRequest.Result.Success)
                    throw new IOException($"USD resource read failed: {request.error}");
                return request.downloadHandler.data;
            }
        }

        internal static string VerifyNative(bool verify)
        {
            EnsureReady();
            var target = FindTarget(Manifest, RuntimeTarget);
#if UNITY_EDITOR
            if (verify && !nativeVerified)
            {
                foreach (var file in target.files) VerifyFile(PackageRoot, file);
                nativeVerified = true;
            }
            return Path.GetDirectoryName(Path.Combine(PackageRoot, target.files[0].path));
#elif UNITY_STANDALONE_WIN || UNITY_STANDALONE_LINUX || UNITY_STANDALONE_OSX
            string[] roots = {
                Path.Combine(Application.dataPath, "Plugins", "x86_64"),
                Path.Combine(Application.dataPath, "Plugins"),
                Path.Combine(Application.dataPath, "PlugIns"),
                Path.Combine(Application.dataPath, "Plugins", "macOS")
            };
            foreach (string root in roots)
            {
                string file = Path.Combine(root, target.library);
                if (!File.Exists(file)) continue;
                if (verify && !nativeVerified)
                {
                    var expected = target.files[0];
                    if (new FileInfo(file).Length != expected.size || HashFile(file) != expected.sha256)
                        throw new InvalidDataException("USD native library differs from the packaged runtime.");
                    nativeVerified = true;
                }
                return root;
            }
            throw new FileNotFoundException($"USD native library was not found: {target.library}");
#else
            // Native mobile code is linked/packaged and protected by the app signature.
            // Its input hashes are checked in the Editor before Unity packages or strips it.
            return string.Empty;
#endif
        }
    }
}