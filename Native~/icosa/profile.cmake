# Icosa SDK provenance gate; the stock Unity profile retains its original source checks.
if(DEFINED USD_TOOLKIT_SKIP_SOURCE_PROVENANCE)
    message(FATAL_ERROR "The Icosa profile does not support skipping SDK provenance checks.")
endif()
foreach(_required IN ITEMS RUSD_ICOSA_TARGET RUSD_ICOSA_SDK_ROOT RUSD_ICOSA_ARTIFACT OPENUSD_SRC)
    if(NOT DEFINED ${_required})
        message(FATAL_ERROR "The Icosa profile requires ${_required}")
    endif()
endforeach()
find_package(Python3 COMPONENTS Interpreter REQUIRED)
find_package(Threads REQUIRED)
set(_RUSD_PROVENANCE_COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/icosa/sdk.py" verify
    --target "${RUSD_ICOSA_TARGET}" --artifact "${RUSD_ICOSA_ARTIFACT}"
    --sdk-root "${RUSD_ICOSA_SDK_ROOT}" --source-root "${OPENUSD_SRC}")
execute_process(COMMAND ${_RUSD_PROVENANCE_COMMAND} RESULT_VARIABLE _result)
if(NOT _result EQUAL 0)
    message(FATAL_ERROR "The pinned Icosa SDK or OpenUSD source verification failed.")
endif()
get_filename_component(_actual_usd "${OPENUSD_ROOT}" REALPATH)
get_filename_component(_expected_usd "${RUSD_ICOSA_SDK_ROOT}/usd" REALPATH)
if(NOT _actual_usd STREQUAL _expected_usd)
    message(FATAL_ERROR "OPENUSD_ROOT must use the verified SDK's usd/ directory.")
endif()
list(PREPEND CMAKE_PREFIX_PATH "${RUSD_ICOSA_SDK_ROOT}/tbb")
set(TBB_DIR "${RUSD_ICOSA_SDK_ROOT}/tbb/lib/cmake/TBB" CACHE PATH "Verified SDK TBB" FORCE)
set(_RUSD_SKIP_SOURCE_PROVENANCE OFF)
set(_RUSD_UNVERIFIED_MARKER ".unverified-build")
set(_RUSD_UNSCANNED_MARKER ".unscanned-build")
set(_RUSD_SCANNED OFF)
# sdk.py has already verified the manifest against the pinned archive.
file(READ "${RUSD_ICOSA_SDK_ROOT}/sdk-manifest.json" _sdk_manifest)
string(JSON RUSD_ENABLE_DRACO_EXPORT GET "${_sdk_manifest}" profile draco)
add_custom_target(UsdToolkitSourceProvenance
    COMMAND ${_RUSD_PROVENANCE_COMMAND}
    COMMENT "Verifying the pinned Icosa SDK before compiling the Toolkit wrapper"
    VERBATIM)