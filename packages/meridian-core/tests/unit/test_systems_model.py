from uuid import uuid4

import pytest

from meridian.application.ports import ModuleRow, ScannedModule, ScanRow
from meridian.application.systems.model import (
    Need,
    check_branch,
    check_issues_url,
    check_module_path,
    check_repo_name,
    check_repo_url,
    merge_modules,
    name_from_url,
    need_scan,
    scan_kind,
    short,
    strip_userinfo,
    systems_text,
)

SCHEME = "A repo URL must start with https://, ssh:// or git@"
USERINFO = "Put no user or password in the URL: use an SSH URL for a private repo"
BRANCH = "A branch name cannot start with - or hold : or a space"


def scan(state="succeeded", commit="a" * 40, version="1.0", error=None, facts=True) -> ScanRow:
    return ScanRow(
        id=uuid4(), repo_id=uuid4(), state=state, commit=commit, sextant_version=version,
        started_at=None, finished_at=None, error=error, modules=None, enrich=None,
        install_error=None, facts=facts,
    )  # fmt: skip


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/o/r",
        "ssh://git@host:2222/o/r.git",
        "ssh://host/o/r",
        "git@github.com:o/r.git",
    ],
)
def test_repo_url_accepts(url):
    assert check_repo_url(url) == url


def test_repo_url_strips_trailing_slash():
    assert check_repo_url("https://github.com/o/r/") == "https://github.com/o/r"


@pytest.mark.parametrize(
    "url",
    [
        "http://h/r",
        "file:///x",
        "/local/path",
        "",
        "-oProxy=x",
        "https://h/a b",
        "https://h/a\x00b",
        "https://h/a\n",
    ],
)
def test_repo_url_refuses(url):
    with pytest.raises(ValueError, match="^" + SCHEME):
        check_repo_url(url)


@pytest.mark.parametrize("url", ["https://tok@h/r", "https://u:p@h/r"])
def test_repo_url_refuses_userinfo(url):
    with pytest.raises(ValueError, match=USERINFO):
        check_repo_url(url)


def test_branch():
    assert check_branch("") == "main"
    assert check_branch("feat/x") == "feat/x"
    for bad in ["-x", "a:b", "a b", "a\x00b"]:
        with pytest.raises(ValueError, match=BRANCH):
            check_branch(bad)


def test_issues_url():
    assert check_issues_url(None) is None
    assert check_issues_url("https://x/issues") == "https://x/issues"
    with pytest.raises(ValueError, match="An issues link must start with https://"):
        check_issues_url("http://x")


def test_strip_userinfo():
    assert strip_userinfo("fatal: https://u:p@h/r failed") == "fatal: https://h/r failed"
    assert strip_userinfo("https://tok@h/r") == "https://h/r"
    assert strip_userinfo("plain text") == "plain text"


def test_short():
    assert short("abcdef0123") == "abcdef0"


def test_need_never_scanned_even_without_main():
    assert need_scan(None, None, None, None) == Need("never scanned")


def test_need_last_failed():
    ok, bad = scan(), scan("failed", error="boom")
    assert need_scan(ok, bad, "a" * 40, "1.0") == Need("the last scan failed: boom")


def test_need_failed_beats_moved():
    assert need_scan(scan(), scan("failed", error="e"), "b" * 40, "2") == Need(
        "the last scan failed: e"
    )


def test_need_main_moved_beats_version():
    ok = scan(commit="1234567" + "0" * 33)
    assert need_scan(ok, ok, "7654321" + "0" * 33, "2.0") == Need(
        "main moved from 1234567 to 7654321"
    )


def test_need_version():
    ok = scan()
    assert need_scan(ok, ok, "a" * 40, "2.0") == Need("Sextant 1.0 → 2.0")


def test_need_none_when_current():
    ok = scan()
    assert need_scan(ok, ok, "a" * 40, "1.0") is None


def test_need_main_unknown_is_quiet():
    ok = scan()
    assert need_scan(ok, ok, None, "1.0") is None
    assert need_scan(ok, ok, None, "2.0") == Need("Sextant 1.0 → 2.0")


@pytest.mark.parametrize(
    ("url", "name"),
    [
        ("git@github.com:acme/orders.git", "orders"),
        ("https://github.com/acme/orders", "orders"),
        ("https://github.com/acme/Orders.git", "orders"),
        ("ssh://host/o/my_repo.v2.git", "my-repo-v2"),
        ("https://github.com/acme/Orders.GIT", "orders"),
    ],
)
def test_name_from_url(url, name):
    assert name_from_url(url) == name


def test_repo_name_accepts_and_refuses():
    assert check_repo_name("orders-2") == "orders-2"
    for bad in ("", "-x", "Orders", "a b", "a_b"):
        with pytest.raises(
            ValueError,
            match="^A repo name is lower-case letters, digits and -, and starts with a letter or digit$",
        ):
            check_repo_name(bad)


def test_the_systems_text_of_a_tdd_run() -> None:
    assert systems_text(
        [
            (
                "Portolan",
                ["Binnacle (service, repo binnacle)", "Meridian core (library, repo meridian)"],
            ),
            ("Shop", []),
        ],
        [
            ("binnacle", "https://github.com/acme/binnacle"),
            ("meridian", "https://github.com/acme/meridian"),
        ],
    ) == (
        "Systems:\n"
        "Portolan: Binnacle (service, repo binnacle), Meridian core (library, repo meridian)\n"
        "Shop: no modules\n"
        "Repos:\n"
        "binnacle (https://github.com/acme/binnacle)\n"
        "meridian (https://github.com/acme/meridian)"
    )


def test_the_systems_text_with_nothing_registered() -> None:
    assert systems_text([], []) == "No systems in Meridian yet: propose a system name and new repos"


@pytest.mark.parametrize(
    ("path", "stored"),
    [
        ("apps/web", "apps/web"),
        ("./apps/web/", "apps/web"),
        (".", ""),
        ("./", ""),
        ("", ""),
        (" a/ ", "a"),
    ],
)
def test_a_module_path_is_stored_in_one_form(path: str, stored: str) -> None:
    assert check_module_path(path) == stored


@pytest.mark.parametrize("path", ["a\\b", "C:", "c:/x", "C:\\x", "../x", "/x", "a/../b"])
def test_a_module_path_stays_inside_the_repo(path: str) -> None:
    with pytest.raises(ValueError, match="^A path stays inside the repo$"):
        check_module_path(path)


def test_a_scan_from_before_modules_needs_a_new_scan():
    ok = scan(state="succeeded", commit="a" * 40, facts=False)
    assert need_scan(ok, ok, "a" * 40, None) == Need("the last scan kept no module facts")


def module(key, state, path=None, system=None, planned_by=None, repo_id=None) -> ModuleRow:
    path = ("" if key in (None, ".") else key) if path is None else path
    return ModuleRow(
        uuid4(), repo_id or uuid4(), key or path or "repo", key, path, None, None, None, None,
        state, system, None, planned_by, "shop" if planned_by else None,
    )  # fmt: skip


def scanned(key: str) -> ScannedModule:
    return ScannedModule(key, "repo" if key == "." else key, "" if key == "." else key, {}, "#")


def test_a_module_with_an_inbound_endpoint_is_a_service():
    assert scan_kind({"rest": 41}) == "service"
    assert scan_kind({"rest": 0, "grpc": 2}) == "service"


def test_a_module_with_no_inbound_endpoint_is_a_library():
    assert scan_kind({}) == "library"
    assert scan_kind({"rest": 0}) == "library"


def test_a_new_key_is_inserted_and_a_stored_key_is_updated():
    kept = module(key="apps/api", state="confirmed")
    changes = merge_modules([kept], [scanned("apps/api"), scanned("apps/cli")])
    assert [(i, s.key, state) for i, s, state in changes.update] == [
        (kept.id, "apps/api", "confirmed")
    ]
    assert [s.key for s in changes.insert] == ["apps/cli"]
    assert changes.not_found == () and changes.delete == ()


def test_a_confirmed_module_that_the_scan_did_not_return_is_not_found():
    gone = module(key="apps/old", state="confirmed")
    assert merge_modules([gone], []).not_found == (gone.id,)


def test_a_proposed_module_that_the_scan_did_not_return_is_deleted():
    gone = module(key="apps/old", state="proposed")
    assert merge_modules([gone], []).delete == (gone.id,)


def test_a_not_found_module_that_comes_back_is_confirmed():
    back = module(key="apps/api", state="not_found")
    assert merge_modules([back], [scanned("apps/api")]).update[0][2] == "confirmed"


def test_ignored_and_retired_modules_keep_their_state():
    rows = [module(key="a", state="ignored"), module(key="b", state="retired")]
    changes = merge_modules(rows, [scanned("a")])
    assert changes.update[0][2] == "ignored"
    assert changes.not_found == () and changes.delete == ()  # the retired "b" is left alone


def test_a_module_added_by_hand_takes_the_scanned_module_of_its_path():
    by_hand = module(key=None, path="apps/web", state="confirmed")
    changes = merge_modules([by_hand], [scanned("apps/web")])
    assert changes.update[0][0] == by_hand.id and changes.insert == ()


def test_a_module_added_by_hand_is_never_not_found():
    by_hand = module(key=None, path="apps/web", state="confirmed")
    changes = merge_modules([by_hand], [])
    assert changes.not_found == () and changes.delete == ()


def test_a_migrated_module_of_a_repo_never_scanned_takes_the_root_module():
    # 0048 gave a repo with no scan one proposed module with no key and an empty path
    migrated = module(key=None, path="", state="proposed")
    changes = merge_modules([migrated], [scanned(".")])
    assert [(i, s.key, state) for i, s, state in changes.update] == [(migrated.id, ".", "proposed")]
    assert changes.insert == () and changes.delete == ()


def test_an_unmatched_placeholder_is_deleted_and_its_system_note_goes_to_the_new_modules():
    shop = uuid4()
    placeholder = module(key=None, path="", state="proposed", system=shop)
    changes = merge_modules([placeholder], [scanned("apps/api"), scanned("libs/core")])
    assert changes.delete == (placeholder.id,)
    assert [s.key for s in changes.insert] == ["apps/api", "libs/core"]
    assert changes.proposed_system_id == shop


def test_with_no_stored_proposed_module_with_a_note_the_new_modules_get_no_system_note():
    rows = [module(key="apps/api", state="proposed"), module(key="libs/x", state="confirmed")]
    changes = merge_modules(rows, [scanned("apps/api"), scanned("libs/core")])
    assert changes.proposed_system_id is None


def test_a_migrated_keyed_root_gives_its_system_note_to_the_scanned_root():
    # 0048 keyed the root document by its old name; the scan keys the root "."
    shop = uuid4()
    migrated = module(key="Meridian", state="proposed", system=shop)
    changes = merge_modules([migrated], [scanned(".")])
    assert changes.delete == (migrated.id,)
    assert [s.key for s in changes.insert] == ["."]
    assert changes.proposed_system_id == shop


def test_a_kept_placeholder_gives_its_system_note_to_the_new_sub_modules():
    shop = uuid4()
    placeholder = module(key=None, path="", state="proposed", system=shop)
    changes = merge_modules([placeholder], [scanned("."), scanned("apps/api")])
    assert [i for i, _, _ in changes.update] == [placeholder.id]
    assert [s.key for s in changes.insert] == ["apps/api"]
    assert changes.proposed_system_id == shop


def test_the_systems_text_with_repos_and_no_system() -> None:
    assert systems_text([], [("orders", "https://github.com/acme/orders")]) == (
        "Systems:\n"
        "No systems in Meridian yet: propose a system name\n"
        "Repos:\n"
        "orders (https://github.com/acme/orders)"
    )


DOC = uuid4()


def test_a_scan_joins_the_one_planned_module_of_a_one_module_repo():
    plan = module(key=None, path="", state="planned", planned_by=DOC)
    changes = merge_modules([plan], [scanned(".")])
    assert changes.update == ((plan.id, scanned("."), "confirmed"),)
    assert changes.insert == ()


def test_a_scan_does_not_join_when_the_repo_has_two_modules():
    plan = module(key=None, path="", state="planned", planned_by=DOC)
    other = module(key="apps/web", state="confirmed")
    changes = merge_modules([plan, other], [scanned("."), scanned("apps/web")])
    assert changes.insert == (scanned("."),)
    assert [u[0] for u in changes.update] == [other.id]


def test_a_scan_does_not_join_when_it_returns_two_modules():
    plan = module(key=None, path="", state="planned", planned_by=DOC)
    changes = merge_modules([plan], [scanned("."), scanned("apps/web")])
    assert changes.insert == (scanned("."), scanned("apps/web")) and changes.update == ()


def test_a_scan_leaves_a_plan_row_alone():
    sys_id = uuid4()
    plan = module(key=None, path="", state="proposed", planned_by=DOC, system=sys_id)
    changes = merge_modules([plan], [scanned(".")])
    assert changes.insert == (scanned("."),)
    assert changes.update == () and changes.delete == () and changes.proposed_system_id is None


def test_systems_text_marks_planned_and_lists_modules_in_no_system() -> None:
    assert systems_text(
        [
            ("Portolan", ["Binnacle (service, repo binnacle)"]),
            ("Shop (planned)", ["Checkout (planned, new repo shop)", "Cart (planned, repo cart)"]),
        ],
        [("binnacle", "https://github.com/acme/binnacle")],
        ["Orphan (library, repo binnacle)", "Later (planned, new repo later)"],
    ) == (
        "Systems:\n"
        "Portolan: Binnacle (service, repo binnacle)\n"
        "Shop (planned): Checkout (planned, new repo shop), Cart (planned, repo cart)\n"
        "In no system: Orphan (library, repo binnacle), Later (planned, new repo later)\n"
        "Repos:\n"
        "binnacle (https://github.com/acme/binnacle)"
    )
