from __future__ import annotations

from datetime import date, datetime

import flet as ft

from salary_logic import (
    CalculatorEngine,
    SalaryConfig,
    ShiftCalculation,
    ShiftRecord,
    ShiftStore,
    WEEKDAYS_JA,
    Workplace,
    build_month_calendar,
    calculate_shift_from_hours,
    calculate_shift_from_times,
    deserialize_app_state,
    filter_shifts_for_month,
    format_date_label,
    format_minutes_hm,
    format_yen,
    is_holiday_or_weekend,
    is_weekend,
    parse_shift_date,
    serialize_app_state,
    shift_month,
    summarize_by_workplace,
    summarize_shifts,
)

WEB_STORAGE_KEY = "kklab_app3_state_v1"

BG_DARK = "#0F1218"
CARD_BG = "#181C24"
PANEL_BG = "#222733"
ACCENT_ORANGE = ft.Colors.ORANGE_600
ACCENT_TEAL = ft.Colors.TEAL_400
TEXT_MUTED = ft.Colors.BLUE_GREY_200


def today_label() -> str:
    return format_date_label(date.today())


class CalcButton(ft.Button):
    """元の Flet Calculator を継承した丸みのある電卓ボタン。"""

    def __init__(
        self,
        label: str,
        on_click,
        *,
        bgcolor: str,
        color: str = ft.Colors.WHITE,
        expand: int = 1,
        height: int = 52,
    ) -> None:
        super().__init__(
            content=ft.Text(label, size=18, weight=ft.FontWeight.W_600),
            data=label,
            on_click=on_click,
            bgcolor=bgcolor,
            color=color,
            expand=expand,
            height=height,
            style=ft.ButtonStyle(
                shape=ft.RoundedRectangleBorder(radius=14),
                padding=0,
            ),
        )


def make_chip(label: str, on_click, *, data=None, active: bool = False) -> ft.Button:
    """クイック入力用のコンパクトなチップボタン。"""
    return ft.Button(
        content=ft.Text(label, size=12, weight=ft.FontWeight.W_500),
        data=label if data is None else data,
        on_click=on_click,
        bgcolor=ACCENT_ORANGE if active else PANEL_BG,
        color=ft.Colors.WHITE,
        height=32,
        style=ft.ButtonStyle(
            shape=ft.RoundedRectangleBorder(radius=10),
            padding=ft.Padding.symmetric(horizontal=10, vertical=0),
        ),
    )


def make_stat_tile(title: str, value_control: ft.Text, accent: str = ft.Colors.WHITE) -> ft.Container:
    """サマリー数値を表示するミニタイル。"""
    value_control.color = accent
    return ft.Container(
        expand=True,
        bgcolor=PANEL_BG,
        border_radius=12,
        padding=10,
        content=ft.Column(
            spacing=2,
            controls=[
                ft.Text(title, size=11, color=TEXT_MUTED),
                value_control,
            ],
        ),
    )


class SalaryCalculatorApp(ft.Container):
    """Flet Calculator 改良版：給料計算＆シフト管理＆高機能電卓アプリ。"""

    def __init__(self, page: ft.Page, store: ShiftStore | None = None) -> None:
        super().__init__()
        self.app_page = page
        self.uses_web_storage = store is None and bool(getattr(page, "web", False))
        self.store = store or ShiftStore()
        if self.uses_web_storage:
            self.config, self.shifts = SalaryConfig(), []
        else:
            self.config, self.shifts = self.store.load()
        self.calc_engine = CalculatorEngine()
        self.input_mode: str = "time"  # "time" | "hours"
        self.latest_calc: ShiftCalculation | None = None
        self.selected_summary_workplace_id: str = "all"
        today = date.today()
        self.summary_year: int = today.year
        self.summary_month: int = today.month
        self.selected_calendar_date: date | None = None
        self._draft_shift_date: date | None = today

        self.width = 480
        self.bgcolor = CARD_BG
        self.border_radius = ft.BorderRadius.all(22)
        self.padding = 18

        self._build_controls()
        self._refresh_workplace_ui()
        self._recalculate_preview(update_ui=False)
        self._refresh_summary(update_ui=False)
        self._refresh_calc_display(update_ui=False)

    def show_toast(self, message: str) -> None:
        self.app_page.show_dialog(
            ft.SnackBar(content=ft.Text(message, color=ft.Colors.WHITE), bgcolor=PANEL_BG)
        )

    def _save_state(self) -> None:
        if self.uses_web_storage:
            payload = serialize_app_state(self.config, self.shifts)
            self.app_page.run_task(self._save_to_web_storage, payload)
            return
        self.store.save(self.config, self.shifts)

    async def _save_to_web_storage(self, payload: str) -> None:
        try:
            await ft.SharedPreferences().set(WEB_STORAGE_KEY, payload)
        except Exception:
            pass

    async def load_from_web_storage(self) -> None:
        if not self.uses_web_storage:
            return
        try:
            raw = await ft.SharedPreferences().get(WEB_STORAGE_KEY)
        except Exception:
            return
        if not isinstance(raw, str) or not raw:
            return
        self.config, self.shifts = deserialize_app_state(raw)
        active_wp = self.config.get_active_workplace()
        self.wage_field.value = str(active_wp.hourly_wage)
        self.transport_field.value = str(active_wp.default_transport)
        self.deduction_slider.value = self.config.deduction_rate
        holiday_yen = max(0, int(getattr(self.config, "holiday_hourly_bonus", 0) or 0))
        self.holiday_rate_dropdown.options = self._holiday_rate_options(holiday_yen)
        self.holiday_rate_dropdown.value = str(holiday_yen)
        self._refresh_workplace_ui()
        self._recalculate_preview(update_ui=False)
        self._refresh_summary(update_ui=False)
        self.update()

    # ------------------------------------------------------------------
    # UI 構築
    # ------------------------------------------------------------------
    def _build_controls(self) -> None:
        self.header_wage_badge = ft.Container(
            bgcolor=PANEL_BG,
            border_radius=12,
            padding=ft.Padding.symmetric(horizontal=10, vertical=6),
            content=ft.Text(
                f"標準時給 {format_yen(self.config.hourly_wage)}",
                size=12,
                color=ACCENT_TEAL,
                weight=ft.FontWeight.W_600,
            ),
        )

        header = ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Row(
                    spacing=8,
                    controls=[
                        ft.Icon(ft.Icons.CALCULATE_ROUNDED, color=ACCENT_ORANGE, size=26),
                        ft.Column(
                            spacing=0,
                            controls=[
                                ft.Text(
                                    "給料かんたん電卓",
                                    size=18,
                                    weight=ft.FontWeight.BOLD,
                                    color=ft.Colors.WHITE,
                                ),
                                ft.Text(
                                    "Flet Calculator 改良版",
                                    size=11,
                                    color=TEXT_MUTED,
                                ),
                            ],
                        ),
                    ],
                ),
                self.header_wage_badge,
            ],
        )

        self.tab_shift_tab = ft.Tab(label="かんたん給料")
        self.tab_calc_tab = ft.Tab(label="給料電卓")
        self.tab_summary_tab = ft.Tab(label=f"月間まとめ ({len(self.shifts)})")
        self.tab_bar = ft.TabBar(
            scrollable=False,
            indicator_color=ACCENT_ORANGE,
            label_color=ft.Colors.WHITE,
            unselected_label_color=TEXT_MUTED,
            tabs=[self.tab_shift_tab, self.tab_calc_tab, self.tab_summary_tab],
        )
        self.tabs = ft.Tabs(
            length=3,
            selected_index=0,
            on_change=self._on_tab_change,
            content=self.tab_bar,
        )

        self.shift_view = self._build_shift_view()
        self.calc_view = self._build_calc_view()
        self.summary_view = self._build_summary_view()

        self.calc_view.visible = False
        self.summary_view.visible = False

        self.content = ft.Column(
            spacing=14,
            controls=[
                header,
                self.tabs,
                self.shift_view,
                self.calc_view,
                self.summary_view,
            ],
        )

    def _holiday_rate_options(self, current_yen: int) -> list[ft.dropdown.Option]:
        presets = [0, 50, 100, 150, 200, 250, 300, 350, 400, 450, 500]
        options = [
            ft.dropdown.Option(key=str(v), text=("なし" if v == 0 else f"+{v}円/時"))
            for v in presets
        ]
        if current_yen not in presets:
            options.append(ft.dropdown.Option(key=str(current_yen), text=f"+{current_yen}円/時"))
        return options

    def _build_shift_view(self) -> ft.Container:
        self.workplace_chips_row = ft.Row(wrap=True, spacing=6)
        self.add_workplace_button = ft.OutlinedButton(
            content="勤務先を追加",
            icon=ft.Icons.ADD_ROUNDED,
            on_click=self._open_add_workplace_dialog,
            style=ft.ButtonStyle(
                color=ACCENT_TEAL,
                side=ft.BorderSide(1, ACCENT_TEAL),
                shape=ft.RoundedRectangleBorder(radius=10),
                padding=ft.Padding.symmetric(horizontal=10, vertical=0),
            ),
        )
        self.edit_workplace_button = ft.IconButton(
            icon=ft.Icons.EDIT_OUTLINED,
            icon_size=18,
            icon_color=TEXT_MUTED,
            tooltip="選択中の勤務先を編集・削除",
            on_click=self._open_edit_workplace_dialog,
        )
        workplace_card = ft.Container(
            bgcolor=PANEL_BG,
            border_radius=12,
            padding=10,
            content=ft.Column(
                spacing=8,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Text("勤務先（掛け持ち切替）", size=12, color=TEXT_MUTED),
                            ft.Row(
                                spacing=2,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    self.edit_workplace_button,
                                    self.add_workplace_button,
                                ],
                            ),
                        ],
                    ),
                    self.workplace_chips_row,
                ],
            ),
        )

        self.mode_time_btn = make_chip(
            "時刻で入力 (開始〜終了)", self._set_input_mode, data="time", active=True
        )
        self.mode_hours_btn = make_chip(
            "時間数で入力 (○.○h)", self._set_input_mode, data="hours", active=False
        )

        active_wp = self.config.get_active_workplace()
        self.wage_field = ft.TextField(
            label="時給 (円)",
            value=str(active_wp.hourly_wage),
            keyboard_type=ft.KeyboardType.NUMBER,
            dense=True,
            expand=True,
            on_change=lambda _: self._recalculate_preview(),
        )
        self.transport_field = ft.TextField(
            label="交通費 (円)",
            value=str(active_wp.default_transport),
            keyboard_type=ft.KeyboardType.NUMBER,
            dense=True,
            expand=True,
            on_change=lambda _: self._recalculate_preview(),
        )
        wage_presets = ft.Row(
            wrap=True,
            spacing=6,
            controls=[
                make_chip(f"¥{w:,}", self._set_wage_preset, data=w)
                for w in (1100, 1200, 1300, 1500, 1800)
            ],
        )

        # 時刻モード
        self.start_field = ft.TextField(
            label="開始 (HH:MM)",
            value="09:00",
            dense=True,
            expand=True,
            on_change=lambda _: self._recalculate_preview(),
        )
        self.end_field = ft.TextField(
            label="終了 (HH:MM)",
            value="18:00",
            dense=True,
            expand=True,
            on_change=lambda _: self._recalculate_preview(),
        )
        shift_presets = ft.Row(
            wrap=True,
            spacing=6,
            controls=[
                make_chip("早番 9-17", self._set_shift_preset, data=("09:00", "17:00", 45)),
                make_chip("通し 9-18", self._set_shift_preset, data=("09:00", "18:00", 60)),
                make_chip("夕方 17-22", self._set_shift_preset, data=("17:00", "22:00", 0)),
                make_chip("夜勤 22-05", self._set_shift_preset, data=("22:00", "05:00", 60)),
            ],
        )
        self.time_inputs_box = ft.Column(
            spacing=8,
            controls=[
                ft.Row(spacing=10, controls=[self.start_field, self.end_field]),
                shift_presets,
            ],
        )

        # 時間数モード
        self.hours_field = ft.TextField(
            label="勤務時間 (h)",
            value="8.0",
            keyboard_type=ft.KeyboardType.NUMBER,
            dense=True,
            expand=True,
            on_change=lambda _: self._recalculate_preview(),
        )
        self.night_hours_field = ft.TextField(
            label="うち深夜 (h)",
            value="0",
            keyboard_type=ft.KeyboardType.NUMBER,
            dense=True,
            expand=True,
            on_change=lambda _: self._recalculate_preview(),
        )
        hour_chips = ft.Row(
            wrap=True,
            spacing=6,
            controls=[
                make_chip("+0.5h", self._add_hours, data=0.5),
                make_chip("+1h", self._add_hours, data=1.0),
                make_chip("+4h", self._add_hours, data=4.0),
                make_chip("+8h", self._add_hours, data=8.0),
                make_chip("リセット", self._reset_hours, data=0.0),
            ],
        )
        self.hours_inputs_box = ft.Column(
            visible=False,
            spacing=8,
            controls=[
                ft.Row(spacing=10, controls=[self.hours_field, self.night_hours_field]),
                hour_chips,
            ],
        )

        # 休憩時間
        self.break_field = ft.TextField(
            label="休憩 (分)",
            value="60",
            keyboard_type=ft.KeyboardType.NUMBER,
            dense=True,
            width=105,
            on_change=lambda _: self._recalculate_preview(),
        )
        break_row = ft.Row(
            spacing=6,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                self.break_field,
                ft.Row(
                    wrap=True,
                    spacing=6,
                    expand=True,
                    controls=[
                        make_chip(f"{m}分", self._set_break_preset, data=m)
                        for m in (0, 15, 30, 45, 60)
                    ],
                ),
            ],
        )

        # プレビューカード
        self.preview_gross_text = ft.Text(
            "¥0", size=30, weight=ft.FontWeight.BOLD, color=ACCENT_TEAL
        )
        self.preview_net_text = ft.Text("", size=12, color=TEXT_MUTED)
        self.preview_worked_text = ft.Text("-", size=14, weight=ft.FontWeight.BOLD)
        self.preview_base_text = ft.Text("-", size=14, weight=ft.FontWeight.BOLD)
        self.preview_bonus_text = ft.Text("-", size=14, weight=ft.FontWeight.BOLD)
        self.preview_bonus_detail_text = ft.Text("", size=11, color=TEXT_MUTED)
        self.preview_error_text = ft.Text("", size=12, color=ft.Colors.RED_300, visible=False)

        preview_card = ft.Container(
            bgcolor=BG_DARK,
            border_radius=16,
            padding=14,
            border=ft.Border.all(1, ft.Colors.WHITE_12),
            content=ft.Column(
                spacing=10,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.END,
                        controls=[
                            ft.Column(
                                spacing=2,
                                controls=[
                                    ft.Text("今回の見込み支給額", size=12, color=TEXT_MUTED),
                                    self.preview_gross_text,
                                ],
                            ),
                            self.preview_net_text,
                        ],
                    ),
                    self.preview_error_text,
                    ft.Row(
                        spacing=8,
                        controls=[
                            make_stat_tile("実働時間", self.preview_worked_text),
                            make_stat_tile("基本給", self.preview_base_text),
                            make_stat_tile("残業/深夜/休日", self.preview_bonus_text, ACCENT_ORANGE),
                        ],
                    ),
                    self.preview_bonus_detail_text,
                ],
            ),
        )

        # 日付・休日加給（先頭に配置）
        self.date_field = ft.TextField(
            label="日付",
            value=format_date_label(self._draft_shift_date or date.today()),
            dense=True,
            expand=True,
            on_change=self._on_date_changed,
        )
        date_picker_button = ft.IconButton(
            icon=ft.Icons.CALENDAR_MONTH_ROUNDED,
            icon_color=ACCENT_TEAL,
            icon_size=22,
            tooltip="カレンダーから日付を選択",
            on_click=self._open_date_picker,
        )
        self.holiday_switch = ft.Switch(
            label="土日祝 加給",
            value=is_holiday_or_weekend(self._draft_shift_date or date.today()),
            active_color=ACCENT_ORANGE,
            on_change=self._on_holiday_toggle,
        )
        holiday_yen = max(0, int(getattr(self.config, "holiday_hourly_bonus", 0) or 0))
        self.holiday_rate_dropdown = ft.Dropdown(
            label="土日祝加給",
            value=str(holiday_yen),
            width=140,
            dense=True,
            options=self._holiday_rate_options(holiday_yen),
            on_select=self._on_holiday_rate_changed,
        )
        self.note_field = ft.TextField(
            label="メモ (例: 通常シフト)",
            value="",
            dense=True,
            expand=True,
        )

        date_card = ft.Container(
            bgcolor=PANEL_BG,
            border_radius=12,
            padding=10,
            content=ft.Column(
                spacing=8,
                controls=[
                    ft.Row(
                        spacing=6,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[self.date_field, date_picker_button],
                    ),
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[self.holiday_switch, self.holiday_rate_dropdown],
                    ),
                    self.note_field,
                ],
            ),
        )

        save_button = ft.Button(
            content=ft.Row(
                alignment=ft.MainAxisAlignment.CENTER,
                spacing=6,
                controls=[
                    ft.Icon(ft.Icons.ADD_TASK_ROUNDED, size=18),
                    ft.Text("このシフトを記録する", size=14, weight=ft.FontWeight.BOLD),
                ],
            ),
            bgcolor=ACCENT_ORANGE,
            color=ft.Colors.WHITE,
            height=46,
            on_click=self._add_current_shift,
            style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=14)),
        )

        return ft.Container(
            content=ft.Column(
                spacing=12,
                controls=[
                    date_card,
                    workplace_card,
                    ft.Row(spacing=8, controls=[self.mode_time_btn, self.mode_hours_btn]),
                    ft.Row(spacing=10, controls=[self.wage_field, self.transport_field]),
                    wage_presets,
                    self.time_inputs_box,
                    self.hours_inputs_box,
                    break_row,
                    preview_card,
                    save_button,
                ],
            )
        )

    def _build_calc_view(self) -> ft.Container:
        self.calc_expr_text = ft.Text("", size=13, color=TEXT_MUTED)
        self.calc_result_text = ft.Text(
            "0",
            size=38,
            weight=ft.FontWeight.BOLD,
            color=ft.Colors.WHITE,
        )

        display_box = ft.Container(
            bgcolor=BG_DARK,
            border_radius=16,
            padding=16,
            border=ft.Border.all(1, ft.Colors.WHITE_12),
            content=ft.Column(
                spacing=4,
                horizontal_alignment=ft.CrossAxisAlignment.END,
                controls=[
                    ft.Row(alignment=ft.MainAxisAlignment.END, controls=[self.calc_expr_text]),
                    ft.Row(alignment=ft.MainAxisAlignment.END, controls=[self.calc_result_text]),
                ],
            ),
        )

        salary_quick_bar = ft.Row(
            wrap=True,
            spacing=6,
            controls=[
                make_chip("×時給", self._on_calc_salary_action, data="mul_wage"),
                make_chip("÷時給", self._on_calc_salary_action, data="div_wage"),
                make_chip("×1.25割増", self._on_calc_salary_action, data="overtime"),
                make_chip("+交通費", self._on_calc_salary_action, data="add_transport"),
                make_chip("手取り目安", self._on_calc_salary_action, data="net_pay"),
                make_chip("シフトへ反映", self._send_calc_to_shift, active=True),
            ],
        )

        keypad_rows = [
            [
                ("AC", ft.Colors.BLUE_GREY_200, ft.Colors.BLACK, 1),
                ("⌫", ft.Colors.BLUE_GREY_200, ft.Colors.BLACK, 1),
                ("%", ft.Colors.BLUE_GREY_200, ft.Colors.BLACK, 1),
                ("/", ACCENT_ORANGE, ft.Colors.WHITE, 1),
            ],
            [
                ("7", ft.Colors.WHITE_24, ft.Colors.WHITE, 1),
                ("8", ft.Colors.WHITE_24, ft.Colors.WHITE, 1),
                ("9", ft.Colors.WHITE_24, ft.Colors.WHITE, 1),
                ("*", ACCENT_ORANGE, ft.Colors.WHITE, 1),
            ],
            [
                ("4", ft.Colors.WHITE_24, ft.Colors.WHITE, 1),
                ("5", ft.Colors.WHITE_24, ft.Colors.WHITE, 1),
                ("6", ft.Colors.WHITE_24, ft.Colors.WHITE, 1),
                ("-", ACCENT_ORANGE, ft.Colors.WHITE, 1),
            ],
            [
                ("1", ft.Colors.WHITE_24, ft.Colors.WHITE, 1),
                ("2", ft.Colors.WHITE_24, ft.Colors.WHITE, 1),
                ("3", ft.Colors.WHITE_24, ft.Colors.WHITE, 1),
                ("+", ACCENT_ORANGE, ft.Colors.WHITE, 1),
            ],
            [
                ("+/-", ft.Colors.WHITE_24, ft.Colors.WHITE, 1),
                ("0", ft.Colors.WHITE_24, ft.Colors.WHITE, 1),
                (".", ft.Colors.WHITE_24, ft.Colors.WHITE, 1),
                ("=", ACCENT_TEAL, ft.Colors.BLACK, 1),
            ],
        ]

        rows = [
            ft.Row(
                spacing=8,
                controls=[
                    CalcButton(
                        label,
                        self._on_calc_button_click,
                        bgcolor=bg,
                        color=fg,
                        expand=exp,
                    )
                    for label, bg, fg, exp in row_spec
                ],
            )
            for row_spec in keypad_rows
        ]

        self.calc_context_label = ft.Text(
            "", size=11, color=TEXT_MUTED
        )
        self.calc_workplace_chips_row = ft.Row(wrap=True, spacing=6)

        return ft.Container(
            content=ft.Column(
                spacing=10,
                controls=[
                    display_box,
                    self.calc_workplace_chips_row,
                    self.calc_context_label,
                    salary_quick_bar,
                    *rows,
                    ft.Text(
                        "キーボード入力対応: 数字 / + - * / Enter(=) / Backspace / Esc(AC)",
                        size=11,
                        color=TEXT_MUTED,
                    ),
                ],
            )
        )

    def _build_summary_view(self) -> ft.Container:
        self.calendar_month_label = ft.Text(
            f"{self.summary_year}年{self.summary_month}月",
            size=16,
            weight=ft.FontWeight.BOLD,
            color=ft.Colors.WHITE,
        )
        self.calendar_today_btn = ft.TextButton(
            content="今月",
            on_click=self._reset_calendar_to_today,
            visible=False,
        )
        self.calendar_grid_column = ft.Column(spacing=4)

        weekday_headers = ft.Row(
            spacing=4,
            controls=[
                ft.Container(
                    expand=True,
                    bgcolor="#3D3118" if idx == 0 else PANEL_BG,
                    border_radius=6,
                    padding=ft.Padding.symmetric(vertical=4),
                    alignment=ft.Alignment.CENTER,
                    content=ft.Text(
                        label,
                        size=11,
                        weight=ft.FontWeight.BOLD,
                        color=(
                            ACCENT_ORANGE
                            if idx == 0
                            else (ft.Colors.BLUE_300 if idx == 6 else TEXT_MUTED)
                        ),
                    ),
                )
                for idx, label in enumerate(["日", "月", "火", "水", "木", "金", "土"])
            ],
        )

        calendar_card = ft.Container(
            bgcolor=BG_DARK,
            border_radius=16,
            padding=10,
            border=ft.Border.all(1, ft.Colors.WHITE_12),
            content=ft.Column(
                spacing=8,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.IconButton(
                                icon=ft.Icons.CHEVRON_LEFT_ROUNDED,
                                icon_color=ft.Colors.WHITE,
                                icon_size=22,
                                tooltip="前月",
                                on_click=lambda _: self._change_calendar_month(-1),
                            ),
                            ft.Row(
                                spacing=4,
                                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                                controls=[
                                    self.calendar_month_label,
                                    self.calendar_today_btn,
                                ],
                            ),
                            ft.IconButton(
                                icon=ft.Icons.CHEVRON_RIGHT_ROUNDED,
                                icon_color=ft.Colors.WHITE,
                                icon_size=22,
                                tooltip="翌月",
                                on_click=lambda _: self._change_calendar_month(1),
                            ),
                        ],
                    ),
                    weekday_headers,
                    self.calendar_grid_column,
                ],
            ),
        )

        self.sum_gross_text = ft.Text("¥0", size=15, weight=ft.FontWeight.BOLD, color=ACCENT_TEAL)
        self.sum_deduction_text = ft.Text(
            "-¥0", size=15, weight=ft.FontWeight.BOLD, color=ft.Colors.RED_300
        )
        self.sum_net_text = ft.Text("¥0", size=15, weight=ft.FontWeight.BOLD, color=ft.Colors.WHITE)

        totals_strip = ft.Row(
            spacing=6,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                ft.Container(
                    expand=True,
                    bgcolor=BG_DARK,
                    border_radius=12,
                    padding=ft.Padding.symmetric(horizontal=8, vertical=7),
                    border=ft.Border.all(1, ft.Colors.WHITE_12),
                    content=ft.Column(
                        spacing=1,
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Text("総支給", size=10, color=TEXT_MUTED),
                            self.sum_gross_text,
                        ],
                    ),
                ),
                ft.Container(
                    expand=True,
                    bgcolor=BG_DARK,
                    border_radius=12,
                    padding=ft.Padding.symmetric(horizontal=8, vertical=7),
                    border=ft.Border.all(1, ft.Colors.WHITE_12),
                    content=ft.Column(
                        spacing=1,
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Text("控除目安", size=10, color=TEXT_MUTED),
                            self.sum_deduction_text,
                        ],
                    ),
                ),
                ft.Container(
                    expand=True,
                    bgcolor="#133A3B",
                    border_radius=12,
                    padding=ft.Padding.symmetric(horizontal=8, vertical=7),
                    border=ft.Border.all(1, ACCENT_TEAL),
                    content=ft.Column(
                        spacing=1,
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Text("手取り目安", size=10, color=ft.Colors.TEAL_100),
                            self.sum_net_text,
                        ],
                    ),
                ),
                ft.IconButton(
                    icon=ft.Icons.ADD_ROUNDED,
                    icon_color=ft.Colors.WHITE,
                    bgcolor=ACCENT_ORANGE,
                    icon_size=24,
                    tooltip="選択日にシフトを追加",
                    on_click=self._add_shift_from_calendar,
                ),
            ],
        )

        self.sum_days_text = ft.Text("0日", size=14, weight=ft.FontWeight.BOLD)
        self.sum_hours_text = ft.Text("0分", size=14, weight=ft.FontWeight.BOLD)
        self.sum_bonus_text = ft.Text("¥0", size=14, weight=ft.FontWeight.BOLD)
        self.sum_transport_text = ft.Text("¥0", size=14, weight=ft.FontWeight.BOLD)

        self.wall_label_text = ft.Text("", size=12, color=TEXT_MUTED)
        self.wall_progress = ft.ProgressBar(
            value=0.0,
            bar_height=8,
            color=ACCENT_TEAL,
            bgcolor=PANEL_BG,
            border_radius=ft.BorderRadius.all(6),
        )

        self.deduction_label = ft.Text(
            f"控除目安率: {self.config.deduction_rate:.0f}%", size=12, color=ft.Colors.WHITE
        )
        self.deduction_slider = ft.Slider(
            min=0,
            max=30,
            divisions=30,
            value=self.config.deduction_rate,
            active_color=ACCENT_ORANGE,
            on_change=self._on_deduction_changed,
        )

        summary_detail_card = ft.Container(
            bgcolor=BG_DARK,
            border_radius=16,
            padding=12,
            border=ft.Border.all(1, ft.Colors.WHITE_12),
            content=ft.Column(
                spacing=8,
                controls=[
                    ft.Row(
                        spacing=8,
                        controls=[
                            make_stat_tile("出勤日数", self.sum_days_text),
                            make_stat_tile("総実働", self.sum_hours_text),
                            make_stat_tile("割増手当", self.sum_bonus_text, ACCENT_ORANGE),
                            make_stat_tile("交通費", self.sum_transport_text),
                        ],
                    ),
                    ft.Column(spacing=4, controls=[self.wall_label_text, self.wall_progress]),
                    ft.Column(spacing=0, controls=[self.deduction_label, self.deduction_slider]),
                ],
            ),
        )

        self.workplace_summary_column = ft.Column(spacing=6)
        self.workplace_summary_card = ft.Container(
            bgcolor=BG_DARK,
            border_radius=14,
            padding=12,
            border=ft.Border.all(1, ft.Colors.WHITE_12),
            visible=False,
            content=ft.Column(
                spacing=8,
                controls=[
                    ft.Text("勤務先別の集計", size=12, weight=ft.FontWeight.W_600, color=TEXT_MUTED),
                    self.workplace_summary_column,
                ],
            ),
        )
        self.summary_filter_row = ft.Row(wrap=True, spacing=6)
        self.shift_list_header_text = ft.Text(
            "今月のシフト一覧", size=13, weight=ft.FontWeight.W_600, color=ft.Colors.WHITE
        )
        self.clear_day_filter_btn = ft.TextButton(
            content="すべて表示",
            visible=False,
            on_click=self._clear_selected_day,
        )
        self.shift_list_column = ft.Column(spacing=8)

        shift_list_header = ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            controls=[
                self.shift_list_header_text,
                self.clear_day_filter_btn,
            ],
        )

        actions_row = ft.Row(
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            controls=[
                ft.OutlinedButton(
                    content="CSVをコピー",
                    icon=ft.Icons.COPY_ALL_ROUNDED,
                    on_click=self._copy_csv,
                ),
                ft.TextButton(
                    content="すべて削除",
                    on_click=self._clear_all_shifts,
                ),
            ],
        )

        return ft.Container(
            content=ft.Column(
                spacing=12,
                controls=[
                    self.summary_filter_row,
                    calendar_card,
                    totals_strip,
                    shift_list_header,
                    self.shift_list_column,
                    summary_detail_card,
                    self.workplace_summary_card,
                    actions_row,
                ],
            )
        )

    # ------------------------------------------------------------------
    # イベントハンドラ（タブ & シフト入力）
    # ------------------------------------------------------------------
    def _on_tab_change(self, e) -> None:
        idx = self.tabs.selected_index
        self.shift_view.visible = idx == 0
        self.calc_view.visible = idx == 1
        self.summary_view.visible = idx == 2
        self.update()

    def _set_input_mode(self, e) -> None:
        self.input_mode = e.control.data
        is_time = self.input_mode == "time"
        self.mode_time_btn.bgcolor = ACCENT_ORANGE if is_time else PANEL_BG
        self.mode_hours_btn.bgcolor = PANEL_BG if is_time else ACCENT_ORANGE
        self.time_inputs_box.visible = is_time
        self.hours_inputs_box.visible = not is_time
        self._recalculate_preview()

    def _sync_holiday_from_date(self) -> None:
        resolved = self._resolve_shift_date(self.date_field.value or "")
        if resolved is not None:
            self.holiday_switch.value = is_holiday_or_weekend(resolved)

    def _on_date_changed(self, _) -> None:
        self._sync_holiday_from_date()
        self._recalculate_preview()

    def _on_holiday_toggle(self, _) -> None:
        self._recalculate_preview()

    def _on_holiday_rate_changed(self, e) -> None:
        try:
            yen = int(float(e.control.value))
        except (TypeError, ValueError):
            yen = 0
        self.config.holiday_hourly_bonus = max(0, min(500, yen))
        active_wp = self.config.get_active_workplace()
        active_wp.holiday_hourly_bonus = self.config.holiday_hourly_bonus
        self._save_state()
        self._recalculate_preview()

    def _open_date_picker(self, _) -> None:
        current = self._resolve_shift_date(self.date_field.value or "") or date.today()

        def on_date_selected(e) -> None:
            selected = e.control.value
            if isinstance(selected, datetime):
                selected = selected.date()
            if isinstance(selected, date):
                self._draft_shift_date = selected
                self.date_field.value = format_date_label(selected)
                self._sync_holiday_from_date()
                self._recalculate_preview()
            self.app_page.pop_dialog()

        date_picker = ft.DatePicker(
            value=current,
            first_date=date(2000, 1, 1),
            last_date=date(2100, 12, 31),
            modal=True,
            help_text="シフト日を選択",
            confirm_text="決定",
            cancel_text="キャンセル",
            on_change=on_date_selected,
        )
        self.app_page.show_dialog(date_picker)

    def _refresh_workplace_ui(self) -> None:
        active_wp = self.config.get_active_workplace()
        self.header_wage_badge.content.value = (
            f"{active_wp.name} {format_yen(active_wp.hourly_wage)}"
        )
        holiday_yen = max(0, int(getattr(active_wp, "holiday_hourly_bonus", getattr(self.config, "holiday_hourly_bonus", 0)) or 0))
        night_pct = int(round(max(0.0, float(getattr(active_wp, "night_rate_bonus", getattr(self.config, "night_rate_bonus", 0.0)))) * 100))
        self.calc_context_label.value = (
            f"給与クイック計算（{active_wp.name}: 時給{format_yen(active_wp.hourly_wage)} / "
            f"交通費{format_yen(active_wp.default_transport)} / 深夜+{night_pct}% / 土日祝+{holiday_yen}円/h）"
        )
        self.workplace_chips_row.controls = [
            make_chip(
                f"{wp.name} ({format_yen(wp.hourly_wage)})",
                self._on_select_workplace,
                data=wp.id,
                active=(wp.id == active_wp.id),
            )
            for wp in self.config.workplaces
        ]
        self.calc_workplace_chips_row.controls = [
            make_chip(
                f"{wp.name} {format_yen(wp.hourly_wage)}",
                self._on_select_workplace,
                data=wp.id,
                active=(wp.id == active_wp.id),
            )
            for wp in self.config.workplaces
        ]

    def select_workplace(self, workplace_id: str, *, update_ui: bool = True) -> None:
        wp = self.config.set_active_workplace(workplace_id)
        self.wage_field.value = str(wp.hourly_wage)
        self.transport_field.value = str(wp.default_transport)
        self.holiday_rate_dropdown.value = str(max(0, int(getattr(wp, "holiday_hourly_bonus", 0) or 0)))
        self._refresh_workplace_ui()
        self._recalculate_preview(update_ui=False)
        self._save_state()
        if update_ui:
            self.update()

    def add_workplace(
        self,
        name: str,
        hourly_wage: int,
        default_transport: int = 0,
        night_rate_bonus: float = 0.25,
        holiday_hourly_bonus: int = 0,
        *,
        update_ui: bool = True,
    ) -> Workplace:
        wp = self.config.add_workplace(name, hourly_wage, default_transport, night_rate_bonus, holiday_hourly_bonus)
        self.wage_field.value = str(wp.hourly_wage)
        self.transport_field.value = str(wp.default_transport)
        self.holiday_rate_dropdown.value = str(max(0, int(getattr(wp, "holiday_hourly_bonus", 0) or 0)))
        self._refresh_workplace_ui()
        self._recalculate_preview(update_ui=False)
        self._refresh_summary(update_ui=False)
        self._save_state()
        if update_ui:
            self.update()
        return wp

    def _on_select_workplace(self, e) -> None:
        self.select_workplace(str(e.control.data))

    def _open_add_workplace_dialog(self, _) -> None:
        self._open_workplace_dialog(workplace=None)

    def _open_edit_workplace_dialog(self, _) -> None:
        self._open_workplace_dialog(workplace=self.config.get_active_workplace())

    def _open_workplace_dialog(self, workplace: Workplace | None) -> None:
        is_edit = workplace is not None
        name_field = ft.TextField(
            label="勤務先名 (例: コンビニ / カフェ)",
            value=workplace.name if workplace else "",
            dense=True,
            autofocus=True,
        )
        wage_field = ft.TextField(
            label="時給 (円)",
            value=str(workplace.hourly_wage if workplace else self.config.hourly_wage),
            keyboard_type=ft.KeyboardType.NUMBER,
            dense=True,
        )
        transport_field = ft.TextField(
            label="交通費 (円)",
            value=str(
                workplace.default_transport if workplace else self.config.default_transport
            ),
            keyboard_type=ft.KeyboardType.NUMBER,
            dense=True,
        )
        night_pct_default = int(round((workplace.night_rate_bonus if workplace else self.config.night_rate_bonus) * 100))
        night_options = [0, 10, 15, 20, 25, 30, 35, 40, 50]
        night_options_ui = [ft.dropdown.Option(key=str(v), text=f"+{v}%") for v in night_options]
        if night_pct_default not in night_options:
            night_options_ui.append(ft.dropdown.Option(key=str(night_pct_default), text=f"+{night_pct_default}%"))
        night_rate_dropdown = ft.Dropdown(
            label="深夜加給",
            value=str(night_pct_default),
            dense=True,
            options=night_options_ui,
        )
        holiday_default = int(getattr(workplace, "holiday_hourly_bonus", self.config.holiday_hourly_bonus) if workplace else self.config.holiday_hourly_bonus)
        holiday_opts = [0, 50, 100, 150, 200, 250, 300, 350, 400, 450, 500]
        holiday_opts_ui = [ft.dropdown.Option(key=str(v), text=("なし" if v == 0 else f"+{v}円/時")) for v in holiday_opts]
        if holiday_default not in holiday_opts:
            holiday_opts_ui.append(ft.dropdown.Option(key=str(holiday_default), text=f"+{holiday_default}円/時"))
        holiday_bonus_dropdown = ft.Dropdown(
            label="土日祝加給",
            value=str(holiday_default),
            dense=True,
            options=holiday_opts_ui,
        )
        error_text = ft.Text("", size=12, color=ft.Colors.RED_300, visible=False)

        def on_close(_):
            self.app_page.pop_dialog()

        def on_submit(_):
            name = (name_field.value or "").strip()
            wage = self._parse_int(wage_field.value, -1)
            transport = self._parse_int(transport_field.value, 0)
            try:
                night_rate = max(0.0, float(night_rate_dropdown.value or 0)) / 100.0
            except (TypeError, ValueError):
                night_rate = 0.0
            try:
                holiday_bonus = max(0, min(500, int(float(holiday_bonus_dropdown.value or 0))))
            except (TypeError, ValueError):
                holiday_bonus = 0
            if not name:
                error_text.value = "勤務先名を入力してください。"
                error_text.visible = True
                dialog.update()
                return
            if wage <= 0:
                error_text.value = "時給は1円以上で入力してください。"
                error_text.visible = True
                dialog.update()
                return

            self.app_page.pop_dialog()
            if is_edit and workplace is not None:
                self.config.update_workplace(
                    workplace.id,
                    name=name,
                    hourly_wage=wage,
                    default_transport=transport,
                    night_rate_bonus=night_rate,
                    holiday_hourly_bonus=holiday_bonus,
                )
                if self.config.active_workplace_id == workplace.id:
                    self.wage_field.value = str(wage)
                    self.transport_field.value = str(transport)
                    self.holiday_rate_dropdown.value = str(holiday_bonus)
                    self.config.holiday_hourly_bonus = holiday_bonus
                    self.config.night_rate_bonus = night_rate
                self._refresh_workplace_ui()
                self._recalculate_preview(update_ui=False)
                self._refresh_summary(update_ui=False)
                self._save_state()
                self.show_toast(f"「{name}」の設定を更新しました。")
                self.update()
            else:
                wp = self.add_workplace(name, wage, transport, night_rate, holiday_bonus, update_ui=False)
                self.show_toast(f"勤務先「{wp.name}」(時給{format_yen(wp.hourly_wage)}) を追加しました。")
                self.update()

        def on_delete(_):
            if workplace is None or len(self.config.workplaces) <= 1:
                return
            self.app_page.pop_dialog()
            removed_name = workplace.name
            active = self.config.remove_workplace(workplace.id)
            if self.selected_summary_workplace_id == workplace.id:
                self.selected_summary_workplace_id = "all"
            self.wage_field.value = str(active.hourly_wage)
            self.transport_field.value = str(active.default_transport)
            self._refresh_workplace_ui()
            self._recalculate_preview(update_ui=False)
            self._refresh_summary(update_ui=False)
            self._save_state()
            self.show_toast(f"勤務先「{removed_name}」を削除しました。")
            self.update()

        actions: list[ft.Control] = []
        if is_edit and len(self.config.workplaces) > 1:
            actions.append(
                ft.TextButton(
                    content=ft.Text("削除", color=ft.Colors.RED_300),
                    on_click=on_delete,
                )
            )
        actions.extend(
            [
                ft.TextButton(content="キャンセル", on_click=on_close),
                ft.Button(
                    content="保存" if is_edit else "追加する",
                    bgcolor=ACCENT_ORANGE,
                    color=ft.Colors.WHITE,
                    on_click=on_submit,
                ),
            ]
        )

        dialog = ft.AlertDialog(
            modal=True,
            bgcolor=CARD_BG,
            title=ft.Text(
                "勤務先を編集" if is_edit else "勤務先を追加",
                size=17,
                weight=ft.FontWeight.BOLD,
                color=ft.Colors.WHITE,
            ),
            content=ft.Column(
                tight=True,
                spacing=10,
                width=340,
                controls=[name_field, wage_field, transport_field, night_rate_dropdown, holiday_bonus_dropdown, error_text],
            ),
            actions=actions,
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.app_page.show_dialog(dialog)

    def _set_wage_preset(self, e) -> None:
        wage = int(e.control.data)
        self.wage_field.value = str(wage)
        self._recalculate_preview()
        self._save_state()

    def _set_shift_preset(self, e) -> None:
        start_t, end_t, brk = e.control.data
        self.start_field.value = start_t
        self.end_field.value = end_t
        self.break_field.value = str(brk)
        self._recalculate_preview()

    def _set_break_preset(self, e) -> None:
        self.break_field.value = str(int(e.control.data))
        self._recalculate_preview()

    def _add_hours(self, e) -> None:
        current = self._parse_float(self.hours_field.value, 0.0)
        self.hours_field.value = f"{current + float(e.control.data):g}"
        self._recalculate_preview()

    def _reset_hours(self, _) -> None:
        self.hours_field.value = "0"
        self.night_hours_field.value = "0"
        self.break_field.value = "0"
        self._recalculate_preview()

    def _parse_int(self, text: str | None, default: int = 0) -> int:
        try:
            return max(0, int(float((text or "").strip())))
        except ValueError:
            return default

    def _parse_float(self, text: str | None, default: float = 0.0) -> float:
        try:
            return max(0.0, float((text or "").strip()))
        except ValueError:
            return default

    def _recalculate_preview(self, update_ui: bool = True) -> None:
        active_wp = self.config.get_active_workplace()
        wage = self._parse_int(self.wage_field.value, active_wp.hourly_wage)
        transport = self._parse_int(self.transport_field.value, 0)
        brk = self._parse_int(self.break_field.value, 0)

        if wage > 0:
            active_wp.hourly_wage = wage
            self.config.hourly_wage = wage
        active_wp.default_transport = transport
        self.config.default_transport = transport
        # 勤務先ごとの加給設定を計算へ反映
        active_wp.night_rate_bonus = max(0.0, float(getattr(self.config, "night_rate_bonus", 0.0)))
        active_wp.holiday_hourly_bonus = max(0, int(getattr(self.config, "holiday_hourly_bonus", 0) or 0))
        self._refresh_workplace_ui()

        is_holiday = bool(self.holiday_switch.value)
        shift_date = self._resolve_shift_date(self.date_field.value or "")

        try:
            if self.input_mode == "time":
                calc = calculate_shift_from_times(
                    self.start_field.value or "",
                    self.end_field.value or "",
                    break_minutes=brk,
                    hourly_wage=wage,
                    transport_pay=transport,
                    config=self.config,
                    is_holiday=is_holiday,
                    shift_date=shift_date,
                )
            else:
                hours = self._parse_float(self.hours_field.value, 0.0)
                night_h = self._parse_float(self.night_hours_field.value, 0.0)
                calc = calculate_shift_from_hours(
                    hours,
                    break_minutes=brk,
                    night_hours=night_h,
                    hourly_wage=wage,
                    transport_pay=transport,
                    config=self.config,
                    is_holiday=is_holiday,
                )
            self.latest_calc = calc
            self.preview_error_text.visible = False
            self.preview_gross_text.value = format_yen(calc.gross_pay)
            if self.config.deduction_rate > 0:
                self.preview_net_text.value = (
                    f"手取り目安 {format_yen(calc.net_pay)} (-{self.config.deduction_rate:.0f}%)"
                )
            else:
                self.preview_net_text.value = f"交通費 {format_yen(calc.transport_pay)} 込"
            self.preview_worked_text.value = format_minutes_hm(calc.worked_minutes)
            self.preview_base_text.value = format_yen(calc.base_pay)
            bonus_total = calc.overtime_bonus + calc.night_bonus + calc.holiday_bonus
            self.preview_bonus_text.value = format_yen(bonus_total)
            self.preview_bonus_detail_text.value = (
                f"内訳  残業 {format_yen(calc.overtime_bonus)} / "
                f"深夜 {format_yen(calc.night_bonus)} / "
                f"土日祝 {format_yen(calc.holiday_bonus)}"
            )
        except ValueError as err:
            self.latest_calc = None
            self.preview_error_text.value = str(err)
            self.preview_error_text.visible = True
            self.preview_gross_text.value = "¥0"
            self.preview_net_text.value = ""
            self.preview_worked_text.value = "-"
            self.preview_base_text.value = "-"
            self.preview_bonus_text.value = "-"
            self.preview_bonus_detail_text.value = ""

        if update_ui:
            self.update()

    def _resolve_shift_date(self, date_label: str) -> date | None:
        cleaned = (date_label or "").strip()
        if self._draft_shift_date is not None and format_date_label(self._draft_shift_date) == cleaned:
            return self._draft_shift_date
        return parse_shift_date(cleaned, default_year=self.summary_year)

    def _add_current_shift(self, _) -> None:
        if self.latest_calc is None or self.latest_calc.worked_minutes <= 0:
            self.show_toast("実働時間が0分より大きいシフトを入力してください。")
            return

        if self.input_mode == "time":
            start_t = (self.start_field.value or "").strip()
            end_t = (self.end_field.value or "").strip()
        else:
            start_t = f"{self._parse_float(self.hours_field.value):g}h入力"
            end_t = ""

        label_text = (self.date_field.value or "").strip() or today_label()
        resolved_date = self._resolve_shift_date(label_text)
        is_holiday = bool(self.holiday_switch.value)
        active_wp = self.config.get_active_workplace()
        record = ShiftRecord.from_calculation(
            self.latest_calc,
            date_label=label_text,
            note=(self.note_field.value or "").strip(),
            start_time=start_t,
            end_time=end_t,
            hourly_wage=self.config.hourly_wage,
            workplace_id=active_wp.id,
            workplace_name=active_wp.name,
            shift_date=resolved_date.isoformat() if resolved_date is not None else "",
            is_holiday=is_holiday,
        )
        self.shifts.insert(0, record)
        if resolved_date is not None:
            if (resolved_date.year, resolved_date.month) != (self.summary_year, self.summary_month):
                self.summary_year = resolved_date.year
                self.summary_month = resolved_date.month
                self.selected_calendar_date = None
        self._save_state()
        self._refresh_summary(update_ui=False)
        self.show_toast(f"シフトを記録しました（{format_yen(record.gross_pay)}）")
        self.update()

    # ------------------------------------------------------------------
    # イベントハンドラ（電卓タブ）
    # ------------------------------------------------------------------
    def _refresh_calc_display(self, update_ui: bool = True) -> None:
        val = self.calc_engine.display
        self.calc_result_text.value = val
        self.calc_expr_text.value = self.calc_engine.expression
        if len(val) > 13:
            self.calc_result_text.size = 24
        elif len(val) > 9:
            self.calc_result_text.size = 30
        else:
            self.calc_result_text.size = 38
        if update_ui:
            self.update()

    def _on_calc_button_click(self, e) -> None:
        self.calc_engine.press(str(e.control.data))
        self._refresh_calc_display()

    def _on_calc_salary_action(self, e) -> None:
        action = str(e.control.data)
        self.calc_engine.apply_salary_action(
            action,
            hourly_wage=self.config.hourly_wage,
            transport=self.config.default_transport,
            deduction_rate=self.config.deduction_rate or 10.0,
        )
        self._refresh_calc_display()

    def _send_calc_to_shift(self, _) -> None:
        val = self._parse_float(self.calc_engine.display, 0.0)
        if val <= 0:
            self.show_toast("0より大きい時間数を電卓で入力してください。")
            return
        if val > 24:
            self.show_toast("時間数モードは24時間以下で入力してください。")
            return
        self.input_mode = "hours"
        self.mode_time_btn.bgcolor = PANEL_BG
        self.mode_hours_btn.bgcolor = ACCENT_ORANGE
        self.time_inputs_box.visible = False
        self.hours_inputs_box.visible = True
        self.hours_field.value = f"{val:g}"
        self.break_field.value = "0"
        self.tabs.selected_index = 0
        self.shift_view.visible = True
        self.calc_view.visible = False
        self.summary_view.visible = False
        self._recalculate_preview(update_ui=False)
        self.show_toast(f"{val:g}時間をかんたん給料タブへ反映しました。")
        self.update()

    def handle_keyboard_event(self, e: ft.KeyboardEvent) -> None:
        if self.tabs.selected_index != 1:
            return
        key = e.key
        key_map = {
            "Enter": "=",
            "Numpad Enter": "=",
            "Backspace": "⌫",
            "Escape": "AC",
            "Delete": "AC",
            "Numpad Add": "+",
            "Numpad Subtract": "-",
            "Numpad Multiply": "*",
            "Numpad Divide": "/",
            "Numpad Decimal": ".",
        }
        mapped = key_map.get(key)
        if mapped is None and key in ("0", "1", "2", "3", "4", "5", "6", "7", "8", "9", ".", "+", "-", "*", "/", "=", "%"):
            mapped = key
        if mapped is not None:
            self.calc_engine.press(mapped)
            self._refresh_calc_display()

    # ------------------------------------------------------------------
    # イベントハンドラ（月間まとめタブ）
    # ------------------------------------------------------------------
    def _on_deduction_changed(self, e) -> None:
        self.config.deduction_rate = round(float(e.control.value))
        self._save_state()
        self._recalculate_preview(update_ui=False)
        self._refresh_summary()

    def _delete_shift(self, shift_id: str) -> None:
        self.shifts = [s for s in self.shifts if s.id != shift_id]
        self._save_state()
        self._refresh_summary()

    def _clear_all_shifts(self, _) -> None:
        if not self.shifts:
            return
        self.shifts.clear()
        self._save_state()
        self._refresh_summary()
        self.show_toast("すべてのシフト記録を削除しました。")

    async def _copy_csv(self, _) -> None:
        month_shifts = filter_shifts_for_month(
            self.shifts,
            self.summary_year,
            self.summary_month,
            workplace_id=self.selected_summary_workplace_id,
        )
        target_shifts = month_shifts if month_shifts else self.shifts
        if not target_shifts:
            self.show_toast("コピーするシフトがありません。")
            return
        lines = ["日付,勤務先,メモ,勤務,休憩(分),時給,実働(分),基本給,割増手当,交通費,総支給額"]
        for s in target_shifts:
            span = f"{s.start_time}-{s.end_time}" if s.end_time else s.start_time
            lines.append(
                f"{s.date_label},{s.workplace_name},{s.note},{span},{s.break_minutes},"
                f"{s.hourly_wage},{s.worked_minutes},{s.base_pay},"
                f"{s.overtime_bonus + s.night_bonus + s.holiday_bonus},{s.transport_pay},{s.gross_pay}"
            )
        await ft.Clipboard().set("\n".join(lines))
        self.show_toast(f"{self.summary_year}年{self.summary_month}月のシフトをCSV形式でコピーしました。")

    def _on_summary_filter_change(self, e) -> None:
        self.selected_summary_workplace_id = str(e.control.data)
        self._refresh_summary()

    def _change_calendar_month(self, delta: int) -> None:
        self.summary_year, self.summary_month = shift_month(
            self.summary_year, self.summary_month, delta
        )
        self.selected_calendar_date = None
        self._refresh_summary()

    def _reset_calendar_to_today(self, _) -> None:
        today = date.today()
        self.summary_year = today.year
        self.summary_month = today.month
        self.selected_calendar_date = None
        self._refresh_summary()

    def _select_calendar_day(self, day_date: date) -> None:
        if day_date.year != self.summary_year or day_date.month != self.summary_month:
            self.summary_year = day_date.year
            self.summary_month = day_date.month
            self.selected_calendar_date = day_date
        elif self.selected_calendar_date == day_date:
            self.selected_calendar_date = None
        else:
            self.selected_calendar_date = day_date
        self._refresh_summary()

    def _clear_selected_day(self, _) -> None:
        self.selected_calendar_date = None
        self._refresh_summary()

    def _add_shift_from_calendar(self, _) -> None:
        today = date.today()
        if self.selected_calendar_date is not None:
            target_date = self.selected_calendar_date
        elif (self.summary_year, self.summary_month) == (today.year, today.month):
            target_date = today
        else:
            target_date = date(self.summary_year, self.summary_month, 1)
        self._draft_shift_date = target_date
        self.date_field.value = format_date_label(target_date)
        self._sync_holiday_from_date()
        self.tabs.selected_index = 0
        self.shift_view.visible = True
        self.calc_view.visible = False
        self.summary_view.visible = False
        self.update()

    def _build_calendar_cell(self, cell_date: date, daily, today: date) -> ft.Container:
        in_month = cell_date.year == self.summary_year and cell_date.month == self.summary_month
        is_selected = self.selected_calendar_date == cell_date
        is_today = cell_date == today
        weekday_sun0 = (cell_date.weekday() + 1) % 7

        if not in_month:
            day_color = ft.Colors.WHITE_24
            bg_color = "#12151D"
        else:
            if weekday_sun0 == 0:
                day_color = ft.Colors.RED_300
            elif weekday_sun0 == 6:
                day_color = ft.Colors.BLUE_300
            else:
                day_color = ft.Colors.WHITE
            if is_selected:
                bg_color = "#1D3B45"
            elif daily is not None:
                bg_color = "#1A2632"
            else:
                bg_color = PANEL_BG

        if is_selected:
            border = ft.Border.all(1.5, ACCENT_TEAL)
        elif is_today and in_month:
            border = ft.Border.all(1, ACCENT_ORANGE)
        else:
            border = ft.Border.all(1, ft.Colors.WHITE_12)

        top_controls: list[ft.Control] = [
            ft.Text(
                str(cell_date.day),
                size=11,
                weight=ft.FontWeight.BOLD if (is_selected or is_today) and in_month else ft.FontWeight.W_500,
                color=day_color,
            )
        ]
        if in_month and daily is not None and daily.shift_count > 1:
            top_controls.append(
                ft.Text(
                    f"×{daily.shift_count}",
                    size=9,
                    weight=ft.FontWeight.BOLD,
                    color=ACCENT_ORANGE,
                )
            )

        amount_control: ft.Control
        if in_month and daily is not None:
            amount_control = ft.Row(
                alignment=ft.MainAxisAlignment.END,
                controls=[
                    ft.Text(
                        f"{daily.total_gross_pay:,}",
                        size=10,
                        weight=ft.FontWeight.BOLD,
                        color=ACCENT_TEAL,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    )
                ],
            )
        else:
            amount_control = ft.Container(height=14)

        return ft.Container(
            expand=True,
            height=54,
            bgcolor=bg_color,
            border_radius=8,
            border=border,
            padding=4,
            on_click=lambda _, d=cell_date: self._select_calendar_day(d),
            content=ft.Column(
                spacing=2,
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                controls=[
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=top_controls,
                    ),
                    amount_control,
                ],
            ),
        )

    def _refresh_summary(self, update_ui: bool = True) -> None:
        today = date.today()
        self.calendar_month_label.value = f"{self.summary_year}年{self.summary_month}月"
        self.calendar_today_btn.visible = (
            self.summary_year != today.year or self.summary_month != today.month
        )

        # 勤務先フィルタ選択肢を先に確定し、対象月のシフトを絞り込む
        month_all_shifts = filter_shifts_for_month(
            self.shifts,
            self.summary_year,
            self.summary_month,
            workplace_id="all",
        )
        wp_summaries = summarize_by_workplace(month_all_shifts)

        filter_options: list[tuple[str, str]] = [("all", "すべて")]
        seen_ids: set[str] = {"all"}
        for wp in self.config.workplaces:
            if wp.id not in seen_ids:
                filter_options.append((wp.id, wp.name))
                seen_ids.add(wp.id)
        for ws in wp_summaries:
            if ws.workplace_id not in seen_ids:
                filter_options.append((ws.workplace_id, ws.workplace_name))
                seen_ids.add(ws.workplace_id)
        if self.selected_summary_workplace_id not in seen_ids:
            self.selected_summary_workplace_id = "all"

        self.summary_filter_row.visible = len(filter_options) > 2
        self.summary_filter_row.controls = [
            make_chip(
                label,
                self._on_summary_filter_change,
                data=wp_id,
                active=(self.selected_summary_workplace_id == wp_id),
            )
            for wp_id, label in filter_options
        ]

        month_filtered_shifts = filter_shifts_for_month(
            self.shifts,
            self.summary_year,
            self.summary_month,
            workplace_id=self.selected_summary_workplace_id,
        )

        # カレンダーグリッド構築
        weeks, daily_map = build_month_calendar(
            month_filtered_shifts, self.summary_year, self.summary_month
        )
        self.calendar_grid_column.controls = [
            ft.Row(
                spacing=4,
                controls=[
                    self._build_calendar_cell(
                        cell_date,
                        daily_map.get(cell_date.day)
                        if cell_date.year == self.summary_year and cell_date.month == self.summary_month
                        else None,
                        today,
                    )
                    for cell_date in week
                ],
            )
            for week in weeks
        ]

        summary = summarize_shifts(
            month_filtered_shifts, deduction_rate=self.config.deduction_rate
        )
        self.tab_summary_tab.label = f"月間まとめ ({len(month_all_shifts)})"
        self.sum_gross_text.value = format_yen(summary.total_gross_pay)
        self.sum_deduction_text.value = (
            f"-{format_yen(summary.estimated_deduction)}"
            if summary.estimated_deduction > 0
            else "¥0"
        )
        self.sum_net_text.value = format_yen(summary.estimated_net_pay)
        self.sum_days_text.value = f"{len(daily_map)}日"
        self.sum_hours_text.value = format_minutes_hm(summary.total_worked_minutes)
        self.sum_bonus_text.value = format_yen(summary.total_bonus_pay)
        self.sum_transport_text.value = format_yen(summary.total_transport_pay)
        self.deduction_label.value = f"控除目安率: {self.config.deduction_rate:.0f}%"

        # 年収103万円の壁（月平均約85,833円）に対する進捗目安
        monthly_103_limit = 85833
        ratio = min(summary.total_gross_pay / monthly_103_limit, 1.0)
        self.wall_progress.value = ratio
        self.wall_progress.color = (
            ft.Colors.RED_400
            if summary.total_gross_pay >= monthly_103_limit
            else ACCENT_TEAL
        )
        self.wall_label_text.value = (
            f"月8.58万円(年収103万円ペース)目安: {ratio * 100:.0f}% "
            f"({format_yen(summary.total_gross_pay)} / ¥85,833)"
        )

        self.workplace_summary_column.controls.clear()
        self.workplace_summary_card.visible = bool(wp_summaries)
        for ws in wp_summaries:
            detail_parts = [
                f"{ws.shift_count}件",
                format_minutes_hm(ws.total_worked_minutes),
            ]
            if ws.total_transport_pay > 0:
                detail_parts.append(f"交通費{format_yen(ws.total_transport_pay)}")
            self.workplace_summary_column.controls.append(
                ft.Container(
                    bgcolor=PANEL_BG,
                    border_radius=10,
                    padding=ft.Padding.symmetric(horizontal=10, vertical=8),
                    content=ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        controls=[
                            ft.Column(
                                spacing=1,
                                expand=True,
                                controls=[
                                    ft.Text(
                                        ws.workplace_name,
                                        size=13,
                                        weight=ft.FontWeight.W_600,
                                        color=ft.Colors.WHITE,
                                    ),
                                    ft.Text(
                                        " / ".join(detail_parts),
                                        size=11,
                                        color=TEXT_MUTED,
                                    ),
                                ],
                            ),
                            ft.Text(
                                format_yen(ws.total_gross_pay),
                                size=14,
                                weight=ft.FontWeight.BOLD,
                                color=ACCENT_TEAL,
                            ),
                        ],
                    ),
                )
            )

        selected_day = self.selected_calendar_date
        if (
            selected_day is not None
            and selected_day.year == self.summary_year
            and selected_day.month == self.summary_month
        ):
            day_summary = daily_map.get(selected_day.day)
            list_shifts = day_summary.shifts if day_summary is not None else []
            self.shift_list_header_text.value = (
                f"{selected_day.month}月{selected_day.day}日 "
                f"({WEEKDAYS_JA[selected_day.weekday()]}) のシフト ({len(list_shifts)}件)"
            )
            self.clear_day_filter_btn.visible = True
        else:
            list_shifts = month_filtered_shifts
            self.shift_list_header_text.value = (
                f"{self.summary_year}年{self.summary_month}月のシフト一覧 ({len(list_shifts)}件)"
            )
            self.clear_day_filter_btn.visible = False

        self.shift_list_column.controls.clear()
        if not list_shifts:
            if not self.shifts:
                empty_msg = "まだシフトが記録されていません。「かんたん給料」タブから追加できます。"
            elif selected_day is not None and (selected_day.year, selected_day.month) == (
                self.summary_year,
                self.summary_month,
            ):
                empty_msg = "この日のシフト記録はありません。右上の「+」から追加できます。"
            else:
                empty_msg = f"{self.summary_year}年{self.summary_month}月のシフト記録はありません。"
            self.shift_list_column.controls.append(
                ft.Container(
                    bgcolor=PANEL_BG,
                    border_radius=12,
                    padding=16,
                    content=ft.Text(
                        empty_msg,
                        size=13,
                        color=TEXT_MUTED,
                    ),
                )
            )
        else:
            for s in list_shifts:
                time_info = f"{s.start_time}〜{s.end_time}" if s.end_time else s.start_time
                sub_parts = [
                    time_info,
                    format_minutes_hm(s.worked_minutes),
                    f"時給{format_yen(s.hourly_wage)}",
                ]
                bonus_total = s.overtime_bonus + s.night_bonus + s.holiday_bonus
                if bonus_total > 0:
                    sub_parts.append(f"割増+{format_yen(bonus_total)}")
                if s.transport_pay > 0:
                    sub_parts.append(f"交通費{format_yen(s.transport_pay)}")

                wp_prefix = f"[{s.workplace_name}] " if s.workplace_name else ""
                base_title = s.date_label if not s.note else f"{s.date_label}・{s.note}"
                title = f"{wp_prefix}{base_title}"
                self.shift_list_column.controls.append(
                    ft.Container(
                        bgcolor=PANEL_BG,
                        border_radius=12,
                        padding=ft.Padding.symmetric(horizontal=12, vertical=10),
                        content=ft.Row(
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Column(
                                    spacing=2,
                                    expand=True,
                                    controls=[
                                        ft.Text(
                                            title,
                                            size=13,
                                            weight=ft.FontWeight.W_600,
                                            color=ft.Colors.WHITE,
                                        ),
                                        ft.Text(
                                            " / ".join(sub_parts),
                                            size=11,
                                            color=TEXT_MUTED,
                                        ),
                                    ],
                                ),
                                ft.Row(
                                    spacing=4,
                                    controls=[
                                        ft.Text(
                                            format_yen(s.gross_pay),
                                            size=15,
                                            weight=ft.FontWeight.BOLD,
                                            color=ACCENT_TEAL,
                                        ),
                                        ft.IconButton(
                                            icon=ft.Icons.DELETE_OUTLINE_ROUNDED,
                                            icon_color=ft.Colors.RED_300,
                                            icon_size=20,
                                            tooltip="削除",
                                            on_click=lambda _, sid=s.id: self._delete_shift(sid),
                                        ),
                                    ],
                                ),
                            ],
                        ),
                    )
                )

        if update_ui:
            self.update()


def main(page: ft.Page) -> None:
    page.title = "給料かんたん電卓 - kklab-app3"
    page.theme_mode = ft.ThemeMode.DARK
    page.bgcolor = "#090B10"
    page.horizontal_alignment = ft.CrossAxisAlignment.CENTER
    page.scroll = ft.ScrollMode.ADAPTIVE
    page.padding = 16

    app = SalaryCalculatorApp(page)
    page.on_keyboard_event = app.handle_keyboard_event
    page.add(ft.SafeArea(content=app))
    if app.uses_web_storage:
        page.run_task(app.load_from_web_storage)


if __name__ == "__main__":
    ft.run(main)
