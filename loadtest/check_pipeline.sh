#!/usr/bin/env bash
# Test T1: functional connectivity EC2 <-> S3 <-> RDS through the ALB.
# Calls /health/deep N times. Each call runs, on whichever instance answers:
#   an RDS query (SELECT COUNT(*) FROM users over TLS),
#   an S3 write + read + delete (healthcheck/<instance>.txt, SSE-S3, HTTPS),
#   and a Tesseract version check.
#
#   bash loadtest/check_pipeline.sh http://<alb-dns> <LOADTEST_TOKEN> [count]
set -uo pipefail

URL="${1:?usage: check_pipeline.sh <alb-url> <token> [count]}"
TOKEN="${2:?missing LOADTEST_TOKEN}"
COUNT="${3:-20}"
LOG="pipeline_check_$(date +%Y%m%d_%H%M%S).log"
pass=0

for i in $(seq 1 "$COUNT"); do
    body=$(curl -s -m 15 -w '\n%{http_code}' -H "X-Test-Token: $TOKEN" "${URL%/}/health/deep")
    code=$(tail -n1 <<<"$body"); json=$(sed '$d' <<<"$body")
    line=$(python3 - "$code" "$json" <<'PY'
import json, sys
code, raw = sys.argv[1], sys.argv[2]
try:
    d = json.loads(raw); c = d["checks"]
    print(f"HTTP {code}  {d['instance']:<20} {d['az']:<11} "
          f"db={'OK' if c['database']['ok'] else 'FAIL'}({c['database'].get('ms','-')}ms) "
          f"s3={'OK' if c['s3']['ok'] else 'FAIL'}({c['s3'].get('ms','-')}ms) "
          f"ocr={'OK' if c['ocr']['ok'] else 'FAIL'}")
except Exception:
    print(f"HTTP {code}  unexpected response: {raw[:120]!r}")
PY
)
    printf '%2d %s %s\n' "$i" "$(date +%H:%M:%S)" "$line" | tee -a "$LOG"
    [[ "$code" == 200 ]] && pass=$((pass + 1))
    sleep 1
done

echo "Passed $pass/$COUNT. AZs that answered:" | tee -a "$LOG"
grep -o 'us-east-1[a-z]' "$LOG" | sort | uniq -c | tee -a "$LOG"
echo "Log saved to $LOG"
[[ $pass -eq $COUNT ]]
