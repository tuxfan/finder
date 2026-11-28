cmake_minimum_required(VERSION 3.24)
project(tuxfan_finder LANGUAGES NONE)

find_package(Python3 3.9 REQUIRED COMPONENTS Interpreter)

set(FINDER_VENV_DIR "${CMAKE_CURRENT_SOURCE_DIR}/.venv" CACHE PATH
    "Virtual environment used by the finder build targets")
set(FINDER_VENV_BIN "${FINDER_VENV_DIR}/bin")
set(FINDER_VENV_PYTHON "${FINDER_VENV_BIN}/python")

# Keep local distribution directories in sync with the Python package version.
set(finder_pyproject "${CMAKE_CURRENT_SOURCE_DIR}/pyproject.toml")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${finder_pyproject}")
file(STRINGS "${finder_pyproject}" finder_version_line REGEX "^version[ \t]*=")
if(NOT finder_version_line MATCHES "^version[ \t]*=[ \t]*\"([^\"]+)\"")
    message(FATAL_ERROR "Could not read the project version from pyproject.toml")
endif()
set(FINDER_VERSION "${CMAKE_MATCH_1}")
set(FINDER_DIST_DIR "${CMAKE_CURRENT_BINARY_DIR}/dist/${FINDER_VERSION}")

add_custom_target(clean-all
    COMMAND "${CMAKE_COMMAND}"
        "-DFINDER_SOURCE_DIR=${CMAKE_CURRENT_SOURCE_DIR}"
        "-DFINDER_BINARY_DIR=${CMAKE_CURRENT_BINARY_DIR}"
        "-DFINDER_VENV_DIR=${FINDER_VENV_DIR}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/cmake/Clean.cmake"
    COMMENT "Removing generated finder files and keeping the CMake configuration"
    VERBATIM
)

add_custom_target(venv
    COMMAND "${CMAKE_COMMAND}"
        "-DFINDER_BOOTSTRAP_PYTHON=${Python3_EXECUTABLE}"
        "-DFINDER_VENV_DIR=${FINDER_VENV_DIR}"
        "-DFINDER_VENV_PYTHON=${FINDER_VENV_PYTHON}"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/cmake/EnsureVenv.cmake"
    VERBATIM
)

add_custom_target(install-editable ALL
    COMMAND "${FINDER_VENV_PYTHON}" -m pip install --editable "${CMAKE_CURRENT_SOURCE_DIR}"
    COMMAND "${FINDER_VENV_BIN}/finder" completion install
    DEPENDS venv
    USES_TERMINAL
    COMMENT "Installing tuxfan-finder in editable mode"
    VERBATIM
)

add_custom_target(update-deps
    COMMAND "${FINDER_VENV_PYTHON}" -m pip install --upgrade pip setuptools wheel build twine
    DEPENDS venv
    USES_TERMINAL
    COMMENT "Installing or upgrading Python build and validation tools"
    VERBATIM
)

add_custom_target(pip-check
    COMMAND "${FINDER_VENV_PYTHON}" -m pip check
    DEPENDS install-editable
    USES_TERMINAL
    VERBATIM
)

add_custom_target(verify
    COMMAND "${FINDER_VENV_BIN}/finder" test-view --help
    COMMAND "${FINDER_VENV_BIN}/finder" set-view --help
    COMMAND "${FINDER_VENV_BIN}/finder" completion --help
    DEPENDS pip-check
    USES_TERMINAL
    COMMENT "Checking the installed finder commands"
    VERBATIM
)

add_custom_target(package
    COMMAND "${FINDER_VENV_PYTHON}" -m build --no-isolation --outdir "${FINDER_DIST_DIR}"
    WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}"
    DEPENDS verify
    USES_TERMINAL
    COMMENT "Building wheel and source distribution in ${FINDER_DIST_DIR}"
    VERBATIM
)

add_custom_target(dist-check
    COMMAND "${FINDER_VENV_PYTHON}" -m twine check --strict
        "${FINDER_DIST_DIR}/tuxfan_finder-${FINDER_VERSION}-py3-none-any.whl"
        "${FINDER_DIST_DIR}/tuxfan_finder-${FINDER_VERSION}.tar.gz"
    DEPENDS venv
    USES_TERMINAL
    COMMENT "Checking the built Python distributions"
    VERBATIM
)
