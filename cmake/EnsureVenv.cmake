if(EXISTS "${FINDER_VENV_PYTHON}")
    return()
endif()

message(STATUS "Creating finder virtual environment at ${FINDER_VENV_DIR}")
execute_process(
    COMMAND "${FINDER_BOOTSTRAP_PYTHON}" -m venv --prompt finder "${FINDER_VENV_DIR}"
    RESULT_VARIABLE venv_result
)
if(NOT venv_result STREQUAL "0")
    message(FATAL_ERROR "Could not create the finder virtual environment")
endif()
