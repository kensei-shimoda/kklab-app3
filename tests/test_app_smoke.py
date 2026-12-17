import asyncio
from datetime import date
from types import SimpleNamespace

import flet as ft

from main import SalaryCalculatorApp, WEB_STORAGE_KEY
from salary_logic import SalaryConfig, ShiftStore, serialize_app_state


class DummyPage:
    def __init__(self, *, web: bool = False) -> None:
        self.web = web
        self.dialogs: list[object] = []
        self.tasks: list[tuple[object, tuple[object, ...]]] = []

    def show_dialog(self, dialog) -> None:
        self.dialogs.append(dialog)

    def pop_dialog(self) -> None:
        if self.dialogs:
            self.dialogs.pop()

    def run_task(self, handler, *args) -> None:
        self.tasks.append((handler, args))


def test_app_instantiation_and_interactions(tmp_path, monkeypatch):
    page = DummyPage()
    store = ShiftStore(tmp_path / "shifts.json")
    app = SalaryCalculatorApp(page, store=store)  # type: ignore[arg-type]

    # Patch control.update() because app is not mounted on a live Flet socket
    monkeypatch.setattr(app, "update", lambda: None)

    # Use a fixed weekday so the initial preview does not depend on the test run date
    app.date_field.value = "2026/12/10"
    app._on_date_changed(None)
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


def test_app_can_add_and_switch_workplaces(tmp_path, monkeypatch):
    page = DummyPage()
    store = ShiftStore(tmp_path / "shifts.json")
    app = SalaryCalculatorApp(page, store=store)  # type: ignore[arg-type]
    monkeypatch.setattr(app, "update", lambda: None)

    cafe = app.add_workplace("カフェ", 1500, 300, 0.30, 200)
    assert len(app.config.workplaces) == 2
    assert app.config.active_workplace_id == cafe.id
    assert app.wage_field.value == "1500"
    assert app.transport_field.value == "300"
    assert cafe.night_rate_bonus == 0.30
    assert cafe.holiday_hourly_bonus == 200
    assert any(
        "カフェ" in chip.content.value for chip in app.workplace_chips_row.controls
    )
    assert any(
        "カフェ" in chip.content.value for chip in app.calc_workplace_chips_row.controls
    )

    app._add_current_shift(None)
    assert len(app.shifts) == 1
    assert app.shifts[0].workplace_id == cafe.id
    assert app.shifts[0].workplace_name == "カフェ"

    main_wp = app.config.workplaces[0]
    app.select_workplace(main_wp.id)
    assert app.config.active_workplace_id == main_wp.id
    assert app.wage_field.value == str(main_wp.hourly_wage)
    assert app.transport_field.value == str(main_wp.default_transport)

    loaded_cfg, loaded_shifts = store.load()
    assert len(loaded_cfg.workplaces) == 2
    assert len(loaded_shifts) == 1
    assert loaded_shifts[0].workplace_name == "カフェ"


def test_main_entry_point_signature():
    import inspect
    import main as app_main

    sig = inspect.signature(app_main.main)
    assert "page" in sig.parameters
    assert hasattr(ft, "run")


def test_web_storage_save_and_load(monkeypatch):
    storage: dict[str, str] = {}

    class FakePrefs:
        async def get(self, key: str):
            return storage.get(key)

        async def set(self, key: str, value: str) -> bool:
            storage[key] = value
            return True

    monkeypatch.setattr(ft, "SharedPreferences", FakePrefs)

    # Pre-seed browser storage
    storage[WEB_STORAGE_KEY] = serialize_app_state(
        SalaryConfig(hourly_wage=1500, default_transport=700, deduction_rate=5.0),
        [],
    )

    page = DummyPage(web=True)
    app = SalaryCalculatorApp(page)  # type: ignore[arg-type]
    monkeypatch.setattr(app, "update", lambda: None)

    assert app.uses_web_storage is True
    asyncio.run(app.load_from_web_storage())
    assert app.config.hourly_wage == 1500
    assert app.wage_field.value == "1500"
    assert app.transport_field.value == "700"

    app._add_current_shift(None)
    assert len(page.tasks) == 1
    handler, args = page.tasks[0]
    asyncio.run(handler(*args))
    assert "1500" in storage[WEB_STORAGE_KEY]


def test_summary_calendar_navigation_day_selection_and_quick_add(tmp_path, monkeypatch):
    page = DummyPage()
    store = ShiftStore(tmp_path / "shifts.json")
    app = SalaryCalculatorApp(page, store=store)  # type: ignore[arg-type]
    monkeypatch.setattr(app, "update", lambda: None)

    # Add two shifts on 2026-12-10 and one on 2026-11-20
    app.date_field.value = "2026/12/10"
    app.note_field.value = "昼"
    app._add_current_shift(None)

    app.note_field.value = "夜"
    app._add_current_shift(None)

    app.date_field.value = "2026/11/20"
    app.note_field.value = "先月分"
    app._add_current_shift(None)

    # Navigate to 2026-12
    app.summary_year = 2026
    app.summary_month = 12
    app.selected_calendar_date = None
    app._refresh_summary(update_ui=False)

    assert app.calendar_month_label.value == "2026年12月"
    assert app.sum_gross_text.value == "¥20,200"
    assert app.sum_days_text.value == "1日"
    assert len(app.shift_list_column.controls) == 2

    # Select 2026-12-15 (empty day) -> list shows empty state, then select 2026-12-10 -> 2 shifts
    app._select_calendar_day(date(2026, 12, 15))
    assert "12月15日" in app.shift_list_header_text.value
    assert app.clear_day_filter_btn.visible is True

    app._select_calendar_day(date(2026, 12, 10))
    assert "12月10日" in app.shift_list_header_text.value
    assert len(app.shift_list_column.controls) == 2

    # Clicking '+' button pre-fills selected date and switches to tab 0
    app._add_shift_from_calendar(None)
    assert app.date_field.value == "12/10 (木)"
    assert app.tabs.selected_index == 0

    # Navigate to previous month (2026-11)
    app._change_calendar_month(-1)
    assert app.calendar_month_label.value == "2026年11月"
    assert app.sum_gross_text.value == "¥10,100"
    assert len(app.shift_list_column.controls) == 1


def test_holiday_premium_toggle_and_date_autodetect(tmp_path, monkeypatch):
    page = DummyPage()
    store = ShiftStore(tmp_path / "shifts.json")
    app = SalaryCalculatorApp(page, store=store)  # type: ignore[arg-type]
    monkeypatch.setattr(app, "update", lambda: None)

    # default is 0 yen
    assert app.config.holiday_hourly_bonus == 0

    # Saturday auto-enables holiday flag
    app.date_field.value = "2026/12/05"
    app._on_date_changed(None)
    assert app.holiday_switch.value is True
    assert app.preview_gross_text.value == "¥10,100"  # bonus amount still 0

    # Set +200 yen/h on active workplace (workplace-based setting)
    app.config.holiday_hourly_bonus = 200
    app.config.get_active_workplace().holiday_hourly_bonus = 200
    app._recalculate_preview(update_ui=False)
    assert app.preview_gross_text.value == "¥11,700"  # 8h*200=1600
    assert app.preview_bonus_text.value == "¥1,600"

    # Weekday disables flag again (but rate remains)
    app.date_field.value = "2026/12/10"
    app._on_date_changed(None)
    assert app.holiday_switch.value is False
    assert app.preview_gross_text.value == "¥10,100"

    # Manual toggle for a weekday public holiday
    app.holiday_switch.value = True
    app._on_holiday_toggle(None)
    assert app.preview_gross_text.value == "¥11,700"

    app.note_field.value = "祝日"
    app._add_current_shift(None)
    assert app.shifts[0].is_holiday is True
    assert app.shifts[0].holiday_bonus == 1600
