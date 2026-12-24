"""The macOS side of the tools.

The rest of the program talks to `win32`, `uia`, `system`, `files`, `pixels` and `recorder`: on a Mac those modules take their
functions from here, with the same names and the same answers. All coordinates are points from the top left corner of the main
screen, which is what the Accessibility API and the mouse use; screenshots are reduced to the same measure.
"""
