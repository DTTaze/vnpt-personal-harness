"""Assemble the executable remote screen helper."""

from personal_harness.desktop.screen_program import (
    actions,
    browser_labels,
    capture,
    controls,
)

REMOTE_PROGRAM = capture.SOURCE + browser_labels.SOURCE + controls.SOURCE + actions.SOURCE
