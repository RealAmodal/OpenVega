"""What a Fire Stick's serial number says about it. As private as the serial itself."""
import datetime, re

# hardware ID, factory or revision, last digit of the year, week, day of the week, unit
LAYOUT = re.compile(r"([A-Z0-9]{6})(\d\d)(\d)(\d\d)([1-7])([A-Z0-9]{4})")


def breakdown(serial):
    """Amazon does not document this layout. Returns nothing if the serial doesn't fit it."""
    parts, today = LAYOUT.fullmatch(serial or ""), datetime.date.today()
    if not parts:
        return {}
    hardware, factory, year, week, day, unit = parts.groups()
    try:
        made = datetime.date.fromisocalendar(today.year - (today.year - int(year)) % 10, int(week), int(day))
    except ValueError:
        return {}
    return {"made": str(made), "hardware_id": hardware, "factory_revision": factory, "unit": unit} if made <= today else {}
