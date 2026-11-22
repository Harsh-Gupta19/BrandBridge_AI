"""scripts/fetch_models.py with an in-memory blob store (no network, no Azure)."""

import hashlib

import pytest

from scripts import fetch_models as fm

FILES = {
    "README.md": b"models",
    "output01/bundle/bundle.json": b"{}",
    "output01/encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98/model.safetensors": b"weights",
    "output02/bundle/bundle.json": b"{}",
    "output03/bundle/config.json": b"{}",
}


def sums(files):
    return "".join(f"{hashlib.sha256(d).hexdigest()}  {n}\n" for n, d in files.items()).encode()


class FakeStore:
    def __init__(self, release, files, sums_body=None):
        self.blobs = {f"{release}/{n}": d for n, d in files.items()}
        self.blobs[f"{release}/SHA256SUMS"] = sums_body if sums_body is not None else sums(files)
        self.downloads = []

    def list(self, prefix):
        return [n for n in self.blobs if n.startswith(prefix)]

    def download(self, name):
        self.downloads.append(name)
        return self.blobs[name]


def test_verified_package_lands_in_its_release_folder(tmp_path):
    paths = fm.fetch("rel_1", FakeStore("rel_1", FILES), models=tmp_path, out=lambda s: None)
    assert (tmp_path / "rel_1" / "output01/bundle/bundle.json").read_bytes() == b"{}"
    assert (tmp_path / "rel_1" / "SHA256SUMS").exists()
    assert paths["OUTPUT01_ENCODER_DIR"].endswith(
        "rel_1/output01/encoder_fd1525a9fd15316a2d503bf26ab031a61d056e98")
    assert set(paths) == {"OUTPUT01_BUNDLE_DIR", "OUTPUT01_ENCODER_DIR", "OUTPUT02_BUNDLE_DIR",
                          "OUTPUT03_BUNDLE_DIR"}
    assert not list(tmp_path.glob(".*partial"))


def test_a_checksum_mismatch_keeps_nothing(tmp_path):
    store = FakeStore("rel_1", FILES)
    store.blobs["rel_1/output02/bundle/bundle.json"] = b"tampered"
    with pytest.raises(fm.FetchError, match="Checksum mismatch: output02/bundle/bundle.json"):
        fm.fetch("rel_1", store, models=tmp_path, out=lambda s: None)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("change", ["extra", "missing"])
def test_package_and_sums_must_list_the_same_files(tmp_path, change):
    files = dict(FILES)
    store = FakeStore("rel_1", files)
    if change == "extra":
        store.blobs["rel_1/unlisted.bin"] = b"x"
    else:
        del store.blobs["rel_1/README.md"]
    with pytest.raises(fm.FetchError, match="differ"):
        fm.fetch("rel_1", store, models=tmp_path, out=lambda s: None)


def test_an_existing_release_is_never_overwritten(tmp_path):
    (tmp_path / "rel_1").mkdir()
    store = FakeStore("rel_1", FILES)
    with pytest.raises(fm.FetchError, match="never overwritten"):
        fm.fetch("rel_1", store, models=tmp_path, out=lambda s: None)
    assert store.downloads == []


@pytest.mark.parametrize("release", ["../up", "a/b", "", "-x"])
def test_release_names_are_plain_folder_names(tmp_path, release):
    with pytest.raises(fm.FetchError):
        fm.fetch(release, FakeStore("rel", FILES), models=tmp_path)


def test_paths_may_not_leave_the_release_folder(tmp_path):
    bad = dict(FILES, **{"../escape.txt": b"x"})
    with pytest.raises(fm.FetchError, match="leaves the release folder"):
        fm.fetch("rel_1", FakeStore("rel_1", bad), models=tmp_path, out=lambda s: None)


def test_failed_requests_never_show_the_sas(monkeypatch):
    store = fm.BlobStore("acct", "models", "?sv=2026&sig=SECRET")

    def boom(url, timeout):
        raise OSError("connection refused for " + url)

    monkeypatch.setattr(fm.urllib.request, "urlopen", boom)
    with pytest.raises(fm.FetchError) as error:
        store.download("rel_1/SHA256SUMS")
    assert "SECRET" not in str(error.value) and error.value.__cause__ is None


def test_missing_settings_are_named_by_key_only(monkeypatch, capsys):
    for key in fm.ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(SystemExit) as error:
        fm.main(["rel_1"])
    assert str(error.value) == "Set " + ", ".join(fm.ENV_KEYS) + " in the environment."
