"""The size cap on what a Code Mode program sends back: its value text plus its console log."""

LIMIT = 12000


def _joined(value_text: str, logs_text: str, has_logs: bool) -> str:
    if not has_logs:
        return value_text
    return value_text + '\n\nlog:\n' + logs_text


def cap(value_text: str, logs: list[str], limit: int = LIMIT) -> str:
    """Return the value then the log; past `limit` characters keep the head of each part and say what was cut."""
    full = _joined(value_text, '\n'.join(logs), bool(logs))
    if len(full) <= limit:
        return full
    logs_text = '\n'.join(logs)[:limit // 4]
    kept = len(value_text)
    for _ in range(3):  # the note's length depends on the digits it prints
        note = ('cut: the result was %d characters (value %d, log %d lines); return less: '
                'pick the fields you need, count instead of listing, or slice' % (len(value_text), kept, len(logs)))
        fixed = len(_joined('', logs_text, bool(logs))) + 1 + len(note)
        kept = max(0, min(len(value_text), limit - fixed))
    head = _joined(value_text[:kept], logs_text, bool(logs))
    return head + '\n' + note
