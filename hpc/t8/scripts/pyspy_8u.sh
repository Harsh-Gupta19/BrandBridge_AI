#!/usr/bin/env bash
# Not usable on this Mac: py-spy cannot attach to the python.org interpreter (Apple's hardened
# runtime blocks task_for_pid even for root, "Failed to open process ... Operation timed out").
# Use the in-process stack sampler instead (no sudo), which gives the same flame graphs:
#   T8_SOAK_S=240 caffeinate -dimsu hpc/t8/.venv/bin/python hpc/t8/run.py --experiment E0 \
#     --variant stacks_v2_true --shape soak --profile stacks --flag MATCHING_V2_ENABLED=true
# Output: runs/<id>/profiles/flame_busy.svg, stacks_busy.folded (speedscope.app), etc.
echo "py-spy cannot attach to the hardened python.org interpreter; see the comment in $0" >&2
exit 1
