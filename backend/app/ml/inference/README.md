# Inference

Future inference code will load approved model artifacts, calculate recommendation scores, and expose typed services to the backend service layer.

API routes should not load models directly.

`output01.py` now provides an optional lazy adapter for the separately packaged
frozen Output01 runtime. Its injected service is `app/services/output01_inference.py`.
Neither imports a DB, chooses inputs, downloads models or writes marketplace data.
The caller explicitly installs the portable code and supplies bundle/encoder paths.
See [the inference guide](../../../../docs/ml/output_01/step_8.md) before using it;
no production route or deployment is wired.

Phase1 A+C support is available via `Output01Adapter.load_ac(...)` (or explicit
`OUTPUT01_BUNDLE_DIR` / `OUTPUT01_ENCODER_DIR` through `load_ac_from_env()`). The old
loader is unchanged. See [the Phase1 guide](../../../../docs/ml/output_01/ac_integration_phase1.md)
for the pinned15-file transfer list, optional environment, typed contracts and dry-run commands.
Model/encoder assets must be staged and hash-verified before real execution; no
route, DB integration or model download is enabled.
