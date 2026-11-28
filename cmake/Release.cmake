if(NOT DEFINED FINDER_BINARY_DIR OR FINDER_BINARY_DIR STREQUAL "")
    message(FATAL_ERROR "FINDER_BINARY_DIR is required")
endif()

set(config_args)
if(DEFINED FINDER_BUILD_CONFIG AND NOT FINDER_BUILD_CONFIG STREQUAL "")
    list(APPEND config_args --config "${FINDER_BUILD_CONFIG}")
endif()

# Separate invocations reload the CMake configuration after a version bump.
foreach(stage release-preflight update-deps prepare-release tag-release package-release upload-pypi)
    message(STATUS "Release: ${stage}")
    execute_process(
        COMMAND "${CMAKE_COMMAND}" --build "${FINDER_BINARY_DIR}"
            ${config_args} --target "${stage}"
        RESULT_VARIABLE stage_result
    )
    if(NOT stage_result STREQUAL "0")
        message(FATAL_ERROR "Release stopped: ${stage} failed (${stage_result})")
    endif()
endforeach()
