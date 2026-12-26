#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
mkdir -p target/verify
python3 -m unittest discover -v -s tests >target/verify/tests.log 2>&1 || { cat target/verify/tests.log; exit 1; }
cat target/verify/tests.log
