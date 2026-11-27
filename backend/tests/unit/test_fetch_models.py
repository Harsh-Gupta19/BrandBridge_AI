"""scripts/fetch_models.py with in-memory blob stores (no network, no Azure).

Both auth modes are covered: SAS (standard-library REST client, urlopen mocked) and managed
identity (azure.identity / azure.storage.blob replaced by fakes in sys.modules)."""

import hashlib
import io
import json
import sys
import types
import urllib.error

import pytest

from scripts import fetch_models as fm

FILES = {
    "README.md": b"models",
    "output01/bundle/bundle.json": b"{}",
    "output01/encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98/model.safetensors": b"weights" * 9,
    "output02/bundle/bundle.json": b"{}",
    "output03/bundle/config.json": b"{}",
}
SECRET = "sv=2026&sig=TOPSECRETSIG"


def sums(files):
    return "".join(f"{hashlib.sha256(d).hexdigest()}  {n}\n" for n, d in files.items()).encode()


class FakeStore:
    def __init__(self, release, files, sums_body=None):
        self.blobs = {f"{release}/{n}": d for n, d in files.items()}
        self.blobs[f"{release}/SHA256SUMS"] = sums_body if sums_body is not None else sums(files)
        self.downloads = []

    def list(self, prefix):
        return [n for n in self.blobs if n.startswith(prefix)]

    def chunks(self, name):
        self.downloads.append(name)
        data = self.blobs[name]
        yield from (data[i:i + 5] for i in range(0, len(data), 5))  # several chunks per file


def fetched(tmp_path, store, release="rel_1"):
    return fm.fetch(release, store, cache=tmp_path)


# ---- download and verification ---------------------------------------------------------------

def test_verified_release_lands_in_the_cache(tmp_path):
    result = fetched(tmp_path, FakeStore("rel_1", FILES))
    assert result["cache"] == "miss" and result["files"] == len(FILES)
    assert result["bytes"] == sum(map(len, FILES.values())) + len(sums(FILES))
    assert (tmp_path / "rel_1" / "output01/bundle/bundle.json").read_bytes() == b"{}"
    assert fm.verify_release(tmp_path / "rel_1") is None
    paths = result["paths"]
    assert paths["OUTPUT01_ENCODER_DIR"].endswith(
        "rel_1/output01/encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98")
    assert set(paths) == {"OUTPUT01_BUNDLE_DIR", "OUTPUT01_ENCODER_DIR", "OUTPUT02_BUNDLE_DIR",
                          "OUTPUT03_BUNDLE_DIR"}
    assert not list(tmp_path.glob(".*partial*"))


def test_a_checksum_mismatch_keeps_nothing(tmp_path):
    store = FakeStore("rel_1", FILES)
    store.blobs["rel_1/output02/bundle/bundle.json"] = b"tampered"
    with pytest.raises(fm.FetchError, match="Checksum mismatch: output02/bundle/bundle.json"):
        fetched(tmp_path, store)
    assert list(tmp_path.iterdir()) == []


class FlakyStore(FakeStore):
    """The first ``bad`` downloads of one file arrive damaged (a dropped transfer)."""

    def __init__(self, release, files, flaky, bad):
        super().__init__(release, files)
        self.flaky, self.bad = f"{release}/{flaky}", bad

    def chunks(self, name):
        if name == self.flaky and self.bad:
            self.bad -= 1
            self.downloads.append(name)
            yield self.blobs[name][:-1]  # a short read
            return
        yield from super().chunks(name)


def test_one_bad_transfer_is_fetched_again_and_counted(tmp_path):
    store = FlakyStore("rel_1", FILES, "README.md", bad=1)
    result = fetched(tmp_path, store)
    assert result["cache"] == "miss" and result["retries"] == 1
    assert store.downloads.count("rel_1/README.md") == 2
    assert fm.verify_release(tmp_path / "rel_1") is None


def test_a_file_that_never_verifies_fails_closed_after_three_attempts(tmp_path):
    store = FlakyStore("rel_1", FILES, "README.md", bad=99)
    with pytest.raises(fm.FetchError, match=r"Checksum mismatch: README.md \(3 attempts\)"):
        fetched(tmp_path, store)
    assert store.downloads.count("rel_1/README.md") == fm.ATTEMPTS
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("change", ["extra", "missing"])
def test_release_and_sums_must_list_the_same_files(tmp_path, change):
    store = FakeStore("rel_1", FILES)
    if change == "extra":
        store.blobs["rel_1/unlisted.bin"] = b"x"
    else:
        del store.blobs["rel_1/README.md"]
    with pytest.raises(fm.FetchError, match="differ: 1 unlisted, 0 missing" if change == "extra"
                       else "differ: 0 unlisted, 1 missing"):
        fetched(tmp_path, store)
    assert list(tmp_path.iterdir()) == []
    assert store.downloads == ["rel_1/SHA256SUMS"]  # nothing else is downloaded


def test_an_unknown_release_fails_with_a_clear_message(tmp_path):
    with pytest.raises(fm.FetchError, match="Release rel_9 not found: no blobs under rel_9/"):
        fetched(tmp_path, FakeStore("rel_1", FILES), release="rel_9")


def test_a_release_without_sums_is_refused(tmp_path):
    store = FakeStore("rel_1", FILES)
    del store.blobs["rel_1/SHA256SUMS"]
    with pytest.raises(fm.FetchError, match="has no SHA256SUMS"):
        fetched(tmp_path, store)
    assert store.downloads == []


# ---- the cache -------------------------------------------------------------------------------

def test_a_verified_cached_copy_is_not_downloaded_again(tmp_path):
    fetched(tmp_path, FakeStore("rel_1", FILES))
    again = FakeStore("rel_1", FILES)
    result = fetched(tmp_path, again)
    assert result["cache"] == "hit" and result["bytes"] == 0 and result["files"] == len(FILES)
    assert again.downloads == []


@pytest.mark.parametrize("damage", ["edit", "delete", "extra"])
def test_a_cached_copy_that_does_not_verify_is_replaced(tmp_path, damage):
    fetched(tmp_path, FakeStore("rel_1", FILES))
    cached = tmp_path / "rel_1"
    if damage == "edit":
        (cached / "README.md").write_bytes(b"changed")
    elif damage == "delete":
        (cached / "README.md").unlink()
    else:
        (cached / "stray.txt").write_bytes(b"x")
    assert fm.verify_release(cached) is not None
    store = FakeStore("rel_1", FILES)
    result = fetched(tmp_path, store)
    assert result["cache"] == "miss" and len(store.downloads) == len(FILES) + 1
    assert fm.verify_release(cached) is None and not (cached / "stray.txt").exists()


# ---- names and paths -------------------------------------------------------------------------

@pytest.mark.parametrize("release", ["../up", "a/b", "", "-x"])
def test_release_names_are_plain_folder_names(tmp_path, release):
    with pytest.raises(fm.FetchError):
        fm.fetch(release, FakeStore("rel", FILES), cache=tmp_path)


def test_paths_may_not_leave_the_release_folder(tmp_path):
    bad = dict(FILES, **{"../escape.txt": b"x"})
    with pytest.raises(fm.FetchError, match="leaves the release folder"):
        fetched(tmp_path, FakeStore("rel_1", bad))


# ---- auth mode 1: SAS (standard library) ------------------------------------------------------

class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def sas_env(**extra):
    return {fm.ACCOUNT: "acct", fm.CONTAINER: "models", fm.SAS: "?" + SECRET, **extra}


def test_sas_set_selects_the_sas_store_and_signs_every_request(tmp_path, monkeypatch):
    store, mode = fm.store_from_env(sas_env())
    assert mode == "sas" and isinstance(store, fm.SasBlobStore)
    blobs = FakeStore("rel_1", FILES).blobs
    seen = []

    def urlopen(url, timeout):
        seen.append(url)
        path = url.split("/models", 1)[1]
        if path.startswith("?"):
            names = "".join(f"<Blob><Name>{n}</Name></Blob>" for n in blobs)
            return FakeResponse(f"<EnumerationResults><Blobs>{names}</Blobs>"
                                "<NextMarker/></EnumerationResults>".encode())
        return FakeResponse(blobs[path.lstrip("/").split("?")[0]])

    monkeypatch.setattr(fm.urllib.request, "urlopen", urlopen)
    result = fm.fetch("rel_1", store, cache=tmp_path)
    assert result["cache"] == "miss" and fm.verify_release(tmp_path / "rel_1") is None
    assert seen and all(url.endswith(SECRET) for url in seen)
    assert all(url.startswith("https://acct.blob.core.windows.net/models") for url in seen)


def test_a_sas_read_shorter_than_content_length_is_an_error(monkeypatch):
    response = FakeResponse(b"only part")
    response.headers = {"Content-Length": "100"}
    monkeypatch.setattr(fm.urllib.request, "urlopen", lambda url, timeout: response)
    store = fm.SasBlobStore("acct", "models", SECRET)
    with pytest.raises(fm.FetchError, match=r"Blob read incomplete \(9 of 100 bytes\)"):
        list(store.chunks("rel_1/README.md"))


@pytest.mark.parametrize("failure", [
    urllib.error.HTTPError("https://acct/x?" + SECRET, 403, "Forbidden", {}, None),
    OSError("connection refused for https://acct/x?" + SECRET),
])
def test_failed_sas_requests_never_show_the_sas_or_the_url(monkeypatch, failure):
    store = fm.SasBlobStore("acct", "models", "?" + SECRET)

    def boom(url, timeout):
        raise failure

    monkeypatch.setattr(fm.urllib.request, "urlopen", boom)
    with pytest.raises(fm.FetchError) as error:
        list(store.chunks("rel_1/SHA256SUMS"))
    message = str(error.value)
    assert "TOPSECRETSIG" not in message and "https" not in message
    assert error.value.__cause__ is None and error.value.__suppress_context__
    assert message == ("Blob request failed (HTTP 403)." if isinstance(failure, urllib.error.HTTPError)
                       else "Blob request failed (OSError).")


# ---- auth mode 2: managed identity (azure-identity, mocked) -----------------------------------

class FakeAzureError(Exception):
    status_code = 403
    error_code = "AuthorizationPermissionMismatch"


@pytest.fixture
def fake_azure(monkeypatch):
    """azure.identity.DefaultAzureCredential and azure.storage.blob.ContainerClient fakes."""
    state = {"blobs": FakeStore("rel_1", FILES).blobs, "fail": False, "credential": None,
             "client": None}

    class DefaultAzureCredential:
        def __init__(self, **kwargs):
            state["credential"] = kwargs

    class Downloader:
        def __init__(self, data):
            self.data = data

        def chunks(self):
            yield from (self.data[i:i + 7] for i in range(0, len(self.data), 7))

    class ContainerClient:
        def __init__(self, account_url, container_name, credential):
            state["client"] = (account_url, container_name, type(credential).__name__)

        def list_blob_names(self, name_starts_with):
            if state["fail"]:
                raise FakeAzureError("denied https://acct.blob.core.windows.net/models")
            return [n for n in state["blobs"] if n.startswith(name_starts_with)]

        def download_blob(self, name, max_concurrency):
            return Downloader(state["blobs"][name])

    identity = types.ModuleType("azure.identity")
    identity.DefaultAzureCredential = DefaultAzureCredential
    blob = types.ModuleType("azure.storage.blob")
    blob.ContainerClient = ContainerClient
    for name, module in (("azure", types.ModuleType("azure")), ("azure.identity", identity),
                         ("azure.storage", types.ModuleType("azure.storage")),
                         ("azure.storage.blob", blob)):
        monkeypatch.setitem(sys.modules, name, module)
    return state


def test_without_a_sas_the_managed_identity_is_used(tmp_path, fake_azure):
    store, mode = fm.store_from_env({fm.ACCOUNT: "acct", fm.CONTAINER: "models"})
    assert mode == "managed_identity" and isinstance(store, fm.IdentityBlobStore)
    assert fake_azure["client"] == ("https://acct.blob.core.windows.net", "models",
                                    "DefaultAzureCredential")
    assert fake_azure["credential"] == {"exclude_interactive_browser_credential": True}
    result = fm.fetch("rel_1", store, cache=tmp_path)
    assert result["cache"] == "miss" and fm.verify_release(tmp_path / "rel_1") is None


def test_an_empty_sas_also_means_managed_identity(fake_azure):
    _, mode = fm.store_from_env({fm.ACCOUNT: "acct", fm.CONTAINER: "models", fm.SAS: ""})
    assert mode == "managed_identity"


def test_identity_errors_carry_the_class_and_status_only(tmp_path, fake_azure):
    fake_azure["fail"] = True
    store, _ = fm.store_from_env({fm.ACCOUNT: "acct", fm.CONTAINER: "models"})
    with pytest.raises(fm.FetchError) as error:
        fm.fetch("rel_1", store, cache=tmp_path)
    assert str(error.value) == ("Blob request failed (FakeAzureError, HTTP 403, "
                                "AuthorizationPermissionMismatch).")
    assert error.value.__cause__ is None


# ---- the command -----------------------------------------------------------------------------

def test_missing_settings_are_named_by_key_only(tmp_path, capsys):
    assert fm.main(["rel_1", "--cache-dir", str(tmp_path)], env={fm.SAS: SECRET}) == 1
    line = json.loads(capsys.readouterr().out)
    assert line["status"] == "error"
    assert line["reason"] == f"Set {fm.ACCOUNT}, {fm.CONTAINER} in the environment."
    assert "TOPSECRETSIG" not in json.dumps(line)


def test_main_prints_one_json_line_and_never_the_sas(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(fm, "store_from_env", lambda env: (FakeStore("rel_1", FILES), "sas"))
    env = sas_env(MODEL_CACHE_DIR=str(tmp_path))
    assert fm.main(["rel_1"], env=env) == 0
    assert fm.main(["rel_1"], env=env) == 0
    assert fm.main(["rel_2"], env=env) == 1
    out = capsys.readouterr().out
    first, second, failed = (json.loads(line) for line in out.splitlines())
    assert first["stage"] == "download" and first["status"] == "ok" and first["auth"] == "sas"
    assert first["cache"] == "miss" and first["bytes"] > 0 and first["seconds"] >= 0
    assert second["cache"] == "hit" and second["bytes"] == 0
    assert failed["status"] == "error" and "rel_2 not found" in failed["reason"]
    assert "TOPSECRETSIG" not in out and "blob.core.windows.net" not in out
