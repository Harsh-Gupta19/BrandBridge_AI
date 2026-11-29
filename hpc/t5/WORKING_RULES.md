# Working rules: which folder is for what

| Folder | Branch | Use |
|---|---|---|
| `C:\BrandBridgeAI2\BrandBridge_AI` | `Manjusha-Data-pipeline-workflow` | **Topic 5 only** (HPC performance work) |
| `C:\BrandBridgeAI2\BrandBridge_AI_fixes` | `Manjusha-fixes` | fixes outside Topic 5 and Azure work (a git worktree of the same repository) |

- **Never switch branches or stash in the Topic 5 folder.** Other work goes to the fixes
  folder, which has its own branch and working tree, so it cannot change this one.
- **No other work while an idle run is going** (`hpc/t5/baseline/run_baseline.sh`): no
  builds, tests or servers in any folder, and close VS Code. The run's pre-flight lists every
  worktree and warns about uncommitted changes or a Python process working inside another one.
- **Only Topic 5 scripts may use `127.0.0.1:56450`** (the `bb-t5-throwaway` container). Nothing
  else, from either folder, points a `DATABASE_URL` or a tool at it.
