"""CSV serialization for the Studio Users export."""

import csv

USER_COLUMNS = (
    'email',
    'tier',
    'tags',
    'email_verified',
    'unsubscribed',
    'date_joined',
    'last_login',
    'slack',
    'signup_source',
    'account_activated',
    'account_lifecycle',
)
DISCOVERY_COLUMNS = ('heard_from', 'heard_from_other')


def _yes_no(value):
    if value:
        return 'Yes'
    return 'No'


def _datetime_cell(value):
    if value is None:
        return ''
    return value.isoformat()


def _discovery_text_cell(text):
    # Keep user-supplied descriptions from being read as spreadsheet formulas.
    if text.lstrip().startswith(('=', '+', '-', '@')) or text.startswith(('\t', '\r', '\n')):
        return "'" + text
    return text


def _user_cells(row):
    tier_name = row['tier_name']
    if row['tier_source'] == 'override':
        tier_name = f'{tier_name} (override)'
    return [
        row['email'],
        tier_name,
        ','.join(row['tags']),
        _yes_no(row['email_verified']),
        _yes_no(row['unsubscribed']),
        _datetime_cell(row['date_joined']),
        _datetime_cell(row['last_login']),
        row['slack_status'],
        row['signup_source'],
        _yes_no(row['account_activated']),
        row['account_lifecycle'],
    ]


def write_user_export(target, rows, *, include_discovery):
    """Write the locked Users columns plus discovery fields for Subscribers."""
    writer = csv.writer(target)
    columns = USER_COLUMNS
    if include_discovery:
        columns += DISCOVERY_COLUMNS
    writer.writerow(columns)
    for row in rows:
        cells = _user_cells(row)
        if include_discovery:
            cells.extend((row['heard_from'], _discovery_text_cell(row['heard_from_other'])))
        writer.writerow(cells)
