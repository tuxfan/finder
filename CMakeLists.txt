cmake_minimum_required(VERSION 3.24)
project(tuxfan_finder LANGUAGES NONE)

find_package(Python3 3.9 REQUIRED COMPONENTS Interpreter)

set(FINDER_VENV_DIR "${CMAKE_CURRENT_SOURCE_DIR}/.venv" CACHE PATH
    "Virtual environment used by the finder build targets")
set(FINDER_VENV_BIN "${FINDER_VENV_DIR}/bin")
set(FINDER_VENV_PYTHON "${FINDER_VENV_BIN}/python")

# Keep local distribution directories in sync with the Python package version.
set(finder_pyproject "${CMAKE_CURRENT_SOURCE_DIR}/pyproject.toml")
set(finder_version_script "${CMAKE_CURRENT_SOURCE_DIR}/cmake/Version.py")
set(finder_release_script "${CMAKE_CURRENT_SOURCE_DIR}/cmake/Release.py")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
    "${finder_pyproject}" "${finder_version_script}")
execute_process(
    COMMAND "${Python3_EXECUTABLE}" -B "${finder_version_script}" "${finder_pyproject}" --local
    OUTPUT_VARIABLE FINDER_VERSION
    OUTPUT_STRIP_TRAILING_WHITESPACE
    COMMAND_ERROR_IS_FATAL ANY
)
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
        "truststore; sys_platform == 'darwin' and python_version >= '3.10'"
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

add_custom_target(check-version
    COMMAND "${Python3_EXECUTABLE}" -B "${finder_version_script}" "${finder_pyproject}"
    USES_TERMINAL
    VERBATIM
)

add_custom_target(bump-version
    COMMAND "${Python3_EXECUTABLE}" -B "${finder_version_script}" "${finder_pyproject}" --bump
    USES_TERMINAL
    VERBATIM
)

add_custom_target(release-preflight
    COMMAND "${Python3_EXECUTABLE}" -B "${finder_release_script}" preflight
        --source "${CMAKE_CURRENT_SOURCE_DIR}"
    USES_TERMINAL
    VERBATIM
)

add_custom_target(prepare-release
    COMMAND "${Python3_EXECUTABLE}" -B "${finder_release_script}" prepare
        --source "${CMAKE_CURRENT_SOURCE_DIR}"
    USES_TERMINAL
    COMMENT "Selecting the release version and finalizing NEWS.md"
    VERBATIM
)

add_custom_target(tag-release
    COMMAND "${Python3_EXECUTABLE}" -B "${finder_release_script}" tag
        --source "${CMAKE_CURRENT_SOURCE_DIR}"
    DEPENDS verify
    USES_TERMINAL
    COMMENT "Committing release metadata and creating an annotated tag"
    VERBATIM
)

add_custom_target(package-release
    COMMAND "${FINDER_VENV_PYTHON}" -B "${finder_release_script}" build
        --source "${CMAKE_CURRENT_SOURCE_DIR}" --dist "${FINDER_DIST_DIR}"
    DEPENDS venv
    USES_TERMINAL
    COMMENT "Building distributions from the annotated release tag"
    VERBATIM
)

add_custom_target(upload-pypi
    COMMAND "${FINDER_VENV_PYTHON}" -B "${finder_release_script}" upload
        --source "${CMAKE_CURRENT_SOURCE_DIR}" --dist "${FINDER_DIST_DIR}"
    DEPENDS dist-check
    USES_TERMINAL
    COMMENT "Checking release provenance and uploading distributions to PyPI"
    VERBATIM
)

add_custom_target(release
    COMMAND "${CMAKE_COMMAND}" "-DFINDER_BINARY_DIR=${CMAKE_CURRENT_BINARY_DIR}"
        "-DFINDER_BUILD_CONFIG=$<CONFIG>" -P "${CMAKE_CURRENT_SOURCE_DIR}/cmake/Release.cmake"
    USES_TERMINAL
    COMMENT "Preparing, verifying, packaging, and publishing a Finder release"
    VERBATIM
)
