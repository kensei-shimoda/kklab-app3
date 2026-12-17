from __future__ import annotations

import calendar
import json
import math
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Literal

RoundingMode = Literal["floor", "round", "ceil"]
DEFAULT_WORKPLACE_ID = "default"
DEFAULT_WORKPLACE_NAME = "メインバイト"
WEEKDAYS_JA = ["月", "火", "水", "木", "金", "土", "日"]


@dataclass
class Workplace:
    """掛け持ち対応のための勤務先設定。"""

    id: str
    name: str
    hourly_wage: int = 1200
    default_transport: int = 500
    night_rate_bonus: float = 0.25
    holiday_hourly_bonus: int = 0


@dataclass
class SalaryConfig:
    """給与計算の共通設定。"""

    hourly_wage: int = 1200
    overtime_threshold_minutes: int = 480  # 8時間
    overtime_rate: float = 1.25
    night_rate_bonus: float = 0.25  # 22:00〜05:00 に追加される割増率
    night_start_hour: int = 22
    night_end_hour: int = 5
    holiday_rate_bonus: float = 0.0  # 旧設定(後方互換: %)
    holiday_hourly_bonus: int = 0  # 土日祝の時給加給額(円/時)
    default_transport: int = 500
    deduction_rate: float = 0.0  # 控除率(%) 0〜50
    rounding_mode: RoundingMode = "floor"
    workplaces: list[Workplace] = field(default_factory=list)
    active_workplace_id: str = DEFAULT_WORKPLACE_ID

    def __post_init__(self) -> None:
        self.hourly_wage = max(0, int(self.hourly_wage))
        self.default_transport = max(0, int(self.default_transport))
        self.night_rate_bonus = max(0.0, float(self.night_rate_bonus))
        self.holiday_hourly_bonus = max(0, int(getattr(self, "holiday_hourly_bonus", 0) or 0))
        if not self.workplaces:
            self.workplaces = [
                Workplace(
                    id=DEFAULT_WORKPLACE_ID,
                    name=DEFAULT_WORKPLACE_NAME,
                    hourly_wage=self.hourly_wage,
                    default_transport=self.default_transport,
                    night_rate_bonus=self.night_rate_bonus,
                    holiday_hourly_bonus=self.holiday_hourly_bonus,
                )
            ]
            self.active_workplace_id = DEFAULT_WORKPLACE_ID
        else:
            active = self._find_workplace(self.active_workplace_id) or self.workplaces[0]
            self.active_workplace_id = active.id
            self.hourly_wage = max(0, int(active.hourly_wage))
            self.default_transport = max(0, int(active.default_transport))
            self.night_rate_bonus = max(0.0, float(getattr(active, "night_rate_bonus", self.night_rate_bonus)))
            self.holiday_hourly_bonus = max(0, int(getattr(active, "holiday_hourly_bonus", self.holiday_hourly_bonus) or 0))

    def _find_workplace(self, workplace_id: str) -> Workplace | None:
        for wp in self.workplaces:
            if wp.id == workplace_id:
                return wp
        return None

    def get_active_workplace(self) -> Workplace:
        wp = self._find_workplace(self.active_workplace_id)
        if wp is not None:
            return wp
        return self.workplaces[0]

    def set_active_workplace(self, workplace_id: str) -> Workplace:
        wp = self._find_workplace(workplace_id)
        if wp is None:
            raise ValueError(f"勤務先が見つかりません: {workplace_id}")
        self.active_workplace_id = wp.id
        self.hourly_wage = wp.hourly_wage
        self.default_transport = wp.default_transport
        self.night_rate_bonus = max(0.0, float(getattr(wp, "night_rate_bonus", 0.0)))
        self.holiday_hourly_bonus = max(0, int(getattr(wp, "holiday_hourly_bonus", 0) or 0))
        return wp

    def add_workplace(
        self,
        name: str,
        hourly_wage: int,
        default_transport: int = 0,
        night_rate_bonus: float = 0.25,
        holiday_hourly_bonus: int = 0,
    ) -> Workplace:
        cleaned_name = name.strip()
        if not cleaned_name:
            raise ValueError("勤務先名を入力してください。")
        wage = max(0, int(hourly_wage))
        transport = max(0, int(default_transport))
        wp = Workplace(
            id=uuid.uuid4().hex[:8],
            name=cleaned_name,
            hourly_wage=wage,
            default_transport=transport,
            night_rate_bonus=max(0.0, float(night_rate_bonus)),
            holiday_hourly_bonus=max(0, int(holiday_hourly_bonus)),
        )
        self.workplaces.append(wp)
        self.set_active_workplace(wp.id)
        return wp

    def update_workplace(
        self,
        workplace_id: str,
        *,
        name: str | None = None,
        hourly_wage: int | None = None,
        default_transport: int | None = None,
        night_rate_bonus: float | None = None,
        holiday_hourly_bonus: int | None = None,
    ) -> Workplace:
        wp = self._find_workplace(workplace_id)
        if wp is None:
            raise ValueError(f"勤務先が見つかりません: {workplace_id}")
        if name is not None:
            cleaned_name = name.strip()
            if not cleaned_name:
                raise ValueError("勤務先名を入力してください。")
            wp.name = cleaned_name
        if hourly_wage is not None:
            wp.hourly_wage = max(0, int(hourly_wage))
        if default_transport is not None:
            wp.default_transport = max(0, int(default_transport))
        if night_rate_bonus is not None:
            wp.night_rate_bonus = max(0.0, float(night_rate_bonus))
        if holiday_hourly_bonus is not None:
            wp.holiday_hourly_bonus = max(0, int(holiday_hourly_bonus))
        if wp.id == self.active_workplace_id:
            self.hourly_wage = wp.hourly_wage
            self.default_transport = wp.default_transport
            self.night_rate_bonus = max(0.0, float(getattr(wp, "night_rate_bonus", 0.0)))
            self.holiday_hourly_bonus = max(0, int(getattr(wp, "holiday_hourly_bonus", 0) or 0))
        return wp

    def remove_workplace(self, workplace_id: str) -> Workplace:
        if len(self.workplaces) <= 1:
            raise ValueError("最後の勤務先は削除できません。")
        remaining = [wp for wp in self.workplaces if wp.id != workplace_id]
        if len(remaining) == len(self.workplaces):
            raise ValueError(f"勤務先が見つかりません: {workplace_id}")
        self.workplaces = remaining
        if self.active_workplace_id == workplace_id:
            return self.set_active_workplace(self.workplaces[0].id)
        return self.get_active_workplace()


@dataclass
class ShiftCalculation:
    """1回分のシフト給与計算結果。"""

    total_span_minutes: int
    break_minutes: int
    worked_minutes: int
    regular_minutes: int
    overtime_minutes: int
    night_minutes: int
    night_overtime_minutes: int
    base_pay: int
    overtime_bonus: int
    night_bonus: int
    holiday_bonus: int
    transport_pay: int
    gross_pay: int
    estimated_deduction: int
    net_pay: int


@dataclass
class ShiftRecord:
    """保存用のシフト記録。"""

    id: str
    date_label: str
    note: str
    start_time: str
    end_time: str
    break_minutes: int
    hourly_wage: int
    worked_minutes: int
    overtime_minutes: int
    night_minutes: int
    base_pay: int
    overtime_bonus: int
    night_bonus: int
    transport_pay: int
    gross_pay: int
    workplace_id: str = DEFAULT_WORKPLACE_ID
    workplace_name: str = DEFAULT_WORKPLACE_NAME
    shift_date: str = ""
    holiday_bonus: int = 0
    is_holiday: bool = False

    @classmethod
    def from_calculation(
        cls,
        calc: ShiftCalculation,
        *,
        date_label: str,
        note: str,
        start_time: str,
        end_time: str,
        hourly_wage: int,
        workplace_id: str = DEFAULT_WORKPLACE_ID,
        workplace_name: str = DEFAULT_WORKPLACE_NAME,
        shift_date: str = "",
        is_holiday: bool = False,
    ) -> ShiftRecord:
        resolved_date = shift_date.strip()
        if not resolved_date:
            parsed = parse_shift_date(date_label)
            if parsed is not None:
                resolved_date = parsed.isoformat()
        return cls(
            id=uuid.uuid4().hex[:8],
            date_label=date_label,
            note=note,
            start_time=start_time,
            end_time=end_time,
            break_minutes=calc.break_minutes,
            hourly_wage=hourly_wage,
            worked_minutes=calc.worked_minutes,
            overtime_minutes=calc.overtime_minutes,
            night_minutes=calc.night_minutes,
            base_pay=calc.base_pay,
            overtime_bonus=calc.overtime_bonus,
            night_bonus=calc.night_bonus,
            transport_pay=calc.transport_pay,
            gross_pay=calc.gross_pay,
            workplace_id=workplace_id or DEFAULT_WORKPLACE_ID,
            workplace_name=workplace_name or DEFAULT_WORKPLACE_NAME,
            shift_date=resolved_date,
            holiday_bonus=calc.holiday_bonus,
            is_holiday=is_holiday,
        )


@dataclass
class MonthlySummary:
    """月間シフト集計結果。"""

    shift_count: int
    total_worked_minutes: int
    total_overtime_minutes: int
    total_night_minutes: int
    total_base_pay: int
    total_bonus_pay: int
    total_transport_pay: int
    total_gross_pay: int
    estimated_deduction: int
    estimated_net_pay: int


@dataclass
class WorkplaceSummary:
    """勤務先別の月間集計結果。"""

    workplace_id: str
    workplace_name: str
    shift_count: int
    total_worked_minutes: int
    total_overtime_minutes: int
    total_night_minutes: int
    total_base_pay: int
    total_bonus_pay: int
    total_transport_pay: int
    total_gross_pay: int


@dataclass
class DailyCalendarSummary:
    """カレンダー1日分のシフト集計。"""

    day: int
    shift_count: int
    total_gross_pay: int
    total_worked_minutes: int
    shifts: list[ShiftRecord]


def format_date_label(target_date: date) -> str:
    """date を 'MM/DD (曜)' 形式へ整形する。"""
    return f"{target_date.month:02d}/{target_date.day:02d} ({WEEKDAYS_JA[target_date.weekday()]})"


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """month の第n weekday(0=Mon) を返す。"""
    first = date(year, month, 1)
    delta = (weekday - first.weekday()) % 7
    return date(year, month, 1 + delta + 7 * (n - 1))


def _vernal_equinox_day(year: int) -> int:
    # 1980-2099 有効
    return int(20.8431 + 0.242194 * (year - 1980) - ((year - 1980) // 4))


def _autumn_equinox_day(year: int) -> int:
    # 1980-2099 有効
    return int(23.2488 + 0.242194 * (year - 1980) - ((year - 1980) // 4))


def _national_holidays(year: int) -> set[date]:
    """日本の国民の祝日（振替休日・国民の休日を除く固定/法則ベース）を返す。"""
    holidays: set[date] = set()

    def add(m: int, d: int) -> None:
        try:
            holidays.add(date(year, m, d))
        except ValueError:
            pass

    # 固定祝日
    add(1, 1)   # 元日
    add(2, 11)  # 建国記念の日
    add(2, 23)  # 天皇誕生日 (2020-)
    if 1989 <= year <= 2018:
        add(12, 23)
    add(4, 29)  # 昭和の日
    add(5, 3)   # 憲法記念日
    add(5, 4)   # みどりの日
    add(5, 5)   # こどもの日
    add(8, 11)  # 山の日 (2016-, 2020/2021は移動)
    add(11, 3)  # 文化の日
    add(11, 23) # 勤労感謝の日

    # ハッピーマンデー
    holidays.add(_nth_weekday(year, 1, 0, 2))   # 成人の日
    if year >= 2003:
        # 海の日: 2020/2021は五輪で移動
        if year == 2020:
            add(7, 23)
        elif year == 2021:
            add(7, 22)
        else:
            holidays.add(_nth_weekday(year, 7, 0, 3))
    if year >= 2003:
        holidays.add(_nth_weekday(year, 9, 0, 3))  # 敬老の日
    if year >= 2020:
        # スポーツの日: 2020/2021は五輪で移動
        if year == 2020:
            add(7, 24)
        elif year == 2021:
            add(7, 23)
        else:
            holidays.add(_nth_weekday(year, 10, 0, 2))
    elif year >= 2000:
        holidays.add(_nth_weekday(year, 10, 0, 2))  # 体育の日

    # 春分・秋分
    add(3, _vernal_equinox_day(year))
    add(9, _autumn_equinox_day(year))

    # 2020/2021 山の日移動
    if year == 2020:
        holidays.discard(date(2020, 8, 11))
        add(8, 10)
    if year == 2021:
        holidays.discard(date(2021, 8, 11))
        add(8, 8)

    # 2019 特例（皇位継承）
    if year == 2019:
        add(5, 1)
        add(5, 2)
        add(10, 22)

    return holidays


def is_japanese_holiday(target_date: date) -> bool:
    """日本の祝日（振替休日・国民の休日を含む）かどうかを返す。"""
    year = target_date.year
    # 前後年も計算（年またぎの振替・国民の休日判定のため）
    base: set[date] = set()
    for y in (year - 1, year, year + 1):
        base |= _national_holidays(y)

    # 振替休日: 日曜の祝日 -> 次の「祝日でない日」まで繰り下げ（2007-の法則を一般適用）
    substitutes: set[date] = set()
    for h in sorted(base):
        if h.weekday() == 6:  # Sunday
            d = h + timedelta(days=1)
            while d in base or d in substitutes:
                d += timedelta(days=1)
            substitutes.add(d)

    all_holidays = base | substitutes

    # 国民の休日: 祝日に挟まれた平日（1985-）
    citizens: set[date] = set()
    for h in list(all_holidays):
        d = h + timedelta(days=2)
        if d in all_holidays:
            mid = h + timedelta(days=1)
            if mid.weekday() != 6 and mid not in all_holidays:
                citizens.add(mid)
    all_holidays |= citizens

    return target_date in all_holidays


def is_holiday_or_weekend(target_date: date) -> bool:
    """土日または日本の祝日（振替休日含む）ならTrue。"""
    return is_weekend(target_date) or is_japanese_holiday(target_date)


def holiday_minutes_in_span(start_dt: datetime, end_dt: datetime, break_minutes: int, night_start_hour: int, night_end_hour: int) -> int:
    """休憩(昼優先)を差し引いた実働のうち土日祝に該当する分数を返す。"""
    if end_dt <= start_dt:
        end_dt = end_dt + timedelta(days=1)
    minutes_timeline: list[datetime] = []
    cur = start_dt
    while cur < end_dt:
        minutes_timeline.append(cur)
        cur += timedelta(minutes=1)
    day_indices = [i for i, dt in enumerate(minutes_timeline) if not _is_night_minute(dt.hour * 60 + dt.minute, night_start_hour, night_end_hour)]
    night_indices = [i for i, dt in enumerate(minutes_timeline) if _is_night_minute(dt.hour * 60 + dt.minute, night_start_hour, night_end_hour)]
    excluded: set[int] = set()
    remaining = max(0, int(break_minutes))
    for idx in day_indices:
        if remaining <= 0:
            break
        excluded.add(idx); remaining -= 1
    for idx in night_indices:
        if remaining <= 0:
            break
        excluded.add(idx); remaining -= 1
    count = 0
    for i, dt in enumerate(minutes_timeline):
        if i in excluded:
            continue
        if is_holiday_or_weekend(dt.date()):
            count += 1
    return count


def is_weekend(target_date: date) -> bool:
    """土日かどうかを返す。"""
    return target_date.weekday() >= 5


def parse_shift_date(
    date_label: str,
    shift_date: str = "",
    default_year: int | None = None,
) -> date | None:
    """シフトの ISO 日付または表示用日付ラベルから date を復元する。"""
    cleaned_iso = (shift_date or "").strip()
    if cleaned_iso:
        try:
            return date.fromisoformat(cleaned_iso)
        except ValueError:
            pass

    text = (date_label or "").strip()
    if not text:
        return None

    full_match = re.search(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", text)
    if full_match:
        y, m, d = (int(full_match.group(1)), int(full_match.group(2)), int(full_match.group(3)))
        try:
            return date(y, m, d)
        except ValueError:
            return None

    short_match = re.search(r"(\d{1,2})/(\d{1,2})", text)
    if short_match:
        y = default_year if default_year is not None else datetime.now().year
        m, d = int(short_match.group(1)), int(short_match.group(2))
        try:
            return date(y, m, d)
        except ValueError:
            return None

    return None


def shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    """(year, month) を delta ヶ月分移動した (year, month) を返す。"""
    total_months = year * 12 + (month - 1) + delta
    new_year, zero_month = divmod(total_months, 12)
    return new_year, zero_month + 1


def filter_shifts_for_month(
    shifts: list[ShiftRecord],
    year: int,
    month: int,
    workplace_id: str = "all",
    default_year: int | None = None,
) -> list[ShiftRecord]:
    """指定した年月（および勤務先）に一致するシフト一覧を返す。"""
    result: list[ShiftRecord] = []
    fallback_year = default_year if default_year is not None else year
    for shift in shifts:
        if workplace_id != "all" and shift.workplace_id != workplace_id:
            continue
        parsed = parse_shift_date(
            shift.date_label, shift.shift_date, default_year=fallback_year
        )
        if parsed is not None and parsed.year == year and parsed.month == month:
            result.append(shift)
    return result


def build_month_calendar(
    shifts: list[ShiftRecord],
    year: int,
    month: int,
    default_year: int | None = None,
) -> tuple[list[list[date]], dict[int, DailyCalendarSummary]]:
    """日曜始まりの月間カレンダー週グリッドと日別集計マップを返す。"""
    weeks = calendar.Calendar(firstweekday=calendar.SUNDAY).monthdatescalendar(year, month)
    grouped: dict[int, list[ShiftRecord]] = {}
    fallback_year = default_year if default_year is not None else year
    for shift in shifts:
        parsed = parse_shift_date(
            shift.date_label, shift.shift_date, default_year=fallback_year
        )
        if parsed is None or parsed.year != year or parsed.month != month:
            continue
        grouped.setdefault(parsed.day, []).append(shift)

    daily_map: dict[int, DailyCalendarSummary] = {}
    for day, day_shifts in grouped.items():
        daily_map[day] = DailyCalendarSummary(
            day=day,
            shift_count=len(day_shifts),
            total_gross_pay=sum(s.gross_pay for s in day_shifts),
            total_worked_minutes=sum(s.worked_minutes for s in day_shifts),
            shifts=day_shifts,
        )
    return weeks, daily_map


def parse_hhmm(time_str: str) -> int:
    """'HH:MM' 形式の文字列を 0時からの経過分に変換する。"""
    cleaned = time_str.strip()
    if ":" not in cleaned:
        raise ValueError(f"時刻は HH:MM 形式で入力してください: {time_str}")
    parts = cleaned.split(":")
    if len(parts) != 2:
        raise ValueError(f"時刻は HH:MM 形式で入力してください: {time_str}")
    hour = int(parts[0])
    minute = int(parts[1])
    if not (0 <= hour <= 29 and 0 <= minute <= 59):
        raise ValueError(f"時刻の範囲が不正です: {time_str}")
    return hour * 60 + minute


def format_minutes_hm(minutes: int) -> str:
    """分を 'X時間Y分' 形式に整形する。"""
    minutes = max(0, minutes)
    hours, mins = divmod(minutes, 60)
    if hours == 0:
        return f"{mins}分"
    if mins == 0:
        return f"{hours}時間"
    return f"{hours}時間{mins}分"


def format_yen(amount: int) -> str:
    """金額を '¥1,234' 形式に整形する。"""
    if amount < 0:
        return f"-¥{abs(amount):,}"
    return f"¥{amount:,}"


def _apply_rounding(value: float, mode: RoundingMode) -> int:
    if mode == "ceil":
        return math.ceil(value - 1e-9)
    if mode == "round":
        return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return math.floor(value + 1e-9)


def _is_night_minute(minute_of_day: int, night_start_hour: int, night_end_hour: int) -> bool:
    m = minute_of_day % 1440
    start = night_start_hour * 60
    end = night_end_hour * 60
    if start > end:
        return m >= start or m < end
    return start <= m < end


def _build_calculation(
    *,
    total_span_minutes: int,
    break_minutes: int,
    worked_minutes: int,
    overtime_minutes: int,
    night_minutes: int,
    night_overtime_minutes: int,
    holiday_minutes: int = 0,
    hourly_wage: int,
    transport_pay: int,
    config: SalaryConfig,
    is_holiday: bool = False,
) -> ShiftCalculation:
    hourly_wage = max(0, int(hourly_wage))
    transport_pay = max(0, int(transport_pay))
    regular_minutes = max(0, worked_minutes - overtime_minutes)

    per_minute = hourly_wage / 60.0
    overtime_extra_ratio = max(0.0, config.overtime_rate - 1.0)
    night_extra_ratio = max(0.0, config.night_rate_bonus)
    holiday_extra_ratio = max(0.0, config.holiday_rate_bonus)
    holiday_hourly_bonus = max(0, int(getattr(config, "holiday_hourly_bonus", 0) or 0))

    # 後方互換: is_holiday=True かつ holiday_minutes未指定なら全実働を対象
    effective_holiday_minutes = worked_minutes if (is_holiday and holiday_minutes == 0) else min(max(0, holiday_minutes), worked_minutes)

    base_pay = _apply_rounding(worked_minutes * per_minute, config.rounding_mode)
    overtime_bonus = _apply_rounding(
        overtime_minutes * per_minute * overtime_extra_ratio, config.rounding_mode
    )
    night_bonus = _apply_rounding(
        night_minutes * per_minute * night_extra_ratio, config.rounding_mode
    )
    if holiday_hourly_bonus > 0:
        holiday_bonus = _apply_rounding(
            effective_holiday_minutes * (holiday_hourly_bonus / 60.0), config.rounding_mode
        )
    else:
        # 旧設定(%)の後方互換
        holiday_bonus = _apply_rounding(
            effective_holiday_minutes * per_minute * holiday_extra_ratio, config.rounding_mode
        )

    gross_pay = base_pay + overtime_bonus + night_bonus + holiday_bonus + transport_pay
    deduction_rate = min(max(config.deduction_rate, 0.0), 50.0) / 100.0
    taxable = base_pay + overtime_bonus + night_bonus + holiday_bonus
    estimated_deduction = _apply_rounding(taxable * deduction_rate, "floor")
    net_pay = gross_pay - estimated_deduction

    return ShiftCalculation(
        total_span_minutes=total_span_minutes,
        break_minutes=break_minutes,
        worked_minutes=worked_minutes,
        regular_minutes=regular_minutes,
        overtime_minutes=overtime_minutes,
        night_minutes=night_minutes,
        night_overtime_minutes=night_overtime_minutes,
        base_pay=base_pay,
        overtime_bonus=overtime_bonus,
        night_bonus=night_bonus,
        holiday_bonus=holiday_bonus,
        transport_pay=transport_pay,
        gross_pay=gross_pay,
        estimated_deduction=estimated_deduction,
        net_pay=net_pay,
    )


def calculate_shift_from_times(
    start_time: str,
    end_time: str,
    *,
    break_minutes: int = 0,
    hourly_wage: int | None = None,
    transport_pay: int | None = None,
    config: SalaryConfig | None = None,
    is_holiday: bool = False,
    shift_date: date | None = None,
) -> ShiftCalculation:
    """開始時刻・終了時刻（日跨ぎ対応）から休憩・残業・深夜割増・土日祝加給を含めて給与計算する。"""
    cfg = config or SalaryConfig()
    wage = cfg.hourly_wage if hourly_wage is None else hourly_wage
    transport = cfg.default_transport if transport_pay is None else transport_pay

    start_min = parse_hhmm(start_time)
    end_min = parse_hhmm(end_time)
    if end_min <= start_min:
        end_min += 1440  # 翌日扱い

    total_span = end_min - start_min
    if total_span > 1440:
        raise ValueError("1回のシフトは24時間以内で入力してください。")

    safe_break = max(0, int(break_minutes))
    if safe_break > total_span:
        raise ValueError("休憩時間が勤務時間を超えています。")

    # 1分単位で勤務区間を構築し、日中の分から優先して休憩を差し引く
    minutes_timeline = list(range(start_min, end_min))
    day_indices = [
        i
        for i, m in enumerate(minutes_timeline)
        if not _is_night_minute(m, cfg.night_start_hour, cfg.night_end_hour)
    ]
    night_indices = [
        i
        for i, m in enumerate(minutes_timeline)
        if _is_night_minute(m, cfg.night_start_hour, cfg.night_end_hour)
    ]

    excluded: set[int] = set()
    remaining_break = safe_break
    for idx in day_indices:
        if remaining_break <= 0:
            break
        excluded.add(idx)
        remaining_break -= 1
    for idx in night_indices:
        if remaining_break <= 0:
            break
        excluded.add(idx)
        remaining_break -= 1

    worked_minutes_list = [
        m for i, m in enumerate(minutes_timeline) if i not in excluded
    ]
    worked_minutes = len(worked_minutes_list)

    overtime_minutes = 0
    night_minutes = 0
    night_overtime_minutes = 0
    holiday_minutes = 0
    base_date = shift_date
    start_dt = datetime.combine(base_date or date(2000, 1, 1), datetime.min.time()) + timedelta(minutes=start_min)
    for worked_idx, offset in enumerate(worked_minutes_list):
        minute_dt = start_dt + timedelta(minutes=(offset - start_min))
        actual_date = minute_dt.date() if base_date is not None else None
        is_night = _is_night_minute(offset, cfg.night_start_hour, cfg.night_end_hour)
        is_overtime = worked_idx >= cfg.overtime_threshold_minutes
        is_holiday_minute = bool(is_holiday) or (actual_date is not None and is_holiday_or_weekend(actual_date))
        if is_night:
            night_minutes += 1
        if is_overtime:
            overtime_minutes += 1
        if is_night and is_overtime:
            night_overtime_minutes += 1
        if is_holiday_minute:
            holiday_minutes += 1

    return _build_calculation(
        total_span_minutes=total_span,
        break_minutes=safe_break,
        worked_minutes=worked_minutes,
        overtime_minutes=overtime_minutes,
        night_minutes=night_minutes,
        night_overtime_minutes=night_overtime_minutes,
        holiday_minutes=holiday_minutes,
        hourly_wage=wage,
        transport_pay=transport,
        config=cfg,
        is_holiday=(holiday_minutes > 0),
    )


def calculate_shift_from_hours(
    worked_hours: float,
    *,
    break_minutes: int = 0,
    night_hours: float = 0.0,
    hourly_wage: int | None = None,
    transport_pay: int | None = None,
    config: SalaryConfig | None = None,
    is_holiday: bool = False,
) -> ShiftCalculation:
    """勤務時間(h)の直接入力から給与計算する。"""
    cfg = config or SalaryConfig()
    wage = cfg.hourly_wage if hourly_wage is None else hourly_wage
    transport = cfg.default_transport if transport_pay is None else transport_pay

    if worked_hours < 0 or night_hours < 0:
        raise ValueError("勤務時間は0以上で入力してください。")

    total_minutes = round(worked_hours * 60)
    safe_break = max(0, int(break_minutes))
    if safe_break > total_minutes:
        raise ValueError("休憩時間が勤務時間を超えています。")

    worked_minutes = total_minutes - safe_break
    night_minutes = min(worked_minutes, round(night_hours * 60))
    overtime_minutes = max(0, worked_minutes - cfg.overtime_threshold_minutes)
    night_overtime_minutes = min(overtime_minutes, night_minutes)
    holiday_minutes = worked_minutes if is_holiday else 0

    return _build_calculation(
        total_span_minutes=total_minutes,
        break_minutes=safe_break,
        worked_minutes=worked_minutes,
        overtime_minutes=overtime_minutes,
        night_minutes=night_minutes,
        night_overtime_minutes=night_overtime_minutes,
        holiday_minutes=holiday_minutes,
        hourly_wage=wage,
        transport_pay=transport,
        config=cfg,
        is_holiday=is_holiday,
    )


def summarize_shifts(
    shifts: list[ShiftRecord],
    deduction_rate: float = 0.0,
) -> MonthlySummary:
    """シフト一覧から月間合計を算出する。"""
    total_worked = sum(s.worked_minutes for s in shifts)
    total_overtime = sum(s.overtime_minutes for s in shifts)
    total_night = sum(s.night_minutes for s in shifts)
    total_base = sum(s.base_pay for s in shifts)
    total_bonus = sum(s.overtime_bonus + s.night_bonus + s.holiday_bonus for s in shifts)
    total_transport = sum(s.transport_pay for s in shifts)
    total_gross = sum(s.gross_pay for s in shifts)

    safe_rate = min(max(deduction_rate, 0.0), 50.0) / 100.0
    taxable = total_base + total_bonus
    estimated_deduction = math.floor(taxable * safe_rate + 1e-9)
    estimated_net = total_gross - estimated_deduction

    return MonthlySummary(
        shift_count=len(shifts),
        total_worked_minutes=total_worked,
        total_overtime_minutes=total_overtime,
        total_night_minutes=total_night,
        total_base_pay=total_base,
        total_bonus_pay=total_bonus,
        total_transport_pay=total_transport,
        total_gross_pay=total_gross,
        estimated_deduction=estimated_deduction,
        estimated_net_pay=estimated_net,
    )


def summarize_by_workplace(shifts: list[ShiftRecord]) -> list[WorkplaceSummary]:
    """勤務先ごとにシフトを集計する。"""
    grouped: dict[str, list[ShiftRecord]] = {}
    names: dict[str, str] = {}
    for shift in shifts:
        wp_id = shift.workplace_id or DEFAULT_WORKPLACE_ID
        wp_name = shift.workplace_name or DEFAULT_WORKPLACE_NAME
        grouped.setdefault(wp_id, []).append(shift)
        names[wp_id] = wp_name

    summaries: list[WorkplaceSummary] = []
    for wp_id, wp_shifts in grouped.items():
        summaries.append(
            WorkplaceSummary(
                workplace_id=wp_id,
                workplace_name=names[wp_id],
                shift_count=len(wp_shifts),
                total_worked_minutes=sum(s.worked_minutes for s in wp_shifts),
                total_overtime_minutes=sum(s.overtime_minutes for s in wp_shifts),
                total_night_minutes=sum(s.night_minutes for s in wp_shifts),
                total_base_pay=sum(s.base_pay for s in wp_shifts),
                total_bonus_pay=sum(
                    s.overtime_bonus + s.night_bonus + s.holiday_bonus
                    for s in wp_shifts
                ),
                total_transport_pay=sum(s.transport_pay for s in wp_shifts),
                total_gross_pay=sum(s.gross_pay for s in wp_shifts),
            )
        )
    return summaries


def serialize_app_state(config: SalaryConfig, shifts: list[ShiftRecord]) -> str:
    """設定とシフト一覧を JSON 文字列へシリアライズする。"""
    payload = {
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "config": asdict(config),
        "shifts": [asdict(s) for s in shifts],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def deserialize_app_state(raw_text: str) -> tuple[SalaryConfig, list[ShiftRecord]]:
    """JSON 文字列から設定とシフト一覧を復元する。"""
    try:
        raw = json.loads(raw_text)
    except (TypeError, json.JSONDecodeError):
        return SalaryConfig(), []

    if not isinstance(raw, dict):
        return SalaryConfig(), []

    cfg_raw = raw.get("config", {})
    if not isinstance(cfg_raw, dict):
        cfg_raw = {}

    workplaces: list[Workplace] = []
    raw_workplaces = cfg_raw.get("workplaces", [])
    if isinstance(raw_workplaces, list):
        for wp_item in raw_workplaces:
            if not isinstance(wp_item, dict):
                continue
            wp_id = str(wp_item.get("id", "")).strip()
            wp_name = str(wp_item.get("name", "")).strip()
            if not wp_id or not wp_name:
                continue
            try:
                workplaces.append(
                    Workplace(
                        id=wp_id,
                        name=wp_name,
                        hourly_wage=max(0, int(wp_item.get("hourly_wage", 1200))),
                        default_transport=max(
                            0, int(wp_item.get("default_transport", 0))
                        ),
                        night_rate_bonus=max(0.0, float(wp_item.get("night_rate_bonus", cfg_raw.get("night_rate_bonus", 0.25)))),
                        holiday_hourly_bonus=max(0, int(wp_item.get("holiday_hourly_bonus", cfg_raw.get("holiday_hourly_bonus", 0)))),
                    )
                )
            except (TypeError, ValueError):
                continue

    config = SalaryConfig(
        hourly_wage=int(cfg_raw.get("hourly_wage", 1200)),
        overtime_threshold_minutes=int(cfg_raw.get("overtime_threshold_minutes", 480)),
        overtime_rate=float(cfg_raw.get("overtime_rate", 1.25)),
        night_rate_bonus=float(cfg_raw.get("night_rate_bonus", 0.25)),
        night_start_hour=int(cfg_raw.get("night_start_hour", 22)),
        night_end_hour=int(cfg_raw.get("night_end_hour", 5)),
        holiday_rate_bonus=float(cfg_raw.get("holiday_rate_bonus", 0.0)),
        holiday_hourly_bonus=max(0, int(cfg_raw.get("holiday_hourly_bonus", 0))),
        default_transport=int(cfg_raw.get("default_transport", 500)),
        deduction_rate=float(cfg_raw.get("deduction_rate", 0.0)),
        rounding_mode=cfg_raw.get("rounding_mode", "floor"),
        workplaces=workplaces,
        active_workplace_id=str(
            cfg_raw.get("active_workplace_id", DEFAULT_WORKPLACE_ID)
        ),
    )

    records: list[ShiftRecord] = []
    for item in raw.get("shifts", []):
        if not isinstance(item, dict):
            continue
        try:
            records.append(ShiftRecord(**item))
        except TypeError:
            continue
    return config, records


class ShiftStore:
    """シフト記録と設定を JSON ファイルへ永続化するストア。"""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (Path(__file__).resolve().parent / "data" / "shifts.json")

    def load(self) -> tuple[SalaryConfig, list[ShiftRecord]]:
        if not self.path.exists():
            return SalaryConfig(), []
        try:
            raw_text = self.path.read_text(encoding="utf-8")
        except OSError:
            return SalaryConfig(), []
        return deserialize_app_state(raw_text)

    def save(self, config: SalaryConfig, shifts: list[ShiftRecord]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            serialize_app_state(config, shifts),
            encoding="utf-8",
        )


class CalculatorEngine:
    """Flet Calculator を改良した給料対応電卓エンジン。"""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.display: str = "0"
        self.expression: str = ""
        self.operand1: Decimal = Decimal("0")
        self.operator: str | None = None
        self.new_operand: bool = True
        self.last_operand2: Decimal | None = None
        self.last_operator: str | None = None

    def _to_decimal(self, text: str) -> Decimal:
        try:
            return Decimal(text)
        except InvalidOperation:
            return Decimal("0")

    def _format_decimal(self, value: Decimal) -> str:
        if value == 0:
            return "0"
        normalized = value.normalize()
        text = format(normalized, "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return text or "0"

    def _compute(self, a: Decimal, b: Decimal, op: str) -> Decimal | None:
        if op == "+":
            return a + b
        if op == "-":
            return a - b
        if op == "*":
            return a * b
        if op == "/":
            if b == 0:
                return None
            return (a / b).quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP)
        return b

    def press(self, key: str) -> str:
        """電卓のキー入力を処理し、現在の表示文字列を返す。"""
        if key == "AC":
            self.reset()
            return self.display

        if self.display == "Error":
            self.reset()

        if key == "⌫":
            if self.new_operand:
                return self.display
            if len(self.display) <= 1 or (
                len(self.display) == 2 and self.display.startswith("-")
            ):
                self.display = "0"
                self.new_operand = True
            else:
                self.display = self.display[:-1]
            return self.display

        if key in ("0", "1", "2", "3", "4", "5", "6", "7", "8", "9"):
            if self.new_operand or self.display == "0":
                self.display = key
                self.new_operand = False
            elif len(self.display.replace("-", "").replace(".", "")) < 15:
                self.display += key
            return self.display

        if key == ".":
            if self.new_operand:
                self.display = "0."
                self.new_operand = False
            elif "." not in self.display:
                self.display += "."
            return self.display

        if key == "+/-":
            val = self._to_decimal(self.display)
            if val != 0:
                self.display = self._format_decimal(-val)
            return self.display

        if key == "%":
            val = self._to_decimal(self.display) / Decimal("100")
            self.display = self._format_decimal(val)
            self.new_operand = True
            return self.display

        if key in ("+", "-", "*", "/"):
            current = self._to_decimal(self.display)
            if self.operator is not None and not self.new_operand:
                res = self._compute(self.operand1, current, self.operator)
                if res is None:
                    self.display = "Error"
                    self.expression = ""
                    self.operator = None
                    self.new_operand = True
                    return self.display
                self.operand1 = res
                self.display = self._format_decimal(res)
            else:
                self.operand1 = current

            self.operator = key
            op_symbol = {"+": "+", "-": "-", "*": "×", "/": "÷"}[key]
            self.expression = f"{self._format_decimal(self.operand1)} {op_symbol}"
            self.new_operand = True
            self.last_operator = None
            self.last_operand2 = None
            return self.display

        if key == "=":
            current = self._to_decimal(self.display)
            if self.operator is not None:
                op = self.operator
                a = self.operand1
                b = current
                self.last_operator = op
                self.last_operand2 = b
                self.operator = None
            elif self.last_operator is not None and self.last_operand2 is not None:
                op = self.last_operator
                a = current
                b = self.last_operand2
            else:
                return self.display

            res = self._compute(a, b, op)
            op_symbol = {"+": "+", "-": "-", "*": "×", "/": "÷"}[op]
            if res is None:
                self.display = "Error"
                self.expression = f"{self._format_decimal(a)} {op_symbol} 0 ="
                self.new_operand = True
                return self.display

            self.expression = (
                f"{self._format_decimal(a)} {op_symbol} {self._format_decimal(b)} ="
            )
            self.display = self._format_decimal(res)
            self.operand1 = res
            self.new_operand = True
            return self.display

        return self.display

    def apply_salary_action(
        self,
        action: str,
        *,
        hourly_wage: int = 1200,
        transport: int = 500,
        deduction_rate: float = 10.0,
    ) -> str:
        """現在の表示値に対して給与計算のクイック演算を実行する。"""
        if self.display == "Error":
            self.reset()
        current = self._to_decimal(self.display)

        if action == "mul_wage":
            res = current * Decimal(str(hourly_wage))
            self.expression = f"{self._format_decimal(current)}h × ¥{hourly_wage:,} ="
        elif action == "div_wage":
            if hourly_wage <= 0:
                self.display = "Error"
                return self.display
            res = (current / Decimal(str(hourly_wage))).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            self.expression = f"¥{self._format_decimal(current)} ÷ ¥{hourly_wage:,} ="
        elif action == "overtime":
            res = current * Decimal("1.25")
            self.expression = f"{self._format_decimal(current)} × 1.25(割増) ="
        elif action == "add_transport":
            res = current + Decimal(str(transport))
            self.expression = f"{self._format_decimal(current)} + 交通費¥{transport:,} ="
        elif action == "net_pay":
            rate = Decimal("1") - (Decimal(str(deduction_rate)) / Decimal("100"))
            res = (current * rate).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            self.expression = f"{self._format_decimal(current)} × (1 - {deduction_rate}%) ="
        else:
            return self.display

        self.display = self._format_decimal(res)
        self.operand1 = res
        self.operator = None
        self.new_operand = True
        return self.display
