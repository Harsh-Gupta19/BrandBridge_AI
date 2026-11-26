#!/usr/bin/env bash
# Archive the current commit (tracked files only) and copy it to the private Drive folder for Colab.
# Usage: scripts/cu_archive_to_drive.sh "<Drive>/BrandBridge_private/content_understanding"
set -euo pipefail
DRIVE_DIR="${1:?give the content_understanding folder on Drive}"
cd "$(git rev-parse --show-toplevel)"
if [ -n "$(git status --porcelain)" ]; then
  echo "Working tree is not clean: commit first (the archive must match a commit)." >&2
  exit 1
fi
SHA=$(git rev-parse HEAD)
TMP=$(mktemp -d)
git archive --format=tar.gz -o "$TMP/repo_$SHA.tar.gz" "$SHA"
mkdir -p "$DRIVE_DIR/code"
cp "$TMP/repo_$SHA.tar.gz" "$DRIVE_DIR/code/"   # plain cp: Drive times out with rsync's mmap
LOCAL=$(shasum -a 256 "$TMP/repo_$SHA.tar.gz" | cut -d' ' -f1)
REMOTE=$(shasum -a 256 "$DRIVE_DIR/code/repo_$SHA.tar.gz" | cut -d' ' -f1)
rm -rf "$TMP"
if [ "$LOCAL" != "$REMOTE" ]; then
  echo "Copy on Drive does not match (sha256 differs)." >&2
  exit 1
fi
echo "REPO_COMMIT = \"$SHA\""
echo "archive sha256 $LOCAL  ($DRIVE_DIR/code/repo_$SHA.tar.gz)"
