"""Content-understanding bundles v1.1 in production (shadow mode, D201-D205).

runtime.BundleRuntime loads and runs the three bundles (C1 alone for OUTPUT01 with category via
S2; A + rules for commercial intent and language); schema_v2 maps a result to the stored rows.
peft is never imported: the C1 LoRA update is added to the pinned base e5 at load time.
"""
