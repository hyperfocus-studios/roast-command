"""A cook's guid and the app versions that ran it: created once, kept through resume, export and import."""
import io
import json
import re
import uuid
import zipfile
from datetime import datetime, timedelta

import pytest

from roastcmd import __version__, archive, identity
from roastcmd.archive import ArchiveError, export_cook, import_cook
from roastcmd.models import Roast
from roastcmd.profiles import plan_for
from roastcmd.session import CookSession
from roastcmd.store import CookStore

T0 = datetime.now().astimezone() - timedelta(hours=3)


def cook(store):
    return store.create(Roast(9, 9, 22, ribs=4, start_temp_f=38), plan_for(), T0, "x")


def open_cook(store, cid):
    return CookSession(store, cid, store.load_engine(cid))


def manifest(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return json.loads(z.read(archive.MANIFEST))


def with_manifest(data, **kw):
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as z:
        for n in src.namelist():
            z.writestr(n, json.dumps(manifest(data) | kw) if n == archive.MANIFEST else src.read(n))
    return out.getvalue()


def test_a_new_cook_gets_a_guid_and_the_version_once(tmp_path):
    store = CookStore(tmp_path)
    a, b = cook(store), cook(store)
    for cid in (a, b, a):   # `a` is opened twice by the same version
        open_cook(store, cid)
    one, two = (identity.read(store.path(c)) for c in (a, b))
    assert uuid.UUID(one["guid"]).version == 4 and one["guid"] != two["guid"]
    assert [r["version"] for r in one["runs"]] == [__version__]


def test_a_cook_resumed_after_an_update_lists_both_versions(tmp_path, monkeypatch):
    store = CookStore(tmp_path)
    cid = cook(store)
    open_cook(store, cid)
    guid = identity.read(store.path(cid))["guid"]
    monkeypatch.setattr(identity, "BUILD", {"version": __version__, "commit": "a" * 40})   # same number, newer code
    open_cook(store, cid)
    d = identity.read(store.path(cid))
    assert d["guid"] == guid and len(d["runs"]) == 2 and d["runs"][1]["commit"] == "a" * 40


def test_export_and_import_keep_the_guid_under_another_id(tmp_path):
    store = CookStore(tmp_path)
    cid = cook(store)
    open_cook(store, cid)
    data = export_cook(store, cid)
    m, saved = manifest(data), identity.read(store.path(cid))
    assert (m["guid"], m["runs"], m["exported_by"]) == (saved["guid"], saved["runs"], identity.BUILD)
    copy = import_cook(store, data).cook_id
    assert copy != cid and identity.read(store.path(copy)) == saved


def test_an_old_cook_gets_a_guid_at_its_first_export_and_keeps_it(tmp_path):
    store = CookStore(tmp_path)
    cid = cook(store)
    first, second = (manifest(export_cook(store, cid)) for _ in range(2))
    assert first["guid"] == second["guid"] and first["runs"] == []   # the version that ran it is not known


def test_a_zip_without_a_guid_still_imports(tmp_path):
    store = CookStore(tmp_path)
    data = export_cook(store, cook(store))
    old = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(old, "w") as z:
        for n in src.namelist():
            z.writestr(n, json.dumps({"cook_id": "old"}) if n == archive.MANIFEST else src.read(n))
    cid = import_cook(store, old.getvalue()).cook_id
    assert identity.read(store.path(cid)) is None


RUN = {"t": T0.isoformat(), "version": "0.3.0"}


@pytest.mark.parametrize("bad", [
    {"guid": "../x"}, {"guid": 5}, {"guid": None}, {"guid": "{" + str(uuid.uuid4()) + "}"}, {"runs": {}}, {"runs": [5]},
    {"runs": [{"t": RUN["t"]}]}, {"runs": [RUN | {"t": "2026-12-25T10:00:00"}]}, {"runs": [RUN | {"t": "soon"}]},
    {"runs": [RUN | {"commit": "<script>"}]}, {"runs": [RUN | {"tag": "a b"}]}, {"runs": [RUN | {"version": "x" * 200}]}])
def test_a_zip_with_a_bad_guid_or_version_is_refused(tmp_path, bad):
    store = CookStore(tmp_path)
    data = with_manifest(export_cook(store, cook(store)), **bad)
    with pytest.raises(ArchiveError, match=re.escape(archive.MANIFEST)):
        import_cook(store, data)


def test_a_cook_that_cannot_save_its_guid_still_runs_and_exports(tmp_path, monkeypatch):
    store = CookStore(tmp_path)
    cid = cook(store)

    def full(*a):
        raise OSError("disk full")
    monkeypatch.setattr(identity, "_save", full)
    open_cook(store, cid)
    assert "guid" not in manifest(export_cook(store, cid))


def test_a_busy_file_does_not_give_the_cook_a_second_guid(tmp_path, monkeypatch):
    store = CookStore(tmp_path)
    cid = cook(store)
    guid = identity.ensure(store.path(cid))["guid"]
    with monkeypatch.context() as m:
        m.setattr("pathlib.Path.read_text", lambda *a, **k: (_ for _ in ()).throw(PermissionError("busy")))
        with pytest.raises(PermissionError):
            identity.ensure(store.path(cid))
    assert identity.read(store.path(cid))["guid"] == guid


@pytest.mark.parametrize("bad", [{"t": T0.isoformat(), "version": "0.4.0 beta"}, 5, {}])
def test_a_damaged_run_does_not_cost_the_cook_its_guid(tmp_path, bad):
    store = CookStore(tmp_path)
    cid = cook(store)
    open_cook(store, cid)
    path = store.path(cid) / identity.IDENTITY_FILE
    d = json.loads(path.read_text())
    path.write_text(json.dumps(d | {"runs": [bad, *d["runs"]]}))
    open_cook(store, cid)
    assert identity.read(store.path(cid)) == d


@pytest.mark.parametrize("text", ["{half", "[]", '{"guid": "x"}'])
def test_a_file_without_a_usable_guid_is_set_aside(tmp_path, text):
    store = CookStore(tmp_path)
    cid = cook(store)
    path = store.path(cid) / identity.IDENTITY_FILE
    path.write_text(text)
    guid = identity.ensure(store.path(cid))["guid"]
    assert identity.ensure(store.path(cid))["guid"] == guid
    assert path.with_name("identity.json.bad").read_text() == text


def test_the_build_has_the_release_tag_and_can_always_be_read_back(monkeypatch):
    monkeypatch.setenv("ROAST_SOURCE_TAG", "v0.3.0")
    monkeypatch.setattr(identity, "__version__", "0.3.0 (my fork)")
    b = identity._build()
    assert b["tag"] == "v0.3.0" and b["version"] == "0.3.0-my-fork"
    assert identity._check_run({"t": T0.isoformat(), **b})
    monkeypatch.setenv("ROAST_SOURCE_TAG", "not a tag")
    assert "tag" not in identity._build()


def test_an_image_with_no_git_folder_gets_its_commit_from_the_build(monkeypatch):
    sha = "cd" * 20
    monkeypatch.setattr(identity, "git_commit", lambda root: None)
    monkeypatch.delenv("ROAST_SOURCE_TAG", raising=False)
    monkeypatch.setenv("ROAST_SOURCE_COMMIT", sha.upper())      # case does not matter
    assert identity._build()["commit"] == sha and "tag" not in identity._build()
    monkeypatch.setenv("ROAST_SOURCE_COMMIT", "not a commit")
    assert "commit" not in identity._build()
    other = "ef" * 20
    monkeypatch.setattr(identity, "git_commit", lambda root: other)   # a checkout's own answer wins over the build's
    monkeypatch.setenv("ROAST_SOURCE_COMMIT", sha)
    assert identity._build()["commit"] == other


def test_the_commit_is_read_from_a_checkout_a_worktree_and_packed_refs(tmp_path):
    sha, other = "b" * 40, "c" * 40
    assert identity.git_commit(tmp_path) is None   # a ZIP download
    git = tmp_path / ".git"
    (git / "refs/heads").mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/fix\n")
    (git / "packed-refs").write_text(f"# pack-refs with: peeled\n{other} refs/heads/fix-2\n{sha} refs/heads/fix\n^{other}\n")
    assert identity.git_commit(tmp_path) == sha
    (git / "refs/heads/fix").write_text(other + "\n")   # a loose ref is newer than the packed one
    assert identity.git_commit(tmp_path) == other
    tree, own = tmp_path / "tree", git / "worktrees/tree"
    tree.mkdir()
    own.mkdir(parents=True)
    (tree / ".git").write_text(f"gitdir: {own}\n")
    (own / "HEAD").write_text("ref: refs/heads/fix\n")
    (own / "commondir").write_text("../..\n")
    assert identity.git_commit(tree) == other
    (own / "HEAD").write_text(sha + "\n")   # detached
    assert identity.git_commit(tree) == sha
