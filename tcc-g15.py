# (c) github.com/AlexIII
# GPLv3

import sys
import traceback
import os
from GUI.AppGUI import runApp, errorExit
# from pyuac import main_requires_admin

LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'error.log')

def _log(msg: str) -> None:
    try:
        with open(LOG_PATH, 'a', encoding='utf-8') as f:
            f.write(msg + '\n')
    except Exception:
        pass

def createAppLockFile():
    # works for windows only
    import tempfile
    import os
    basename = (
        os.path.splitext(os.path.abspath(sys.argv[0]))[0]
            .replace("/", "-").replace(":", "").replace("\\", "-")
            + ".lock"
    )
    lockfile = os.path.normpath(tempfile.gettempdir() + "/" + basename)
    if os.path.exists(lockfile):
        os.unlink(lockfile)
    os.open(lockfile, os.O_CREAT | os.O_EXCL | os.O_RDWR)
        

# @main_requires_admin
def main():
    try:
        createAppLockFile()
    except Exception:
        _log(traceback.format_exc())
        errorExit("Another instance of this app is already running")
        return 1
    startMinimized = "--minimized" in sys.argv
    try:
        return runApp(startMinimized)
    except SystemExit:
        raise
    except Exception:
        _log('--- crash ---\n' + traceback.format_exc())
        raise

if __name__ == "__main__":
    print("Starting")
    _log('=== start ===')
    try:
        sys.exit(main())
    except Exception:
        _log('=== fatal ===\n' + traceback.format_exc())
        raise
