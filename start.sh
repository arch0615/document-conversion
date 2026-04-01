#!/bin/bash
# DocBundle - Document Processing Server
# Usage: ./start.sh [port]

PORT=${1:-5050}

DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

# Activate virtual environment if exists
if [ -d "venv" ]; then
    source venv/bin/activate
fi

# Create directories
mkdir -p uploads output

echo "============================================"
echo "  DocBundle - Legal Document Processor"
echo "============================================"
echo "  URL:      http://0.0.0.0:$PORT"
echo "  Username: ${AUTH_USER:-admin}"
echo "  Password: ${AUTH_PASS:-docbundle2026}"
echo "============================================"
echo ""

# 1 worker + 4 threads: keeps in-memory state consistent
# while allowing concurrent requests during processing
exec gunicorn \
    --bind "0.0.0.0:$PORT" \
    --workers 1 \
    --threads 4 \
    --timeout 600 \
    --access-logfile - \
    app:app
