#!/usr/bin/env python3
"""Public per-board descriptions and explicit features for maintained INAV lines."""
import argparse
import html
import json
import os
import re


def changes_text(value):
    if not isinstance(value, str):
        raise ValueError('Missing public change description')
    text = re.sub(r'<[^>]*>', '', html.unescape(value)).strip()
    if not 10 <= len(text) <= 4000 or any(ord(c) < 32 and c not in '\n\t' for c in text):
        raise ValueError('Public change description must contain 10–4000 plain text characters')
    return text


BOARD_TARGETS = {'mini-v2': 'MYBOXH743MINIV2', 'mini-v2-vib': 'MYBOXH743MINIV2VIB_BENCH'}


def selected_boards(value='both'):
    if value == 'both':
        return tuple(BOARD_TARGETS)
    if value not in BOARD_TARGETS:
        raise ValueError('Select both, mini-v2, or mini-v2-vib')
    return (value,)


def load_changes(path, required=False, boards=None):
    if not path:
        if required:
            raise ValueError('A published semantic version requires --changes-file')
        return {}
    data = json.loads(path.read_text(encoding='utf-8'))
    if set(data) != {'mini-v2', 'mini-v2-vib'}:
        raise ValueError('Change descriptions must identify both Mini 1.2 boards separately')
    if any(not isinstance(value, str) for value in data.values()):
        raise ValueError('Change descriptions must be text')
    selected = set(boards or BOARD_TARGETS)
    if not selected or not selected <= set(BOARD_TARGETS):
        raise ValueError('Unknown publication board')
    return {board: changes_text(value) if value.strip() or (required and board in selected) else '' for board, value in data.items()}


def capabilities(major, board):
    if major not in (9, 10) or board not in ('mini-v2', 'mini-v2-vib'):
        raise ValueError('Unsupported capability profile')
    return dict(can=major == 10, dshot=True, escTelemetry=True, imuReserve=board == 'mini-v2-vib')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--boards', choices=('both', *BOARD_TARGETS))
    parser.add_argument('--targets', choices=('both', *BOARD_TARGETS))
    args = parser.parse_args()
    choice = args.boards or args.targets
    if choice:
        for board in selected_boards(choice):
            print(BOARD_TARGETS[board] if args.targets else board)
    else:
        for board in selected_boards(os.environ.get('MYBOX_BOARDS', 'both')):
            changes_text(os.environ.get('CHANGES_MINI12_VIB' if board.endswith('vib') else 'CHANGES_MINI12', ''))
        print('Selected public board descriptions are valid')
