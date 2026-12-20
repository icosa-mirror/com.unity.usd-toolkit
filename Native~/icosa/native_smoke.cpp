// Native C API smoke test. Mobile targets compile/link it; desktop hosts execute it.
#include "unity_usd_toolkit_native.h"
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <stdexcept>
#include <string>
#include <vector>

static const unsigned char kPng[] = {137,80,78,71,13,10,26,10,0,0,0,13,73,72,68,82,0,0,0,8,0,0,0,8,8,6,0,0,0,196,15,190,139,0,0,0,18,73,68,65,84,120,156,99,248,207,192,240,31,31,102,24,25,10,0,194,215,127,129,47,113,224,1,0,0,0,0,73,69,78,68,174,66,96,130};

static void require(bool value, const char* message) {
    if (!value) throw std::runtime_error(message);
}
static void check(int result, RUsdContext* context, const char* operation) {
    if (result == 0) return;
    char error[2048] = {};
    RUsd_GetLastError(context, error, sizeof(error));
    std::fprintf(stderr, "[ToolkitNative] %s: %s\n", operation, error);
    throw std::runtime_error(operation);
}
static void readStage(const std::string& path, bool geometryOnly = false) {
    RUsdContext* stage = nullptr;
    check(RUsd_OpenStage(path.c_str(), 1, &stage), stage, "open");
    try {
        char root[512] = {}, name[512] = {};
        double units = 0;
        int up = 0, meshes = 0, materials = 0;
        check(RUsd_GetImportInfo(stage, root, sizeof(root), &units, &up, &meshes, &materials), stage, "info");
        if (meshes != 1) {
            char diagnostics[4096] = {};
            int nodes = 0;
            RUsd_GetDiagnostics(stage, diagnostics, sizeof(diagnostics));
            RUsd_GetImportNodeCount(stage, &nodes);
            std::fprintf(stderr, "[ToolkitNative] FAIL: %s meshes=%d nodes=%d root=%s diagnostics=%.2000s\n",
                         path.c_str(), meshes, nodes, root, diagnostics);
            for (int i = 0; i < nodes && i < 8; ++i) {
                char node[512] = {};
                RUsdMatrix4x4 matrix = {};
                int visible = 0;
                RUsd_GetImportNodeInfo(stage, i, node, sizeof(node), &matrix, &visible);
                std::fprintf(stderr, "[ToolkitNative] node %s visible=%d\n", node, visible);
            }
            RUsdImportTimeInfo time = {};
            RUsd_GetImportTimeInfo(stage, &time);
            std::fprintf(stderr, "[ToolkitNative] import time kind=%d range=%g..%g\n",
                         time.readTimeKind, time.startTimeCode, time.endTimeCode);
            RUsd_ExportStage(stage, (path + ".snapshot.usda").c_str(), 0);
            RUsd_ExportStage(stage, (path + ".composed.usda").c_str(), 1);
            throw std::runtime_error("mesh count");
        }
        if (geometryOnly) {
            RUsd_Destroy(stage);
            return;
        }
        require(materials == 1, "material count");
        RUsdMaterial material = {};
        check(RUsd_GetImportMaterial(stage, 0, &material, name, sizeof(name)), stage, "material");
        require(material.albedoTexturePath[0] != '\0', "missing albedo asset");
        long long count = 0;
        char resolved[2048] = {};
        check(RUsd_ReadImportAsset(stage, material.albedoTexturePath, resolved, sizeof(resolved), nullptr, 0, &count),
              stage, "asset size");
        require(count == sizeof(kPng), "asset byte count");
        std::vector<unsigned char> bytes(static_cast<size_t>(count));
        check(RUsd_ReadImportAsset(stage, material.albedoTexturePath, resolved, sizeof(resolved), bytes.data(), count, &count),
              stage, "asset bytes");
        require(std::memcmp(bytes.data(), kPng, sizeof(kPng)) == 0, "texture asset bytes changed");
    } catch (...) {
        RUsd_Destroy(stage);
        throw;
    }
    RUsd_Destroy(stage);
}
int main(int argc, char** argv) {
    try {
        require(argc == 2 && RUsd_GetApiVersion() == 18, "arguments/native API");
        std::filesystem::path output = std::filesystem::u8path(argv[1]);
        std::filesystem::create_directories(output);
        std::ofstream png(output / "probe.png", std::ios::binary);
        png.write(reinterpret_cast<const char*>(kPng), sizeof(kPng));
        png.close();
        char reason[1024] = {};
        void* image = RUsd_ImageBuild(kPng, sizeof(kPng), 1, 0, 0, reason, sizeof(reason));
        require(image != nullptr, reason);
        int width=0, height=0, mode=0, mips=0, alpha=0, cols=0, rows=0, minU=0, minV=0, tiles=0;
        long long byteCount=0;
        check(RUsd_ImageInfo(image, &width, &height, &mode, &byteCount, &mips, &alpha, &cols, &rows, &minU, &minV, &tiles),
              nullptr, "image info");
        const unsigned char* pixels=RUsd_ImageData(image);
        bool pixelPass=width==8 && height==8 && mode==0 && pixels && pixels[0]==255 && pixels[1]==0 && pixels[2]==0;
        RUsd_ImageRelease(image);
        require(pixelPass, "decoded PNG dimensions/pixel");
        const char* extensions[] = {"usda", "usdc",
#if RUSD_FORMAT_PLUGINS
                                    "abc", "drc",
#endif
        };
        for (const char* extension : extensions) {
            const bool geometryOnly = !std::strcmp(extension, "abc") || !std::strcmp(extension, "drc");
            std::string path=(output / (std::string("probe.")+extension)).u8string();
            RUsdContext* stage=nullptr;
            check(RUsd_BeginExport(path.c_str(), "World", 1.f, &stage), stage, "begin export");
            RUsdVec3 points[]={{0,0,0},{1,0,0},{0,1,0}}, normals[]={{0,0,1},{0,0,1},{0,0,1}};
            RUsdVec2 uv[]={{0,0},{1,0},{0,1}};
            int indices[]={0,1,2};
            RUsdMaterial material={};
            material.r=material.g=material.b=material.a=1.f;
            material.metallic=.25f;
            material.roughness=.6f;
            material.uvScale[0]=material.uvScale[1]=1.f;
            std::strcpy(material.albedoTexturePath,"probe.png");
            check(RUsd_AddMesh(stage, "/World/Triangle", points, 3, indices, 3, normals, 3, uv, 3, &material),
                  stage,"add mesh");
            check(RUsd_EndExport(stage), stage, "end export");
            RUsd_Destroy(stage);
            readStage(path, geometryOnly);
            std::printf("[ToolkitNative] %s %s round trip passed\n", extension,
                        geometryOnly ? "mesh" : "mesh/material/texture asset");
        }
        auto source=(output/"probe.usdc").u8string(), usdz=(output/"probe.usdz").u8string();
        check(RUsd_CreateUsdzPackage(nullptr, source.c_str(), usdz.c_str(), "scene.usdc", 0), nullptr, "USDZ package");
        readStage(usdz);
        std::puts("[ToolkitNative] USDZ texture asset and PNG decode passed");
        return 0;
    } catch (const std::exception& error) {
        std::fprintf(stderr,"[ToolkitNative] FAIL: %s\n",error.what());
        return 1;
    }
}
