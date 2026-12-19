#!/usr/bin/env bash
# Stop the shelf agent (matches the module entry point, spares other python).
pkill -TERM -f "shelf_agent.app" && echo "stop signal sent" || echo "agent not running"
