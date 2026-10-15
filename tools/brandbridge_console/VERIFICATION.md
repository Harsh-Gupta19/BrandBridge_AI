# Verification of console version 1

Built against the supplied `BrandBridge_Latest.zip` containing importer revision
0010, text-embedding revision 0011 and annotation revision 0012. The upload has no
`.git` directory, so the build snapshot correctly reports Git metadata unavailable;
your real checkout is inspected at runtime.

## Completed checks

- Standard-library synthetic tests: argument construction, optional limits,
  validation errors, path spaces and shell metacharacters, UUID/dimension/revision
  checks, actual model-registry metadata/migration head discovery, missing
  prerequisites and secret redaction.
- Supervisor tests: stdout/stderr streaming, success/failure exit codes, cancellation
  including a descendant process, persisted history, recovery of active runs,
  interrupted-supervisor reconciliation and validation gate invalidation after
  changing result bytes.
- Escaping of untrusted text in side-by-side comparison HTML.
- Headless `python -m tools.brandbridge_console --check` succeeds and lists actual
  prerequisites. All Python console files compile.
- The repository's real `scripts/package_embedding_runtime.py` ran through the
  console supervisor: completed with exit code 0; produced/copied the 15-entry
  inference-code ZIP. No data, secrets or model weights were packaged.
- The actual portable CLI's `--help` works from `backend/`.
- Database probe correctly reports `unavailable` for the build interpreter's missing
  SQLAlchemy dependency rather than claiming a working connection.
- GUI launch without a display produces an actionable graphical-desktop message.

The final test count and installer verification are recorded in the supplied
`BUILD_REPORT.md`.

## Requires a trial on your Mac

This build environment has Tkinter but no graphical display. Graphical layout,
file dialogs and actual desktop importer/annotation launch were not visually
verified. Backend database and ML dependencies/services are absent here, so real
PostgreSQL connectivity, migrated-table workflows, full embedding/search jobs,
GPU/device support and actual portable imports were not executed. No full model
download, embedding generation or database write was performed for testing.

Start the GUI, refresh Overview and resolve any reported missing prerequisite.
Try read-only source preview/status first. Then choose small approved runs through
your normal workflow. The existing importer retains its validation-before-commit
controls; the console's portable commit additionally requires matching validated
input bytes.
