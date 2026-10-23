#!/usr/bin/env python3
"""ZX Spectrum keyboard matrix key injection for ZEsarUX over ZRCP.

The Next keyboard has no ESC or Ctrl keys. SE_NEXT.COM maps them to
Spectrum key combinations (see docs/KEYBINDINGS.md): ESC is EDIT
(Caps Shift + 1), arrows are Caps Shift + 5/6/7/8, and Ctrl+<letter> is
EXTEND (Caps Shift + Symbol Shift) + <letter>.

This module drives the keyboard matrix directly with the ZRCP command
set-ui-io-ports, so exact combinations are held for a controlled time.

Part of SE.COM / ZX Spectrum Next Modular Screen Editor Architecture.
"""

import time

# Keyboard rows in set-ui-io-ports order (ports FEFE .. 7FFE); bit 0 first.
ROWS = [
    ["SH", "Z", "X", "C", "V"],
    ["A", "S", "D", "F", "G"],
    ["Q", "W", "E", "R", "T"],
    ["1", "2", "3", "4", "5"],
    ["0", "9", "8", "7", "6"],
    ["P", "O", "I", "U", "Y"],
    ["ENTER", "L", "K", "J", "H"],
    ["SPACE", "SS", "M", "N", "B"],
]
POS = {name: (r, b) for r, row in enumerate(ROWS) for b, name in
       enumerate(row)}

# Named SE_NEXT keys -> Spectrum key combinations.
NAMED = {
    "ESC": ["SH", "1"],
    "UP": ["SH", "7"],
    "DOWN": ["SH", "6"],
    "LEFT": ["SH", "5"],
    "RIGHT": ["SH", "8"],
    "BACKSPACE": ["SH", "0"],
    "TAB": ["SH", "3"],
    "PGUP": ["SH", "4"],
    "PGDN": ["SH", "9"],
}


def ctrl(letter):
    """EXTEND + letter (Caps Shift + Symbol Shift + letter)."""
    return ["SH", "SS", letter.upper()]


def combo(name):
    """Return the list of matrix keys for a key name or single char."""
    if name in NAMED:
        return NAMED[name]
    if name.startswith("^") and len(name) == 2:
        return ctrl(name[1])
    return [name.upper()]


def matrix_hex(keys):
    """Return the 9-byte (18 hex digit) set-ui-io-ports value."""
    rows = [0x1F] * 8
    for k in keys:
        r, b = POS[k]
        rows[r] &= ~(1 << b)
    return "".join(f"{v:02x}" for v in rows) + "00"


def press(zrcp, sock, name, hold=0.25, gap=0.25):
    """Hold the key combination for hold seconds, then release."""
    zrcp(sock, "set-ui-io-ports " + matrix_hex(combo(name)))
    time.sleep(hold)
    zrcp(sock, "set-ui-io-ports " + matrix_hex([]))
    time.sleep(gap)


def type_text(zrcp, sock, text, hold=0.25, gap=0.25):
    """Type lowercase letters, digits and space one key at a time."""
    for ch in text:
        press(zrcp, sock, "SPACE" if ch == " " else ch, hold, gap)
