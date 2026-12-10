#!/bin/sh
# The judge alone, for another program to import and call: packets in, verdicts out. No sockets, files, page or CLI.
# Output: dist/breathd-core-py<ver>.zip, compiled modules only (no source), one per Python version given.
#   sh pack/build-core.sh            -> 3.11 and 3.13
#   sh pack/build-core.sh 3.12       -> that version
set -e
cd "$(dirname "$0")/.."
mkdir -p dist
for ver in ${@:-3.11 3.13}; do
    tag=py$(echo "$ver" | tr -d .)
    docker run --rm -v "$PWD":/src:ro -v "$PWD/dist":/dist "python:$ver-slim" sh -ec '
        mkdir -p /w/breathd && cd /src/breathd
        cp __init__.py candidates.py classify.py judge.py model.py motion.py presence.py /w/breathd/
        python -m compileall -q -b /w/breathd && rm /w/breathd/*.py
        cp /src/pack/CORE.txt /w/README.txt
        cd /w && rm -f /dist/breathd-core-'"$tag"'.zip && python -m zipfile -c /dist/breathd-core-'"$tag"'.zip breathd README.txt
        chown '"$(id -u):$(id -g)"' /dist/breathd-core-'"$tag"'.zip'
    echo "dist/breathd-core-$tag.zip"
done
