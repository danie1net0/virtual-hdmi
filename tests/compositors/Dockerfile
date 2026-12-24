# The image of one session of tests/compositors/run.sh, with what install.sh installs for it: a CI
# job on it installs nothing. CI builds one per session (compositors:image in .gitlab-ci.yml) and
# keeps it in the project's registry under a tag made of the session and COMPOSITORS_IMAGE_TAG,
# which tests/test_compositors_image.py ties to this file and to install.sh. The packages are
# those of the day of the build: to take Debian's newer ones, change the date below, which changes
# the tag and so builds the images again.
#
# By hand:
#   docker build --build-arg SESSION=sway -t virtual-monitor-compositors:sway tests/compositors
#   docker run --rm -v "$PWD:/project:ro" virtual-monitor-compositors:sway \
#       bash /project/tests/compositors/run.sh sway
FROM debian:trixie-slim

# Newer packages last asked for on 2026-12-23

ARG SESSION
COPY install.sh /usr/local/share/virtual-monitor/install.sh
# A build has no /.dockerenv, by which the script knows a container, so container says it. The
# package lists only serve an installation
RUN container=docker bash /usr/local/share/virtual-monitor/install.sh "$SESSION" && rm -rf /var/lib/apt/lists/*
