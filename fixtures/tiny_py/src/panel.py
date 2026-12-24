from src.types import Row


def panel_height_px(row: Row) -> int:
    twips = row.height_twips
    rule = row.rule
    return int(twips * 12700 / 9525) + (0 if rule else 0)
