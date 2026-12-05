import os
import secrets
import subprocess
from pathlib import Path

from sync import derive
from windows import read_key, write_key

directory = Path(os.environ["LOCALAPPDATA"]) / "Focus Tracker"
directory.mkdir(parents=True, exist_ok=True)
existing = read_key(directory)
key = existing or secrets.token_urlsafe(32)
signer = derive("signing", key).hex()
remote = ("umask 077; install -d -m 700 /etc/focus-tracker; "
          "if test -e /etc/focus-tracker/production.env; then "
          "cmp -s /etc/focus-tracker/production.env -; else "
          "cat > /etc/focus-tracker/production.env; fi")
subprocess.run(["ssh", "-o", "BatchMode=yes", "amirhossein-danesh", remote],
               input=f"FOCUS_SIGNING_KEY={signer}\n".encode(), check=True)
if not existing:
    write_key(directory, key)
print("Focus Tracker signing configuration verified on Windows and server.")
