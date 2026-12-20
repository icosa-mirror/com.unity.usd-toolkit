using System;
using System.IO;
using System.Threading;
using Unity.USDToolkit.Native;

namespace Unity.USDToolkit
{
    public static partial class UsdExporter
    {
        private static NativeRuntimeInfo ConfigurePortableRuntime(UsdExportOptions options)
        {
            string nativeRoot = UsdRuntimePayload.VerifyNative(options.VerifyNativeRuntimeIntegrity || IsReleasePlayer);
            string resources = UsdRuntimePayload.ResourceRoot;
            if (!string.IsNullOrWhiteSpace(options.PluginSearchPath) &&
                !string.Equals(Path.GetFullPath(options.PluginSearchPath).TrimEnd('/', '\\'),
                               Path.GetFullPath(resources).TrimEnd('/', '\\'),
                               Path.DirectorySeparatorChar == '\\' ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal))
                throw new UsdExportException("The portable SDK profile uses its verified schema resources. External plugin paths require a separate native profile.", resources);
            if (!string.IsNullOrEmpty(nativeRoot))
                PrependEnvironmentPath(GetNativeLibrarySearchEnvironmentVariable(), nativeRoot);
            Environment.SetEnvironmentVariable(UsdRuntimeBuildProfile.PluginPathVariable,
                                               $"{resources.Replace('\\', '/')}/");
            var info = new NativeRuntimeInfo
            {
                DllSearchPath = nativeRoot,
                PluginSearchPath = resources,
                PluginPathEnvironmentValue = resources.Replace('\\', '/') + "/"
            };
            info.BasePaths.Add(string.IsNullOrEmpty(nativeRoot) ? resources : nativeRoot);
            int api = UsdNative.GetApiVersion();
            string version = UsdNative.GetOpenUsdVersion();
            if (api != UsdRuntimeBuildProfile.ExpectedNativeApi || version != UsdRuntimeBuildProfile.ExpectedOpenUsdVersion)
                throw new UsdExportException($"USD Toolkit native payload mismatch: API {api}, OpenUSD {version}. Reinstall one coherent built package.", info.ToDiagnosticString());
            Volatile.Write(ref runtimeConfigured, true);
            return info;
        }
    }
}