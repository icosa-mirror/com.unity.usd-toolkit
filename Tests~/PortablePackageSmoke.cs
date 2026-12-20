using System;
using System.IO;
using System.Linq;
using System.Reflection;
using Unity.USDToolkit;
using UnityEditor;
using UnityEditor.AssetImporters;
using UnityEngine;

public static class PortablePackageSmoke
{
    private const string Prefix = "[ToolkitPackageSmoke]";

    public static void Run()
    {
        try
        {
            UsdRuntime.InitializeAsync().GetAwaiter().GetResult();
            var info = UsdExporter.GetRuntimeInfo();
            Require(info.IsSupportedPlatform && info.NativeApiVersion == 18 && info.OpenUsdVersion == "0.27.2", $"native runtime: {info}");
            Debug.Log($"{Prefix} runtime ready: {info}; resources={info.PluginSearchPath}");
            string root = "Packages/org.icosa.usd-toolkit";
            VerifyPlugin($"{root}/Runtime/Plugins/Windows/x86_64/UnityUSDToolkitNative.dll", BuildTarget.StandaloneWindows64, "x86_64");
            VerifyPlugin($"{root}/Runtime/Plugins/Linux/x86_64/libUnityUSDToolkitNative.so", BuildTarget.StandaloneLinux64, "x86_64");
            VerifyPlugin($"{root}/Runtime/Plugins/macOS/UnityUSDToolkitNative.dylib", BuildTarget.StandaloneOSX, "AnyCPU");
            VerifyPlugin($"{root}/Runtime/Plugins/Android/arm64-v8a/libUnityUSDToolkitNative.so", BuildTarget.Android, "ARM64");
            VerifyPlugin($"{root}/Runtime/Plugins/Android/x86_64/libUnityUSDToolkitNative.so", BuildTarget.Android, "x86_64");
            var editorAssembly = AppDomain.CurrentDomain.GetAssemblies().Single(a => a.GetName().Name == "Unity.USDToolkit.Editor");
            Require(typeof(ScriptedImporter).IsAssignableFrom(editorAssembly.GetType("Unity.USDToolkit.Editor.UsdStageImporter", true)),
                    "USD asset importer missing");
            Debug.Log($"{Prefix} plugin metadata and Editor assembly passed");
            VerifyAndroidInputs(editorAssembly);

            string output = Path.GetFullPath("SmokeOutput");
            Directory.CreateDirectory(output);
            var source = new GameObject("PortableQuad");
            var mesh = new Mesh { name = "PortableQuad" };
            mesh.vertices = new[] { new Vector3(0,0,0), new Vector3(1,0,0), new Vector3(1,1,0), new Vector3(0,1,0) };
            mesh.triangles = new[] { 0,2,1,0,3,2 };
            mesh.uv = new[] { Vector2.zero, Vector2.right, Vector2.one, Vector2.up };
            mesh.RecalculateNormals();
            source.AddComponent<MeshFilter>().sharedMesh = mesh;
            var material = new Material(Shader.Find("Standard")) { name = "PortablePbr", color = Color.white };
            material.SetFloat("_Metallic", .35f);
            material.SetFloat("_Glossiness", .7f);
            material.SetTexture("_MainTex", Texture("Albedo", Color.red, false));
            material.SetTexture("_BumpMap", Texture("Normal", new Color(.5f,.5f,1,.5f), true));
            material.SetTexture("_MetallicGlossMap", Texture("Metallic", new Color(.35f,0,0,.7f), true));
            material.SetTexture("_EmissionMap", Texture("Emission", new Color(.1f,.2f,.4f), false));
            material.SetColor("_EmissionColor", Color.white);
            material.EnableKeyword("_NORMALMAP");
            material.EnableKeyword("_METALLICGLOSSMAP");
            material.EnableKeyword("_EMISSION");
            source.AddComponent<MeshRenderer>().sharedMaterial = material;
            int imports = 0;
            foreach (string extension in new[] { "usda", "usdc", "usdz" })
            {
                string path = Path.Combine(output, $"portable.{extension}");
                UsdExporter.ExportGameObject(source, path, new UsdExportOptions { ExportTextures = true });
                foreach (bool compression in new[] { false, true })
                {
                    var result = UsdImporter.Import(path, new UsdImportOptions
                    {
                        CompressTextures = compression,
                        KeepTexturesReadable = true,
                        ImportAnimation = false,
                        ImportSkinning = false,
                        ImportPhysics = false
                    });
                    Require(result.MeshCount == 1 && result.TriangleCount == 2 && result.MaterialCount == 1, "geometry/material counts");
                    var renderer = result.RootObject.GetComponentInChildren<MeshRenderer>();
                    var imported = renderer.sharedMaterial;
                    var albedo = imported.GetTexture("_MainTex") as Texture2D;
                    Require(albedo != null && albedo.width == 8 && albedo.height == 8, "albedo size");
                    Color pixel = albedo.GetPixel(0, 0);
                    Require(pixel.r > .8f && pixel.g < .2f && pixel.b < .2f, $"albedo pixel: {pixel}");
                    Require(imported.GetTexture("_BumpMap") != null && imported.GetTexture("_MetallicGlossMap") != null &&
                            imported.GetTexture("_EmissionMap") != null, "PBR texture slots");
                    var readMesh = renderer.GetComponent<MeshFilter>().sharedMesh;
                    Require(readMesh.uv.Length == readMesh.vertexCount, "UVs");
                    Debug.Log($"{Prefix} PASS {extension}; compression={compression}; texture={albedo.format}; four texture slots");
                    imports++;
                    UnityEngine.Object.DestroyImmediate(result.RootObject);
                }
            }
            VerifyEditorImport(Path.Combine(output, "portable.usdz"));
            UnityEngine.Object.DestroyImmediate(source);
            Debug.Log($"{Prefix} ALL PASS; Unity={Application.unityVersion}; imports={imports}; {info}");
        }
        catch (Exception error)
        {
            Debug.LogError($"{Prefix} FAIL {error}");
            EditorApplication.Exit(1);
            throw;
        }
    }

    private static void VerifyEditorImport(string archive)
    {
        string path = $"Assets/ToolkitSmoke-{Guid.NewGuid():N}.usdz";
        File.Copy(archive, path);
        try
        {
            AssetDatabase.ImportAsset(path, ImportAssetOptions.ForceSynchronousImport);
            var importer = AssetImporter.GetAtPath(path);
            Require(importer is ScriptedImporter && importer.GetType().Name == "UsdStageImporter", "USDZ importer registration");
            var inspector = Editor.CreateEditor(importer);
            try
            {
                Require(inspector != null && inspector.GetType().Name == "UsdStageImporterEditor", "USDZ custom inspector");
            }
            finally
            {
                UnityEngine.Object.DestroyImmediate(inspector);
            }
            importer.SaveAndReimport();
            var model = AssetDatabase.LoadAssetAtPath<GameObject>(path);
            Require(model != null && model.GetComponentInChildren<MeshRenderer>(true) != null, "USDZ model reimport");
            var assets = AssetDatabase.LoadAllAssetsAtPath(path);
            Require(assets.OfType<Mesh>().Any() && assets.OfType<Material>().Any(), "USDZ mesh and material sub-assets");
            Debug.Log($"{Prefix} PASS Editor USDZ import, inspector and reimport");
        }
        finally
        {
            AssetDatabase.DeleteAsset(path);
        }
    }

    private static void VerifyPlugin(string path, BuildTarget target, string cpu)
    {
        var importer = AssetImporter.GetAtPath(path) as PluginImporter;
        Require(importer != null && !importer.GetCompatibleWithAnyPlatform() &&
                importer.GetCompatibleWithPlatform(target), $"plugin target: {path}");
        Require(importer.GetPlatformData(target, "CPU") == cpu, $"plugin CPU: {path}");
    }

    private static void VerifyAndroidInputs(Assembly editorAssembly)
    {
        var runtime = typeof(UsdRuntime).Assembly.GetType("Unity.USDToolkit.UsdRuntimePayload", true);
        var manifest = runtime.GetProperty("Manifest", BindingFlags.Static | BindingFlags.NonPublic).GetValue(null);
        var package = UnityEditor.PackageManager.PackageInfo.FindForAssembly(typeof(UsdRuntime).Assembly);
        var processor = editorAssembly.GetType("Unity.USDToolkit.Editor.PortableRuntimeBuildProcessor", true);
        var verify = processor.GetMethod("VerifyAndroid", BindingFlags.Static | BindingFlags.NonPublic);
        verify.Invoke(null, new object[] { package.resolvedPath, manifest, "android-arm64", "aarch64-linux-android" });
        verify.Invoke(null, new object[] { package.resolvedPath, manifest, "android-x64", "x86_64-linux-android" });
        Debug.Log($"{Prefix} Unity-selected Android NDK/runtime inputs passed; no player build");
    }

    private static Texture2D Texture(string name, Color color, bool linear)
    {
        var texture = new Texture2D(8, 8, TextureFormat.RGBA32, false, linear) { name = name };
        texture.SetPixels(Enumerable.Repeat(color, 64).ToArray());
        texture.Apply();
        return texture;
    }

    private static void Require(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }
}