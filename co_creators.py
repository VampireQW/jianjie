"""随客户端发布的公开署名。新增条目前须确认本人同意公开。"""

PUBLIC_CREATORS = (("001", "KY", "发起人"),)


def published_creators():
    """按编号展示有效公开条目。遇到重复编号保留首次有效记录。"""
    entries = {}
    for entry in PUBLIC_CREATORS:
        if not isinstance(entry, (tuple, list)) or len(entry) != 3:
            continue
        number, name, role = entry
        if not all(isinstance(value, str) and value.strip() for value in entry):
            continue
        if len(number) != 3 or not number.isascii() or not number.isdecimal() or number == "000":
            continue
        entries.setdefault(number, (number, name, role))
    return tuple(entries[number] for number in sorted(entries))
