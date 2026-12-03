#!/usr/bin/env bash
set -euo pipefail
cd ~/sdv_llm_placement
exec bash bringup/research.sh --live --dataset core --repeats 1 --model gpt-6.2-sol --confirm-settings --allow-code-mode-warning --interval 15 --deadline 14 --local-budget-ms 5000 --high-rate 5000 --workers 8 --background-iterations 1000 --selective-policy risk_aware --parallel-policy validated_cloud_priority
