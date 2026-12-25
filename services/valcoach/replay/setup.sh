#!/bin/bash
# one-time setup: fetch vrfkit at the pinned commit, build it, install the Python packages next to it
set -euo pipefail
COMMIT=b851b1aa4e4c34f5bae0a2786fe8ca242fb742f9; V=${VRF_HOME:-$HOME/vrf}; SRC=${VRF_SRC:-$HOME/src-review/vrfkit-up}
mkdir -p "$V"/{cargo,target-up,py,csv,work} "$SRC"
[ -d "$SRC/.git" ] || git clone -q https://github.com/yakisoba0728/vrfkit "$SRC"
[ "$(git -C "$SRC" rev-parse HEAD)" = $COMMIT ] || { git -C "$SRC" fetch -q origin $COMMIT; git -C "$SRC" checkout -q $COMMIT; }
D="sudo -n docker run --rm --user $(id -u):$(id -g) --cap-drop ALL --security-opt no-new-privileges --cpus 2 --cpu-shares 128 --memory 1600m --memory-swap 4600m -e CARGO_HOME=/cargo -e HOME=/tmp -v $SRC:/src:ro -v $V/cargo:/cargo -v $V/target-up:/target -w /src"
$D rust:1.86-slim-bookworm cargo fetch --locked
$D --network none -e CARGO_TARGET_DIR=/target rust:1.86-slim-bookworm nice -n 15 cargo build --release -p vrfkit --features export --locked --offline -j 2
sudo -n docker run --rm --user "$(id -u):$(id -g)" --cap-drop ALL -e HOME=/tmp -v "$V/py:/py" python:3.12-slim pip install -q --no-cache-dir --upgrade --target /py pyarrow==19.0.1 numpy==2.2.6
