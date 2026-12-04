# SPDX-License-Identifier: GPL-2.0-or-later
"""A single active database; closing and attaching in-memory databases (#168; mockup `bases`).
Real PyQGIS with a real DuckDB session."""

from __future__ import annotations

import pytest
from qgis.PyQt.QtWidgets import QAbstractButton, QApplication, QMenu

from geoduck.domain.catalog import AccessMode, AttachRequest, OpenAction
from geoduck.domain.i18n import tr
from geoduck.domain.session import SessionState
from geoduck.ui.attach_dialog import AttachDialog
from geoduck.ui.pro.sidebar import ACTIVE, META
from geoduck.ui.pro.workspace import ProWorkspace
from tests.qgis import test_pro_workspace as base
from tests.qgis.conftest import wait_for
from tests.qgis.test_pro_workspace import _CREATED, Store, ready, run, start

pytestmark = pytest.mark.qgis

#: The `test_pro_workspace` fixtures: the real session and widget deletion on the main thread.
coordinator = base.coordinator
delete_widgets_in_the_main_thread = base.delete_widgets_in_the_main_thread


def workspace(coordinator, **kwargs):
    ws = ProWorkspace(coordinator, lambda: None, Store(), **kwargs)
    _CREATED.append(ws)
    ws.resize(1200, 800)
    ws.show()
    return ws


def in_memory(coordinator, alias=""):
    """«Open database…» with `:memory:` as the path (and `alias`, or the proposed one) in the real dialog."""

    def ask(action, parent):
        dialog = AttachDialog(action, parent, memory_alias=coordinator.catalog.next_alias())
        dialog.path_edit.setText(":memory:")
        dialog.alias_edit.setText(alias)
        return dialog.build_request()

    return ask


def bases(ws):
    tree = ws.sidebar.tree
    return {
        tree.topLevelItem(i).text(0): tree.topLevelItem(i)
        for i in range(tree.topLevelItemCount())
        if tree.topLevelItem(i).data(0, META) is not None
    }


def active_in_tree(ws):
    return [name for name, item in bases(ws).items() if item.data(0, ACTIVE)]


def menu_for(ws, item):
    ws.sidebar.tree.setCurrentItem(item)
    before = set(QApplication.topLevelWidgets())
    ws.sidebar._context_menu(ws.sidebar.tree.visualItemRect(item).center())
    menus = [w for w in QApplication.topLevelWidgets() if isinstance(w, QMenu) and w not in before]
    return menus[-1]


def actions(menu):
    return {a.text(): a for a in menu.actions() if a.text()}


def settle(coordinator):
    assert wait_for(lambda: ready(coordinator))
    QApplication.processEvents()


def test_one_active_database_is_shown_the_same_in_the_explorer_and_in_the_editor(coordinator):
    start(coordinator)
    ws = workspace(coordinator, ask_attach=in_memory(coordinator, "draft"))
    ws.attach(OpenAction.OPEN_EXISTING)
    assert wait_for(lambda: coordinator.catalog.get("draft") is not None)
    settle(coordinator)
    assert active_in_tree(ws) == ["memory"]
    assert bases(ws)["memory"].data(0, META) == tr("active")
    ws.new_query()
    one = ws.tabs.page(ws.tabs.bar.currentIndex())
    ws.new_query()
    two = ws.tabs.page(ws.tabs.bar.currentIndex())
    assert one.database == two.database == "memory"
    assert one.runs_in_label.text() == tr("Active database")
    one.base.setCurrentIndex(one.base.findData("draft"))
    one.base.activated.emit(one.base.currentIndex())  # the user picks it in the drop-down
    assert wait_for(lambda: coordinator.catalog.default == "draft")
    settle(coordinator)
    assert active_in_tree(ws) == ["draft"]  # a single truth: the explorer follows it
    assert one.database == two.database == "draft"  # and every tab
    assert ws.sidebar.current_target() == ("draft", "main")  # new things go to the active one
    menu = menu_for(ws, bases(ws)["memory"])
    actions(menu)[tr("Use as active database")].trigger()
    assert wait_for(lambda: coordinator.catalog.default == "memory")
    menu.close()


def test_the_active_or_last_database_cannot_be_closed_and_says_why(coordinator):
    start(coordinator)
    ws = workspace(coordinator)
    settle(coordinator)
    menu = menu_for(ws, bases(ws)["memory"])
    close = actions(menu)[tr("Close database")]
    assert not close.isEnabled()
    assert close.toolTip() == tr("Cannot be closed. {0}").format(
        tr("It is the active database: make another database active first.")
    )
    assert tr("Use as active database") not in actions(menu)  # already the active one
    menu.close()


def test_the_starting_memory_database_closes_when_another_is_active(coordinator):
    """The startup «memory» closes if it is not the active one and another remains; with tables, it asks to
    confirm."""
    start(coordinator)
    run(coordinator, "CREATE TABLE t AS SELECT 1 AS x;")
    asked = []
    answers = [False, True]
    ws = workspace(
        coordinator,
        ask_attach=in_memory(coordinator),
        ask_lose=lambda name, count: asked.append((name, count)) or answers.pop(0),
    )
    ws.attach(OpenAction.OPEN_EXISTING)
    assert wait_for(lambda: coordinator.catalog.get("memory_2") is not None)  # proposed alias
    settle(coordinator)
    ws.activate_database("memory_2")
    assert wait_for(lambda: coordinator.catalog.default == "memory_2")
    settle(coordinator)
    assert actions(menu_for(ws, bases(ws)["memory"]))[tr("Close database")].isEnabled()
    ws.detach("memory")  # «Cancel»: nothing is lost
    assert asked == [("memory", 1)] and coordinator.catalog.get("memory") is not None
    ws.detach("memory")  # «Close and lose 1 table»
    assert wait_for(lambda: ready(coordinator) and coordinator.catalog.get("memory") is None)
    settle(coordinator)
    assert list(bases(ws)) == ["memory_2"] and active_in_tree(ws) == ["memory_2"]
    assert coordinator.state is SessionState.READY


def test_a_saved_query_with_another_database_offers_it_without_changing_it(coordinator):
    start(coordinator)
    ws = workspace(coordinator, ask_attach=in_memory(coordinator, "census"))
    ws.attach(OpenAction.OPEN_EXISTING)
    assert wait_for(lambda: coordinator.catalog.get("census") is not None)
    settle(coordinator)
    ws.open_recovered("saved", "SELECT 1;", "census", None)
    page = ws.tabs.page(ws.tabs.bar.currentIndex())
    assert page.saved_database == "census" and page.database == "memory"  # it did not change by itself
    texts = [b.text() for b in ws.last_toast.findChildren(QAbstractButton)]
    assert tr("Activate «{0}»").format("census") in texts


def test_query_notices_stay_in_their_tab_and_app_notices_clear_themselves(coordinator, monkeypatch):
    """#177: a query's messages, in its tab; the footer, only the application's (info 6 s; error with ✕)."""
    from geoduck.ui.pro import workspace as module

    monkeypatch.setattr(module, "NOTICE_MS", 50)
    start(coordinator)
    ws = workspace(coordinator)
    ws.new_query()
    page = ws.tabs.page(ws.tabs.bar.currentIndex())
    ws.notify("")
    from geoduck.domain.sql import RunScope

    page.execute(RunScope.ALL)  # no SQL
    assert page.hint.text() == tr("There is no SQL to run") and ws.notice.text() == ""
    ws.notify("Base «x» open")
    assert wait_for(lambda: ws.notice.text() == "")  # the info clears by itself
    ws.notify("Failed", error=True)
    QApplication.processEvents()
    assert ws.notice_close.isVisibleTo(ws)
    wait_for(lambda: False, 0.2)
    assert ws.notice.text() == "Failed"  # the error stays
    ws.notice_close.click()
    assert ws.notice.text() == "" and not ws.notice_close.isVisibleTo(ws)


def test_there_is_no_separate_entry_for_memory_and_without_a_session_memory_starts_it(coordinator):
    ws = workspace(
        coordinator,
        ask_attach=lambda action, parent: AttachRequest(
            "", AccessMode.READ_WRITE, OpenAction.IN_MEMORY, "memory"
        ),
    )
    added = [a.text() for a in ws.sidebar.add_menu.actions()]
    session = [a.text() for a in ws.sidebar.session_menu.actions()]
    assert tr("Open database…") in added and not [t for t in added + session if "in memory" in t.lower()]
    # a single place: opening and creating databases, in «+»; «⋯», only the session (no Diagnostics or About)
    assert not {tr("Open database…"), tr("Create database…"), tr("About GeoDuck")} & set(session)
    assert tr("Environment diagnostics") not in session
    ws.attach(OpenAction.OPEN_EXISTING)  # no session: it starts one, with its in-memory database
    assert wait_for(lambda: ready(coordinator))
    assert [db.name for db in coordinator.catalog.databases] == ["memory"]
