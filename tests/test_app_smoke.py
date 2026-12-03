from types import SimpleNamespace

import flet as ft

from main import SalaryCalculatorApp
from salary_logic import ShiftStore


class DummyPage:
    def __init__(self) -> None:
        self.dialogs: list[object] = []

    def show_dialog(self, dialog) -> None:
        self.dialogs.append(dialog)


def test_app_instantiation_and_interactions(tmp_path, monkeypatch):
    page = DummyPage()
    store = ShiftStore(tmp_path / "shifts.json")
    app = SalaryCalculatorApp(page, store=store)  # type: ignore[arg-type]

    # Patch control.update() because app is not mounted on a live Flet socket
    monkeypatch.setattr(app, "update", lambda: None)

    assert app.preview_gross_text.value == "¥10,100"

    # Switch to hours mode and add +1h
    app._set_input_mode(SimpleNamespace(control=SimpleNamespace(data="hours")))
    app._add_hours(SimpleNamespace(control=SimpleNamespace(data=1.0)))
    assert app.hours_field.value == "9"

    # Add current shift and verify summary updates
    app._add_current_shift(None)
    assert len(app.shifts) == 1
    assert "月間まとめ (1)" == app.tab_summary_tab.label
    assert len(page.dialogs) == 1

    # Switch to calculator tab & test keyboard + salary action
    app.tabs.selected_index = 1
    app._on_tab_change(None)
    assert app.calc_view.visible is True

    app.handle_keyboard_event(SimpleNamespace(key="5"))  # type: ignore[arg-type]
    app._on_calc_salary_action(SimpleNamespace(control=SimpleNamespace(data="mul_wage")))
    assert app.calc_result_text.value == "6000"

    # Delete shift
    shift_id = app.shifts[0].id
    app._delete_shift(shift_id)
    assert len(app.shifts) == 0


def test_main_entry_point_signature():
    import inspect
    import main as app_main

    sig = inspect.signature(app_main.main)
    assert "page" in sig.parameters
    assert hasattr(ft, "run")
