def format_cents(cents: int) -> str:
    return "%d.%02d" % (cents // 100, cents % 100)
