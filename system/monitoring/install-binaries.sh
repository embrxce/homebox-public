#!/bin/bash
# Downloads node_exporter and VictoriaMetrics single-node from GitHub releases, verifies sha256, installs to /usr/local/bin.
set -euo pipefail
NE=1.13.1; VM=1.158.0; T=$(mktemp -d); cd "$T"
curl -fsSLO https://github.com/prometheus/node_exporter/releases/download/v$NE/node_exporter-$NE.linux-amd64.tar.gz
curl -fsSLO https://github.com/prometheus/node_exporter/releases/download/v$NE/sha256sums.txt
grep " node_exporter-$NE.linux-amd64.tar.gz$" sha256sums.txt | sha256sum -c -
tar xzf node_exporter-$NE.linux-amd64.tar.gz
install -m 755 node_exporter-$NE.linux-amd64/node_exporter /usr/local/bin/node_exporter
F=victoria-metrics-linux-amd64-v$VM.tar.gz
curl -fsSLO https://github.com/VictoriaMetrics/VictoriaMetrics/releases/download/v$VM/$F
curl -fsSLO https://github.com/VictoriaMetrics/VictoriaMetrics/releases/download/v$VM/victoria-metrics-linux-amd64-v${VM}_checksums.txt
grep " $F$" victoria-metrics-linux-amd64-v${VM}_checksums.txt | sha256sum -c -
tar xzf $F && install -m 755 victoria-metrics-prod /usr/local/bin/victoria-metrics
cd / && rm -rf "$T"
