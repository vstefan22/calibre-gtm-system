import calendar
from datetime import timedelta


def shift_months(value, months):
    year, month = divmod(value.year * 12 + value.month - 1 + months, 12)
    return value.replace(year=year, month=month + 1, day=min(value.day, calendar.monthrange(year, month + 1)[1]))


def business_days(value, count):
    while count:
        value += timedelta(days=1)
        if value.weekday() < 5:
            count -= 1
    return value
