# -*- coding: utf-8 -*-
"""Einstieg für das Programm-Addon, die Einstellungen und RunScript-Befehle."""
import sys

from resources.lib import menu

if __name__ == '__main__':
    menu.main(sys.argv[1:])
