from datetime import date

import pytest

from salary_logic import (
    CalculatorEngine,
    SalaryConfig,
    ShiftRecord,
    ShiftStore,
    build_month_calendar,
    calculate_shift_from_hours,
    calculate_shift_from_times,
    deserialize_app_state,
    filter_shifts_for_month,
    format_date_label,
    format_minutes_hm,
    format_yen,
    is_holiday_or_weekend,
    is_japanese_holiday,
    is_weekend,
    parse_shift_date,
    serialize_app_state,
    shift_month,
    summarize_by_workplace,
    summarize_shifts,
)


def test_regular_shift_from_times():
    cfg = SalaryConfig(hourly_wage=1200, default_transport=500)
    res = calculate_shift_from_times("09:00", "18:00", break_minutes=60, config=cfg)

    assert res.total_span_minutes == 540
    assert res.worked_minutes == 480
    assert res.overtime_minutes == 0
    assert res.night_minutes == 0
    assert res.base_pay == 9600
    assert res.overtime_bonus == 0
    assert res.night_bonus == 0
    assert res.transport_pay == 500
    assert res.gross_pay == 10100


def test_overtime_and_night_shift_crossover():
    # 14:00 - 24:00 (10h span), 60m break -> 9h worked (540m)
    # Day part: 14:00-22:00 (8h) minus 60m break = 7h day worked
    # Night part: 22:00-24:00 (2h = 120m night worked)
    # Last 1h (60m) is overtime AND falls inside 22:00-24:00
    cfg = SalaryConfig(hourly_wage=1200, default_transport=0)
    res = calculate_shift_from_times("14:00", "00:00", break_minutes=60, config=cfg)

    assert res.worked_minutes == 540
    assert res.overtime_minutes == 60
    assert res.night_minutes == 120
    assert res.night_overtime_minutes == 60
    assert res.base_pay == 10800  # 9h * 1200
    assert res.overtime_bonus == 300  # 1h * 1200 * 0.25
    assert res.night_bonus == 600  # 2h * 1200 * 0.25
    assert res.gross_pay == 11700


def test_overnight_shift_after_midnight():
    # 22:00 - 05:00 (7h span), 60m break -> 6h night worked
    cfg = SalaryConfig(hourly_wage=1000, default_transport=400)
    res = calculate_shift_from_times("22:00", "05:00", break_minutes=60, config=cfg)

    assert res.worked_minutes == 360
    assert res.night_minutes == 360
    assert res.overtime_minutes == 0
    assert res.base_pay == 6000
    assert res.night_bonus == 1500
    assert res.gross_pay == 7900


def test_invalid_shift_inputs_raise():
    with pytest.raises(ValueError):
        calculate_shift_from_times("09:00", "10:00", break_minutes=90)
    with pytest.raises(ValueError):
        calculate_shift_from_times("99:00", "10:00")


def test_calculate_shift_from_hours_with_deduction():
    cfg = SalaryConfig(hourly_wage=1500, default_transport=600, deduction_rate=10.0)
    res = calculate_shift_from_hours(
        9.5, break_minutes=30, night_hours=1.0, config=cfg
    )
    # 9.5h - 0.5h = 9.0h worked -> 1.0h overtime, 1.0h night
    assert res.worked_minutes == 540
    assert res.overtime_minutes == 60
    assert res.night_minutes == 60
    assert res.base_pay == 13500
    assert res.overtime_bonus == 375
    assert res.night_bonus == 375
    assert res.transport_pay == 600
    assert res.gross_pay == 14850
    # 10% of taxable (13500 + 375 + 375 = 14250) = 1425
    assert res.estimated_deduction == 1425
    assert res.net_pay == 14850 - 1425


def test_monthly_summary_and_store_roundtrip(tmp_path):
    cfg = SalaryConfig(hourly_wage=1300, default_transport=500, deduction_rate=5.0)
    c1 = calculate_shift_from_times("09:00", "17:00", break_minutes=45, config=cfg)
    c2 = calculate_shift_from_times("17:00", "23:00", break_minutes=0, config=cfg)

    r1 = ShiftRecord.from_calculation(
        c1,
        date_label="12/01 (火)",
        note="早番",
        start_time="09:00",
        end_time="17:00",
        hourly_wage=cfg.hourly_wage,
    )
    r2 = ShiftRecord.from_calculation(
        c2,
        date_label="12/02 (水)",
        note="遅番",
        start_time="17:00",
        end_time="23:00",
        hourly_wage=cfg.hourly_wage,
    )

    store = ShiftStore(tmp_path / "shifts.json")
    store.save(cfg, [r1, r2])
    loaded_cfg, loaded_records = store.load()

    assert loaded_cfg.hourly_wage == 1300
    assert len(loaded_records) == 2

    summary = summarize_shifts(loaded_records, deduction_rate=loaded_cfg.deduction_rate)
    assert summary.shift_count == 2
    assert summary.total_worked_minutes == c1.worked_minutes + c2.worked_minutes
    assert summary.total_gross_pay == r1.gross_pay + r2.gross_pay
    assert summary.estimated_net_pay == summary.total_gross_pay - summary.estimated_deduction


def test_calculator_engine_fixes_and_salary_actions():
    calc = CalculatorEngine()
    # Prevent multiple decimals and floating point artifacts
    for ch in ["0", ".", ".", "1", "+", "0", ".", "2", "="]:
        calc.press(ch)
    assert calc.display == "0.3"

    # Repeat equals
    assert calc.press("=") == "0.5"

    # Backspace and sign toggle
    calc.press("AC")
    for ch in ["1", "2", "3", "⌫"]:
        calc.press(ch)
    assert calc.display == "12"
    assert calc.press("+/-") == "-12"

    # Zero division and recovery
    calc.press("/")
    calc.press("0")
    assert calc.press("=") == "Error"
    assert calc.press("5") == "5"

    # Salary quick actions: 6.5h * ¥1200 + ¥500 transport
    calc.press("AC")
    for ch in ["6", ".", "5"]:
        calc.press(ch)
    assert calc.apply_salary_action("mul_wage", hourly_wage=1200) == "7800"
    assert calc.apply_salary_action("add_transport", transport=500) == "8300"
    assert calc.apply_salary_action("overtime") == "10375"
    assert calc.apply_salary_action("net_pay", deduction_rate=10.0) == "9338"


def test_formatters():
    assert format_minutes_hm(90) == "1時間30分"
    assert format_minutes_hm(120) == "2時間"
    assert format_minutes_hm(45) == "45分"
    assert format_yen(12345) == "¥12,345"
    assert format_yen(-500) == "-¥500"


def test_app_state_serialization_roundtrip_and_invalid_json():
    cfg = SalaryConfig(hourly_wage=1450, default_transport=620, deduction_rate=10.0)
    calc = calculate_shift_from_times("09:00", "17:00", break_minutes=45, config=cfg)
    record = ShiftRecord.from_calculation(
        calc,
        date_label="12/03 (木)",
        note="テスト",
        start_time="09:00",
        end_time="17:00",
        hourly_wage=cfg.hourly_wage,
    )

    raw = serialize_app_state(cfg, [record])
    loaded_cfg, loaded_shifts = deserialize_app_state(raw)
    assert loaded_cfg.hourly_wage == 1450
    assert loaded_cfg.default_transport == 620
    assert loaded_cfg.deduction_rate == 10.0
    assert len(loaded_shifts) == 1
    assert loaded_shifts[0].note == "テスト"

    fallback_cfg, fallback_shifts = deserialize_app_state("{invalid json")
    assert fallback_cfg == SalaryConfig()
    assert fallback_shifts == []


def test_workplace_add_update_select_and_remove():
    cfg = SalaryConfig(hourly_wage=1200, default_transport=500)
    assert len(cfg.workplaces) == 1

    cafe = cfg.add_workplace("カフェ", 1500, 300, night_rate_bonus=0.30, holiday_hourly_bonus=200)
    assert cfg.active_workplace_id == cafe.id
    assert cfg.get_active_workplace().name == "カフェ"
    assert cfg.hourly_wage == 1500
    assert cfg.default_transport == 300
    assert cfg.get_active_workplace().night_rate_bonus == 0.30
    assert cfg.get_active_workplace().holiday_hourly_bonus == 200
    assert cfg.night_rate_bonus == 0.30
    assert cfg.holiday_hourly_bonus == 200

    cfg.update_workplace(cafe.id, name="カフェ駅前", hourly_wage=1600, default_transport=400, night_rate_bonus=0.25, holiday_hourly_bonus=350)
    updated = cfg.get_active_workplace()
    assert updated.name == "カフェ駅前"
    assert updated.hourly_wage == 1600
    assert updated.default_transport == 400
    assert updated.night_rate_bonus == 0.25
    assert updated.holiday_hourly_bonus == 350
    assert cfg.hourly_wage == 1600
    assert cfg.default_transport == 400

    main_wp = cfg.workplaces[0]
    cfg.set_active_workplace(main_wp.id)
    assert cfg.get_active_workplace().id == main_wp.id
    assert cfg.hourly_wage == main_wp.hourly_wage

    cfg.remove_workplace(cafe.id)
    assert len(cfg.workplaces) == 1
    with pytest.raises(ValueError):
        cfg.remove_workplace(main_wp.id)


def test_workplaces_persist_and_summarize_by_workplace():
    cfg = SalaryConfig(hourly_wage=1200, default_transport=500)
    cafe = cfg.add_workplace("カフェ", 1500, 300)
    main_wp = cfg.workplaces[0]

    calc = calculate_shift_from_times("09:00", "17:00", break_minutes=60, config=cfg)
    cafe_shift = ShiftRecord.from_calculation(
        calc,
        date_label="12/01 (火)",
        note="",
        start_time="09:00",
        end_time="17:00",
        hourly_wage=cfg.hourly_wage,
        workplace_id=cafe.id,
        workplace_name=cafe.name,
    )
    calc_main = calculate_shift_from_times(
        "10:00", "15:00", break_minutes=0, hourly_wage=main_wp.hourly_wage, config=cfg
    )
    main_shift = ShiftRecord.from_calculation(
        calc_main,
        date_label="12/02 (水)",
        note="",
        start_time="10:00",
        end_time="15:00",
        hourly_wage=main_wp.hourly_wage,
        workplace_id=main_wp.id,
        workplace_name=main_wp.name,
    )

    loaded_cfg, loaded_shifts = deserialize_app_state(
        serialize_app_state(cfg, [cafe_shift, main_shift])
    )
    assert len(loaded_cfg.workplaces) == 2
    assert loaded_cfg.active_workplace_id == cafe.id
    assert loaded_cfg.get_active_workplace().name == "カフェ"

    summaries = summarize_by_workplace(loaded_shifts)
    by_name = {s.workplace_name: s for s in summaries}
    assert by_name["カフェ"].shift_count == 1
    assert by_name["カフェ"].total_gross_pay == cafe_shift.gross_pay
    assert by_name[main_wp.name].shift_count == 1
    assert by_name[main_wp.name].total_gross_pay == main_shift.gross_pay


def test_parse_shift_date_and_month_helpers():
    assert parse_shift_date("12/10 (木)", "2026-12-10") == date(2026, 12, 10)
    assert parse_shift_date("2025/03/05 (水)") == date(2025, 3, 5)
    assert parse_shift_date("04/15 (火)", default_year=2026) == date(2026, 4, 15)
    assert parse_shift_date("invalid") is None
    assert format_date_label(date(2026, 12, 10)) == "12/10 (木)"
    assert shift_month(2026, 12, 1) == (2027, 1)
    assert shift_month(2026, 1, -1) == (2025, 12)


def test_build_month_calendar_and_filter():
    cfg = SalaryConfig(hourly_wage=1000, default_transport=0)
    c1 = calculate_shift_from_times("09:00", "13:00", break_minutes=0, config=cfg)  # 4000
    c2 = calculate_shift_from_times("14:00", "17:00", break_minutes=0, config=cfg)  # 3000

    s1 = ShiftRecord.from_calculation(
        c1,
        date_label="12/10 (木)",
        note="午前",
        start_time="09:00",
        end_time="13:00",
        hourly_wage=1000,
        workplace_id="wp1",
        workplace_name="A",
        shift_date="2026-12-10",
    )
    s2 = ShiftRecord.from_calculation(
        c2,
        date_label="12/10 (木)",
        note="午後",
        start_time="14:00",
        end_time="17:00",
        hourly_wage=1000,
        workplace_id="wp2",
        workplace_name="B",
        shift_date="2026-12-10",
    )
    s_nov = ShiftRecord.from_calculation(
        c1,
        date_label="11/25 (水)",
        note="先月",
        start_time="09:00",
        end_time="13:00",
        hourly_wage=1000,
        workplace_id="wp1",
        workplace_name="A",
        shift_date="2026-11-25",
    )

    dec_all = filter_shifts_for_month([s1, s2, s_nov], 2026, 12)
    assert len(dec_all) == 2
    dec_wp1 = filter_shifts_for_month([s1, s2, s_nov], 2026, 12, workplace_id="wp1")
    assert len(dec_wp1) == 1

    weeks, daily_map = build_month_calendar(dec_all, 2026, 12)
    assert all(len(w) == 7 for w in weeks)
    assert weeks[0][0].weekday() == 6  # Sunday start
    assert 10 in daily_map
    assert daily_map[10].shift_count == 2
    assert daily_map[10].total_gross_pay == 7000
    assert 25 not in daily_map


def test_holiday_bonus_from_times_and_hours():
    cfg = SalaryConfig(hourly_wage=1000, default_transport=0, holiday_hourly_bonus=250)

    # 2026-12-06 is Sunday -> auto holiday
    res = calculate_shift_from_times(
        "09:00", "17:00", break_minutes=60, config=cfg, shift_date=date(2026, 12, 6)
    )
    assert res.worked_minutes == 420
    assert res.base_pay == 7000
    assert res.holiday_bonus == 1750  # 7h * 250
    assert res.gross_pay == 8750

    res_hours = calculate_shift_from_hours(8.0, config=cfg, is_holiday=True)
    assert res_hours.base_pay == 8000
    assert res_hours.holiday_bonus == 2000
    assert res_hours.gross_pay == 10000

    assert calculate_shift_from_hours(8.0, config=cfg).holiday_bonus == 0


def test_summary_includes_holiday_bonus():
    cfg = SalaryConfig(hourly_wage=1000, default_transport=0, holiday_hourly_bonus=250)
    calc = calculate_shift_from_times(
        "09:00", "17:00", break_minutes=0, config=cfg, shift_date=date(2026, 12, 6)
    )
    record = ShiftRecord.from_calculation(
        calc,
        date_label="12/06 (土)",
        note="",
        start_time="09:00",
        end_time="17:00",
        hourly_wage=1000,
        shift_date="2026-12-06",
        is_holiday=True,
    )

    assert record.holiday_bonus == 2000
    assert record.is_holiday is True

    summary = summarize_shifts([record])
    assert summary.total_bonus_pay == 2000
    assert summary.total_gross_pay == 10000


def test_holiday_state_serialization_roundtrip():
    cfg = SalaryConfig(holiday_hourly_bonus=350)
    calc = calculate_shift_from_hours(
        6.0, hourly_wage=1200, transport_pay=0, config=cfg, is_holiday=True
    )
    record = ShiftRecord.from_calculation(
        calc,
        date_label="12/07 (日)",
        note="休日",
        start_time="6h入力",
        end_time="",
        hourly_wage=1200,
        shift_date="2026-12-07",
        is_holiday=True,
    )

    loaded_cfg, loaded = deserialize_app_state(serialize_app_state(cfg, [record]))
    assert loaded_cfg.holiday_hourly_bonus == 350
    assert loaded[0].holiday_bonus == calc.holiday_bonus == 2100  # 6h * 350
    assert loaded[0].is_holiday is True


def test_is_weekend_helper():
    assert is_weekend(date(2026, 12, 5)) is True
    assert is_weekend(date(2026, 12, 6)) is True
    assert is_weekend(date(2026, 12, 10)) is False


def test_japanese_holiday_detection_including_substitute():
    # 2026 dates
    assert is_japanese_holiday(date(2026, 1, 1)) is True   # 元日
    assert is_japanese_holiday(date(2026, 2, 23)) is True  # 天皇誕生日
    assert is_japanese_holiday(date(2026, 5, 6)) is True   # 振替休日(憲法記念日 5/3 Sun -> 5/6)
    assert is_japanese_holiday(date(2026, 12, 10)) is False # 平日
    assert is_holiday_or_weekend(date(2026, 5, 6)) is True
    # weekend but also weekend flag
    assert is_holiday_or_weekend(date(2026, 12, 6)) is True


def test_holiday_night_overlap_and_no_double_count():
    # 2026-11-23 勤労感謝の日(月・祝) 22:00-翌05:00, break 60
    # 全時間帯が深夜のため休憩60分は先頭(22:00-22:59)から差し引かれる
    # 実働: 23:00-23:59(60分・祝日かつ深夜) + 00:00-04:59(300分・翌日平日かつ深夜)
    cfg = SalaryConfig(hourly_wage=1000, default_transport=0, holiday_hourly_bonus=200, night_rate_bonus=0.25)
    res = calculate_shift_from_times("22:00", "05:00", break_minutes=60, config=cfg, shift_date=date(2026, 11, 23))

    assert res.worked_minutes == 360
    assert res.night_minutes == 360
    assert res.holiday_bonus == 200  # 祝日側の実働60分 * 200/60（休憩分は除外）
    assert res.night_bonus == 1500   # 360分 * 1000/60 * 0.25
    # 深夜と土日祝は重複適用(それぞれ加算)されるが、土日祝加給自体は二重計上されない
    assert res.base_pay == 6000
    assert res.gross_pay == 6000 + 1500 + 200


def test_cross_day_holiday_boundary_and_break_not_paid():
    # 2026-11-22(日) 20:00 -> 2026-11-23(月祝) 01:00, break 60 in day part (20:00-22:00)
    # timeline 20:00-01:00 = 300min. day indices 20:00-21:59(120), night 22:00-00:59(180)
    # break 60 from day => worked: 60min (20:xx/21:xx) on Sunday + 180min night spanning Sun/Mon holiday boundary
    # worked detail: 21:00-22:00 (60, Sun, day), 22:00-00:00 (120, Sun, night), 00:00-01:00 (60, Mon holiday, night)
    cfg = SalaryConfig(hourly_wage=1200, default_transport=0, holiday_hourly_bonus=100, night_rate_bonus=0.25)
    res = calculate_shift_from_times("20:00", "01:00", break_minutes=60, config=cfg, shift_date=date(2026, 11, 22))

    assert res.total_span_minutes == 300
    assert res.break_minutes == 60
    assert res.worked_minutes == 240
    assert res.night_minutes == 180
    # holiday minutes: 60 (Sun 21:00-22:00) + 120 (Sun 22:00-00:00) + 60 (Mon holiday 00:00-01:00) = 240
    assert res.holiday_bonus == 400  # 240min * 100/60
    assert res.night_bonus == 900    # 180min * 1200/60 * 0.25
    assert res.base_pay == 4800      # 240min * 1200/60
    assert res.gross_pay == 4800 + 900 + 400
