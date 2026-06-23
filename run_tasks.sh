#!/bin/bash
# ── Upahaar Rewards — Background Task Runner ───────────────────────────
# Add to crontab:
#   # Daily: Expire points at 2:00 AM
#   0 2 * * * /path/to/backend/run_tasks.sh expire-points >> /var/log/upahaar/tasks.log 2>&1
#   # Daily: Check low stock at 3:00 AM
#   0 3 * * * /path/to/backend/run_tasks.sh check-low-stock >> /var/log/upahaar/tasks.log 2>&1
#   # Weekly: Notify expiring points on Monday at 4:00 AM
#   0 4 * * 1 /path/to/backend/run_tasks.sh notify-expiring-points >> /var/log/upahaar/tasks.log 2>&1

set -euo pipefail

# ── Configuration ─────────────────────────────────────────────────────
API_BASE_URL="${API_BASE_URL:-http://localhost:8000/api/v1}"
ADMIN_EMAIL="${ADMIN_EMAIL:-admin@upahaar.app}"
ADMIN_PASSWORD="${ADMIN_PASSWORD:-Admin@123456}"
DAYS_BEFORE="${DAYS_BEFORE:-30}"
LOW_STOCK_THRESHOLD="${LOW_STOCK_THRESHOLD:-5}"

# ── Helper: Get admin token ──────────────────────────────────────────
get_admin_token() {
    local response
    response=$(curl -s --max-time 10 \
        -X POST "${API_BASE_URL}/auth/login" \
        -H "Content-Type: application/json" \
        -d "{\"email\":\"${ADMIN_EMAIL}\",\"password\":\"${ADMIN_PASSWORD}\"}")
    
    echo "$response" | python3 -c "
import sys, json
try:
    d = json.load(sys.stdin)
    print(d.get('access_token', ''))
except Exception:
    print('')
    sys.exit(1)
"
}

# ── Helper: Call a task endpoint ─────────────────────────────────────
call_task() {
    local endpoint="$1"
    local token="$2"
    shift 2
    local extra_params="$*"

    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Running: ${endpoint} ${extra_params}"

    local response
    response=$(curl -s --max-time 60 \
        -X POST "${API_BASE_URL}/tasks/${endpoint}" \
        -H "Authorization: Bearer ${token}" \
        -H "Content-Type: application/json" \
        ${extra_params:+ -d "${extra_params}"})

    local exit_code=$?
    if [ $exit_code -ne 0 ]; then
        echo "[ERROR] curl failed with exit code ${exit_code}"
        return 1
    fi

    echo "[RESULT] ${response}"
    echo ""
}

# ── Main ─────────────────────────────────────────────────────────────
main() {
    local action="${1:-}"

    if [ -z "${action}" ]; then
        echo "Usage: $0 <action>"
        echo "Actions: expire-points | check-low-stock | notify-expiring-points | all"
        exit 1
    fi

    echo "================================================================"
    echo "  Upahaar Task Runner"
    echo "  API: ${API_BASE_URL}"
    echo "  Time: $(date '+%Y-%m-%d %H:%M:%S')"
    echo "================================================================"

    # Get admin token
    echo "[AUTH] Obtaining admin token..."
    local token
    token=$(get_admin_token)
    if [ -z "${token}" ]; then
        echo "[ERROR] Failed to obtain admin token. Check credentials and API availability."
        exit 1
    fi
    echo "[AUTH] Token obtained successfully"

    case "${action}" in
        expire-points)
            call_task "expire-points" "${token}"
            ;;
        check-low-stock)
            call_task "check-low-stock" "${token}" "{\"threshold\": ${LOW_STOCK_THRESHOLD}}"
            ;;
        notify-expiring-points)
            call_task "notify-expiring-points" "${token}" "{\"days_before\": ${DAYS_BEFORE}}"
            ;;
        all)
            call_task "expire-points" "${token}"
            call_task "check-low-stock" "${token}" "{\"threshold\": ${LOW_STOCK_THRESHOLD}}"
            call_task "notify-expiring-points" "${token}" "{\"days_before\": ${DAYS_BEFORE}}"
            ;;
        *)
            echo "[ERROR] Unknown action: ${action}"
            echo "Actions: expire-points | check-low-stock | notify-expiring-points | all"
            exit 1
            ;;
    esac

    echo "================================================================"
    echo "  Task '${action}' completed"
    echo "================================================================"
}

main "$@"
