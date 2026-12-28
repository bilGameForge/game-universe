#!/bin/sh
# Use from a private user timer. No model creation or account writes.
set -eu
umask 077
cd "$(dirname "$0")/.."
case "${1:---all}" in
  --all) set -- --all ;;
  meshy|tripo) set -- --provider "$1" ;;
  *) echo 'Expected meshy, tripo or --all' >&2; exit 2 ;;
esac
./vault index
./vault archive
./vault sync "$@" --key-files --days 7 --limit 100
