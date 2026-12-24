"""Entry point for MD's embedded Python. Safe to run again to reconnect."""
from pathlib import Path
import builtins
import sys


def start(root):
    old = getattr(builtins, "_md_atelier_host", None)
    if old:
        if old.busy:
            raise RuntimeError("MD Atelier is still processing a request")
        if getattr(getattr(old.service, "animation", None), "active", None):
            raise RuntimeError("Finish or cancel the animation recording before reconnecting")
        old.stop()
    # Reload our own modules only, on an explicit click in the plug-in menu.
    for name in tuple(sys.modules):
        if name == "mdatelier" or name.startswith("mdatelier."):
            del sys.modules[name]
    sys.path.insert(0, str(Path(root) / "apps" / "md"))
    try:
        from mdatelier.host import Host
        from mdatelier.native import Native
        from mdatelier.service import Service
        host = Host(Path(root), Service(Path(root), Native()))
        builtins._md_atelier_host = host
        host.start()
        print("MD Atelier connected:", host.session)
    finally:
        sys.path.pop(0)
