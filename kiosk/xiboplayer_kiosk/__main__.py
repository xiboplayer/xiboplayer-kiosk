"""Entry-point for `python3 -m xiboplayer_kiosk`.

Parses a ``--mode`` flag selecting which flow to present:
- ``first-boot`` (default): Welcome splash → Main menu → dispatches to pickers
- ``reconfigure``: Reconfigure menu (Ctrl+R entry after first-boot is done)

With ``--panel`` the window opens at one of its panels. ``--assistant`` is
another window, to add content to the screen and to check it (Ctrl+N); what
follows it are the options of the assistant.

The shell wrappers ``/usr/share/xiboplayer-kiosk/xibo-first-boot``,
``xibo-reconfigure`` and ``xibo-assistant`` invoke this module.
"""

import argparse
import sys

from . import i18n


def main() -> int:
    """Build argument parser, run the Adw.Application, return exit code."""
    if sys.argv[1:2] == ["--assistant"]:
        i18n.setup()  # GTK takes its language when it starts
        from .assistant.app import AssistantApp
        return AssistantApp().run(["xibo-assistant", *sys.argv[2:]])

    from .app import PANELS, KioskApp
    parser = argparse.ArgumentParser(
        prog="xiboplayer-kiosk-wizard",
        description="xiboplayer kiosk first-boot and reconfigure wizard.",
    )
    parser.add_argument(
        "--mode",
        choices=["first-boot", "reconfigure"],
        default="first-boot",
        help="Which flow to present.",
    )
    parser.add_argument("--panel", choices=sorted(PANELS), default="", help="Open the window at this panel.")
    args = parser.parse_args()

    app = KioskApp(mode=args.mode, panel=args.panel)
    return app.run([])


if __name__ == "__main__":
    sys.exit(main())
