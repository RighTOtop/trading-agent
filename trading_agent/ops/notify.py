"""Tell the owner something needs attention: a Windows toast, or a line on stderr elsewhere.

Notifications are local to the machine. Nothing in this project sends email,
chat messages or anything else off the device.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys

from .. import settings

# Notifications are for runs nobody is watching. A command a person runs by hand (the eval suite, CI) sets this
# and reads the failure in the output instead: no pop-up, and no message box waiting for a click.
QUIET = bool(os.environ.get("TRADING_AGENT_QUIET"))

_TOAST_PS = """
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$x = New-Object Windows.Data.Xml.Dom.XmlDocument
$x.LoadXml('<toast duration="long" scenario="reminder"{launch}><visual><binding template="ToastGeneric"><text>{title}</text><text>{body}</text></binding></visual><actions><action content="OK" arguments="ok" activationType="system"/></actions></toast>')
$id = '{{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show([Windows.UI.Notifications.ToastNotification]::new($x))
"""


def _xml(s: str) -> str:
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&apos;"))


def toast(title: str, body: str, open_path: str | None = None) -> None:
    """Show a notification; clicking it opens `open_path` (a local file) if given."""
    if os.name != "nt" or QUIET:
        print(f"[notify] {title}: {body}", file=sys.stderr)
        return
    launch = ""
    if open_path:
        launch = ' activationType="protocol" launch="file:///{}"'.format(_xml(open_path.replace("\\", "/")))
    ps = _TOAST_PS.format(title=_xml(title), body=_xml(body), launch=launch)
    r = subprocess.run(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                       capture_output=True, text=True, creationflags=0x08000000)
    if r.returncode != 0:                         # toast failed: fall back to a message box
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, body, title, 0x40 | 0x40000)


def opend_up(host: str | None = None, port: int | None = None) -> bool:
    """Is moomoo OpenD listening? Checks the port only; never touches an account."""
    s = socket.socket()
    s.settimeout(2)
    try:
        return s.connect_ex((host or settings.OPEND_HOST, port or settings.OPEND_PORT)) == 0
    finally:
        s.close()
