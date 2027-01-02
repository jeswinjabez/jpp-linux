"""Chromium trusts only its own list of certificate authorities, and not the ones that this server was told to trust: the
authority of a company, whose network looks into every connection, or one that j++ made for the local network. This writes
them into the small database that Chromium reads too.

It runs as a program of its own (python3 -I nss.py FOLDER, with the certificates on its input), because the library can only
be used once in a program, and as the person that Chromium runs as. Only what Chromium brings along is needed for it.
"""
import base64
import ctypes
import glob
import os
import re
import sys

ALL = "/etc/ssl/certs/ca-certificates.crt"                  # what this server trusts
USUAL = "/usr/share/ca-certificates/**/*.crt"               # what Debian itself brings: Chromium has its own list of those
ONE = re.compile(r"-----BEGIN CERTIFICATE-----(.+?)-----END CERTIFICATE-----", re.S)


def read(path):
    try:
        with open(path, encoding="ascii", errors="replace") as f:
            return ["".join(c.split()) for c in ONE.findall(f.read())]
    except OSError:
        return []


def own(everything=ALL, usual=USUAL):
    """The authorities that somebody added to this server, as lines of text."""
    found = read(everything)
    if not found:
        return []
    debian = {c for path in glob.glob(usual, recursive=True) for c in read(path)}
    return [c for c in dict.fromkeys(found) if c not in debian] if debian else []


class Item(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_int), ("data", ctypes.c_char_p), ("size", ctypes.c_uint)]


class Trust(ctypes.Structure):
    _fields_ = [("websites", ctypes.c_uint), ("mail", ctypes.c_uint), ("programs", ctypes.c_uint)]


def write(folder, certificates):
    nss = ctypes.CDLL("libnss3.so")
    for name in ("PK11_GetInternalKeySlot", "CERT_NewTempCertificate", "CERT_GetDefaultCertDB"):
        getattr(nss, name).restype = ctypes.c_void_p
    if nss.NSS_InitReadWrite(b"sql:" + os.fsencode(folder)):
        raise OSError("the database can't be opened")
    slot = ctypes.c_void_p(nss.PK11_GetInternalKeySlot())
    if nss.PK11_NeedUserInit(slot):
        nss.PK11_InitPin(slot, None, b"")
    trust, many = Trust(1 << 3 | 1 << 4, 0, 0), 0           # an authority, and a trusted one: for websites only
    for n, text in enumerate(certificates):
        try:
            der = base64.b64decode(text, validate=True)
        except ValueError:
            continue
        one = ctypes.c_void_p(nss.CERT_NewTempCertificate(ctypes.c_void_p(nss.CERT_GetDefaultCertDB()), ctypes.byref(Item(0, der, len(der))), None, 0, 1))
        if one and not nss.PK11_ImportCert(slot, one, ctypes.c_ulong(0), f"j++ {n}".encode(), 0):
            many += not nss.CERT_ChangeCertTrust(ctypes.c_void_p(nss.CERT_GetDefaultCertDB()), one, ctypes.byref(trust))
    nss.NSS_Shutdown()
    return many


if __name__ == "__main__":
    os.umask(0o077)
    os.makedirs(sys.argv[1], exist_ok=True)
    print(write(sys.argv[1], sys.stdin.read().split()))
