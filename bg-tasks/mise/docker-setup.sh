#!/bin/sh
# Set up a Debian or Ubuntu image to run the bg-tasks with mise: mise itself, Python (the tasks
# need 3.11 or newer, newer than Ubuntu 22.04's) and Conan, installed into that Python. Run it as
# root from a Dockerfile, fetched at the same bg-ci ref as the repo's mise.toml includes:
#
#   ADD https://raw.githubusercontent.com/BigGeo-GIV/bg-ci/<ref>/bg-tasks/mise/docker-setup.sh /tmp/
#   RUN sh /tmp/docker-setup.sh
#   ENV PATH=/root/.local/share/mise/shims:$PATH \
#       MISE_TRUSTED_CONFIG_PATHS=/<repo dir>
#
# The ENV line puts Python and Conan on PATH for the later steps, and lets mise read the repo's
# mise.toml without `mise trust`. The versions below can be overridden with build arguments of
# the same names (ARG MISE_VERSION=... before the RUN).
set -eu

MISE_VERSION="${MISE_VERSION:-2026.12.6}"
PYTHON_VERSION="${PYTHON_VERSION:-3.12}"
CONAN_REQUIREMENT="${CONAN_REQUIREMENT:-conan>=2,<3}"

export DEBIAN_FRONTEND=noninteractive MISE_YES=1
if ! command -v curl >/dev/null || ! command -v git >/dev/null; then
    apt-get update
    apt-get install -y --no-install-recommends ca-certificates curl git
fi

curl -fsSL https://mise.run | MISE_VERSION="v$MISE_VERSION" MISE_INSTALL_PATH=/usr/local/bin/mise sh

mise use -g "python@$PYTHON_VERSION"
mise exec -- pip install --no-cache-dir "$CONAN_REQUIREMENT"
mise reshim

mise --version
mise exec -- python --version
mise exec -- conan --version
