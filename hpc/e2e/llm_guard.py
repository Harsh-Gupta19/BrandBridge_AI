"""Which LLM settings the app resolves in each e2e path. Prints names, set/unset and hosts, never
values. Exit 1 if any slot with a key points anywhere but 127.0.0.1.

    python hpc/e2e/llm_guard.py direct    # generate-all and the checks (environment only)
    python hpc/e2e/llm_guard.py harness   # flows, search rebuild, ingest (harness env)
"""
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

repo = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(repo / "backend"), str(repo)]
mode = sys.argv[1]
if mode == "harness":
    from hpc.t5.flows import harness as H

    env = H.prepare_env(os.environ["DATABASE_URL"], repo / "profiles" / "flows" / "guard",
                        "http://127.0.0.1:9")
    H.import_app(env)
from app.ai.llm import provider  # noqa: E402
from app.core.config import settings  # noqa: E402

bad = False
env_file = Path(settings.model_config["env_file"])
print(f"[{mode}] root .env present: {env_file.is_file()}")
for slot, ok in (("llm", provider.is_configured), ("llm_fallback", provider.fallback_configured),
                 ("llm_fallback2", provider.fallback2_configured)):
    key = getattr(settings, f"{slot}_api_key")
    has_key = bool(key and key.get_secret_value().strip())
    url = getattr(settings, f"{slot}_base_url") or ""
    host = urlsplit(url).hostname or "(unset)"
    fake = has_key and key.get_secret_value() == "t5-fake-key-not-a-real-provider"
    state = "unset" if not has_key else ("set: the harness fake key" if fake else "SET: OTHER KEY")
    print(f"  {slot.upper()}_API_KEY {state}; {slot.upper()}_BASE_URL host {host}; "
          f"configured: {ok()}")
    bad |= has_key and (not fake or host != "127.0.0.1")
others = [n for n, v in settings if n.endswith("_api_key") and not n.startswith("llm") and v]
print(f"  other *_api_key settings that are set: {others or 'none'}")
print(f"  AI_CHAINS_ENABLED {settings.ai_chains_enabled}; AI_PROVIDER_ORDER {settings.ai_provider_order}")
print("RESULT:", "UNSAFE" if bad or others else "no real provider can be called")
sys.exit(1 if bad or others else 0)
