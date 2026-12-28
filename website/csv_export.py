"""Shared safety helper for spreadsheet exports."""


def spreadsheet_text_cell(text):
    """Keep user-supplied values from being read as spreadsheet formulas."""
    if text.lstrip().startswith(('=', '+', '-', '@')) or text.startswith(('\t', '\r', '\n')):
        return "'" + text
    return text
