"""List a Samba share from inside its own server, as a guest or as someone.

Uses the Python library that comes with Samba, so the machine needs no separate client.
"""

from __future__ import annotations

import shlex

_LIST = r"""
import sys
from samba.credentials import DONT_USE_KERBEROS, Credentials
from samba.param import LoadParm
from samba.samba3 import libsmb_samba_internal as libsmb
from samba.samba3 import param as s3param
share, account, secret = sys.argv[1:4]
lp = s3param.get_context()
lp.load("/etc/samba/smb.conf")
creds = Credentials()
creds.guess(LoadParm())
creds.set_kerberos_state(DONT_USE_KERBEROS)
if account:
    domain, _, user = account.rpartition("\\")
    creds.set_domain(domain)
    creds.set_username(user)
    creds.set_password(secret)
else:
    creds.set_anonymous()
try:
    libsmb.Conn("127.0.0.1", share, lp, creds).list("\\")
except Exception:
    sys.exit(1)
"""


def list_share(label: str, share: str, account: str = "", secret: str = "") -> str:
    """A shell line that prints ``<label>=0`` when the share can be listed, ``<label>=1`` when not.

    Prints nothing when the library is missing, so that reads as "could not check".
    """
    args = " ".join(shlex.quote(v) for v in (share, account, secret))
    return (
        "python3 -c 'import samba.samba3' 2>/dev/null && { "
        f'python3 -c {shlex.quote(_LIST)} {args} >/dev/null 2>&1; echo "{label}=$?"; }}'
    )
