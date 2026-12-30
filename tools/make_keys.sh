#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
#
# Makes your own set of release keys: one key pair for each group of system apps,
# and one for each module that your build signs.
#
#   make_keys.sh ~/my-keys "Your name or project"
#
# Run it once, on your own computer. The name ends up on every certificate, and
# anyone with your build can read it.
#
# Look after this directory. If you lose the keys, the people who installed your
# build have to wipe their device to get another update. If someone else gets
# them, they can sign updates in your name. The files have no password, because
# release.py can't ask for one.

set -euo pipefail

APP_KEYS="bluetooth media networkstack nfc platform releasekey sdk_sandbox shared"
MODULE_LIST="$(cd "$(dirname "$0")" && pwd)/module_keys.txt"
VALID_DAYS=10950 # 30 years

stop() {
    echo "$1" >&2
    exit 1
}

make_key() {
    local file="$keys/$1" bits=$2
    openssl genrsa -out "$file.pem" "$bits" 2>/dev/null
    openssl req -new -x509 -sha256 -key "$file.pem" -out "$file.x509.pem" \
        -days "$VALID_DAYS" -subj "/CN=$owner"
    openssl pkcs8 -topk8 -nocrypt -in "$file.pem" -outform DER -out "$file.pk8"
}

[ $# -eq 2 ] || stop "Usage: $(basename "$0") NEW_DIRECTORY \"YOUR NAME OR PROJECT\""
keys=$1
owner=$2

[ -n "$owner" ] || stop "The certificates need a name."
[[ $owner != *[/=]* ]] || stop "The name can't have a / or = in it."
[ ! -e "$keys" ] || stop "$keys already exists. Pick a new directory, so that no old keys get lost."
parent=$(dirname "$keys")
[ -d "$parent" ] || stop "$parent doesn't exist."
if git -C "$parent" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    stop "$parent is in a Git repository. Keep your keys somewhere you can't push them by accident."
fi

# Only you can read the files.
umask 077
mkdir "$keys"

echo "Making your keys. This takes less than a minute on most computers."
for name in $APP_KEYS; do
    make_key "$name" 2048
    rm "$keys/$name.pem" # Only modules need this file.
done
while read -r module; do
    make_key "$module" 4096
done < "$MODULE_LIST"

echo "Done: $(find "$keys" -name '*.pk8' | wc -l) key pairs in $keys."
echo "Copy them to a second safe place now, before you sign anything."
