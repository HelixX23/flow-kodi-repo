# -*- coding: utf-8 -*-
"""Einstieg für das Menü und für RunScript-Befehle."""
import sys

from resources.lib import menu, screen

if __name__ == '__main__':
    screen.while_enabled(lambda: menu.main(sys.argv[1:]))
