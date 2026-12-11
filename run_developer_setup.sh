#!/bin/bash
# Install the project and development extras from PEP 621 metadata.
set -eu
cd "$(dirname "$0")"
python -m pip install -e '.[tests,optional]'
