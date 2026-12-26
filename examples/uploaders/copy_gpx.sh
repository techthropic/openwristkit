#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copy the route to a folder another program watches (Wanderer, Dawarich, a synced folder...).
# As a hook: on_workout = ["sh", "/path/to/copy_gpx.sh", "/path/to/folder"]
[ -f "$2/route.gpx" ] || exit 0
cp "$2/route.gpx" "$1/$(basename "$2").gpx"
