#!/usr/bin/env bash
set -euo pipefail
curl -s http://localhost:9000/inquiries \
  -H 'content-type: application/json' \
  -d '{"text": "How do I reset my password?"}' | tee /dev/stderr
