#!/usr/bin/env bash

set -euo pipefail

SOURCE="./ucp_plus.txt"
DESTINATION="$HOME/.local/share/Steam/steamapps/common/Borderlands 2/Binaries"

cp -fv -- "$SOURCE" "$DESTINATION/"
