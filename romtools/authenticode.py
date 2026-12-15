"""Is a Windows program signed, by whom, and is it unchanged since? (Authenticode, read-only, pure Python.)

Checks the three things a valid signature means:
  1. the hash of the program (everything but the signature itself) is the one that was signed,
  2. the signed data's hash is in the signature's authenticated attributes, and
  3. the RSA signature over those attributes is made by the key in the signer's certificate.

It does not check the certificate chain against a certificate authority (there's no CA store to rely on in every
build): the signer's name is reported as written in its certificate, with the name of the authority that issued it.
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass
from pathlib import Path

VALID, INVALID, UNSIGNED, UNKNOWN = "valid", "invalid", "unsigned", "unknown"

_HASHES = {  # DER of the algorithm OIDs -> hashlib name
    "1.3.14.3.2.26": "sha1", "2.16.840.1.101.3.4.2.1": "sha256", "2.16.840.1.101.3.4.2.2": "sha384",
    "2.16.840.1.101.3.4.2.3": "sha512", "1.2.840.113549.2.5": "md5",
}
_MESSAGE_DIGEST = "1.2.840.113549.1.9.4"
_SIGNING_TIME = "1.2.840.113549.1.9.5"
_RSA = "1.2.840.113549.1.1.1"
_CN, _O = "2.5.4.3", "2.5.4.10"


@dataclass
class Signature:
    state: str            # valid / invalid / unsigned / unknown
    note: str = ""
    signer: str = ""      # organisation (or common name) of the signing certificate
    issuer: str = ""      # who issued that certificate
    when: str = ""        # time stamp, "YYYY-MM-DD" when known


# ------------------------------------------------------------------ minimal DER reading

class _Bad(ValueError):
    pass


def _tlv(b: bytes, pos: int) -> tuple[int, int, int]:
    """(tag, start of content, end of content) of the element at pos."""
    if pos + 2 > len(b):
        raise _Bad("truncated")
    tag, ln = b[pos], b[pos + 1]
    pos += 2
    if ln & 0x80:
        n = ln & 0x7F
        if n == 0 or n > 4 or pos + n > len(b):
            raise _Bad("bad length")
        ln = int.from_bytes(b[pos:pos + n], "big")
        pos += n
    if pos + ln > len(b):
        raise _Bad("truncated")
    return tag, pos, pos + ln


def _children(b: bytes, start: int, end: int) -> list[tuple[int, int, int, int]]:
    """[(tag, header start, content start, content end)] of a constructed element's content."""
    out, pos = [], start
    while pos < end:
        tag, s, e = _tlv(b, pos)
        out.append((tag, pos, s, e))
        pos = e
    return out


def _oid(b: bytes) -> str:
    if not b:
        return ""
    parts = [b[0] // 40, b[0] % 40]
    v = 0
    for x in b[1:]:
        v = (v << 7) | (x & 0x7F)
        if not x & 0x80:
            parts.append(v)
            v = 0
    return ".".join(map(str, parts))


def _name(b: bytes, s: int, e: int) -> dict[str, str]:
    """An X.501 Name -> {oid: value}."""
    out = {}
    for _t, _h, rs, re_ in _children(b, s, e):              # SET of AttributeTypeAndValue
        for _t2, _h2, as_, ae in _children(b, rs, re_):
            kids = _children(b, as_, ae)
            if len(kids) >= 2 and kids[0][0] == 0x06:
                oid = _oid(b[kids[0][2]:kids[0][3]])
                raw = b[kids[1][2]:kids[1][3]]
                out[oid] = raw.decode("utf-16-be" if kids[1][0] == 0x1E else "utf-8", "replace")
    return out


def _who(n: dict[str, str]) -> str:
    return " ".join((n.get(_O) or n.get(_CN) or "?").split())


# ------------------------------------------------------------------ the PE file

def _pe_layout(f) -> tuple[int, int, int, int]:
    """(offset of the checksum field, offset of the security directory entry, signature offset, signature size)."""
    f.seek(0)
    mz = f.read(64)
    if len(mz) < 64 or mz[:2] != b"MZ":
        raise _Bad("not a Windows program")
    pe = struct.unpack_from("<I", mz, 0x3C)[0]
    f.seek(pe)
    head = f.read(24 + 2)
    if head[:4] != b"PE\0\0":
        raise _Bad("not a Windows program")
    opt = pe + 24
    magic = struct.unpack_from("<H", head, 24)[0]
    dirs = opt + (96 if magic == 0x10B else 112 if magic == 0x20B else -1)
    if dirs < opt:
        raise _Bad("unknown program format")
    sec_entry = dirs + 4 * 8
    f.seek(sec_entry)
    va, size = struct.unpack("<II", f.read(8))
    return opt + 64, sec_entry, va, size


def _pe_hash(f, algo: str, layout: tuple[int, int, int, int], file_size: int) -> bytes:
    cs, sec_entry, va, size = layout
    h = hashlib.new(algo)

    def feed(start: int, end: int):
        f.seek(start)
        left = end - start
        while left > 0:
            chunk = f.read(min(left, 8 << 20))
            if not chunk:
                break
            h.update(chunk)
            left -= len(chunk)
    feed(0, cs)
    feed(cs + 4, sec_entry)
    feed(sec_entry + 8, va)
    feed(va + size, file_size)
    return h.digest()


# ------------------------------------------------------------------ the check

def verify(path: Path) -> Signature:
    path = Path(path)
    try:
        with open(path, "rb") as f:
            size = path.stat().st_size
            layout = _pe_layout(f)
            _cs, _se, va, ln = layout
            if not va or not ln:
                return Signature(UNSIGNED, "the program has no digital signature")
            if va + ln > size:
                return Signature(INVALID, "the signature lies past the end of the file (the file is cut short)")
            f.seek(va)
            wlen, _rev, wtype = struct.unpack("<IHH", f.read(8))
            if wtype != 2:
                return Signature(UNKNOWN, "a kind of signature this check doesn't read")
            blob = f.read(wlen - 8)
            return _check(f, blob, layout, size)
    except _Bad as exc:
        return Signature(UNKNOWN, f"couldn't read the signature: {exc}")
    except OSError as exc:
        return Signature(UNKNOWN, f"couldn't read the file: {exc}")


def _check(f, b: bytes, layout, file_size: int) -> Signature:
    _t, s, e = _tlv(b, 0)                                   # ContentInfo
    ci = _children(b, s, e)
    if len(ci) < 2 or _oid(b[ci[0][2]:ci[0][3]]) != "1.2.840.113549.1.7.2":
        raise _Bad("not a PKCS#7 signature")
    _t, s, e = _tlv(b, ci[1][2])                            # [0] -> SignedData
    sd = _children(b, s, e)
    content = sd[2]                                         # contentInfo (SpcIndirectDataContent)
    certs = next((c for c in sd[3:] if c[0] == 0xA0), None)
    signer_infos = sd[-1]
    # what was signed: SpcIndirectDataContent = SEQ { SpcAttributeTypeAndOptionalValue, DigestInfo }
    cc = _children(b, content[2], content[3])
    _t, spc_cs, spc_ce = _tlv(b, cc[1][2])                  # [0] EXPLICIT -> SpcIndirectDataContent
    spc = _children(b, spc_cs, spc_ce)
    di = _children(b, spc[1][2], spc[1][3])
    alg = _children(b, di[0][2], di[0][3])
    pe_algo = _HASHES.get(_oid(b[alg[0][2]:alg[0][3]]))
    signed_pe_hash = b[di[1][2]:di[1][3]]
    if not pe_algo:
        return Signature(UNKNOWN, "an unknown hash algorithm")
    # the signer
    si = _children(b, signer_infos[2], signer_infos[3])[0]
    sik = _children(b, si[2], si[3])
    ias = _children(b, sik[1][2], sik[1][3])                # issuerAndSerialNumber
    issuer_der, serial = b[ias[0][1]:ias[0][3]], b[ias[1][2]:ias[1][3]]
    dig_alg = _HASHES.get(_oid(b[_children(b, sik[2][2], sik[2][3])[0][2]:_children(b, sik[2][2], sik[2][3])[0][3]]))
    attrs = next((k for k in sik[3:] if k[0] == 0xA0), None)
    enc_digest = next(k for k in sik[3:] if k[0] == 0x04)
    unauth = next((k for k in sik[3:] if k[0] == 0xA1), None)
    if attrs is None or not dig_alg:
        return Signature(UNKNOWN, "a signature without signed attributes")
    msg_digest, when = None, ""
    for _t, _h, a_s, a_e in _children(b, attrs[2], attrs[3]):
        kids = _children(b, a_s, a_e)
        oid = _oid(b[kids[0][2]:kids[0][3]])
        val = _children(b, kids[1][2], kids[1][3])[0]
        if oid == _MESSAGE_DIGEST:
            msg_digest = b[val[2]:val[3]]
        elif oid == _SIGNING_TIME:
            when = _time(b[val[2]:val[3]], val[0])
    if not when and unauth is not None:                     # the time stamp's own signing time
        when = _first_time(b, unauth[2], unauth[3])
    # the signer's certificate
    cert = None
    if certs is not None:
        for c in _children(b, certs[2], certs[3]):
            if c[0] != 0x30:
                continue
            tbs = _children(b, *_tlv(b, c[2])[1:])
            off = 1 if tbs[0][0] == 0xA0 else 0
            if b[tbs[off][2]:tbs[off][3]] == serial and b[tbs[off + 2][1]:tbs[off + 2][3]] == issuer_der:
                cert = (tbs, off)
                break
    if cert is None:
        return Signature(UNKNOWN, "the signer's certificate isn't in the file")
    tbs, off = cert
    subject = _who(_name(b, tbs[off + 4][2], tbs[off + 4][3]))
    issuer = _who(_name(b, tbs[off + 2][2], tbs[off + 2][3]))
    spki = _children(b, tbs[off + 5][2], tbs[off + 5][3])
    key_alg = _oid(b[_children(b, spki[0][2], spki[0][3])[0][2]:_children(b, spki[0][2], spki[0][3])[0][3]])
    if key_alg != _RSA:
        return Signature(UNKNOWN, "a non-RSA signature (not checked)", subject, issuer, when)
    bits = b[spki[1][2] + 1:spki[1][3]]                     # BIT STRING without its unused-bits byte
    _t, ks, ke = _tlv(bits, 0)
    nk = _children(bits, ks, ke)
    n = int.from_bytes(bits[nk[0][2]:nk[0][3]], "big")
    exp = int.from_bytes(bits[nk[1][2]:nk[1][3]], "big")
    sig = Signature(VALID, "", subject, issuer, when)
    # 1. the program
    actual = _pe_hash(f, pe_algo, layout, file_size)
    if actual != signed_pe_hash:
        sig.state, sig.note = INVALID, "the program was changed after it was signed (its hash differs from the signed one)"
        return sig
    # 2. the signed content's hash in the attributes (Authenticode hashes the content without its outer tag)
    if msg_digest != hashlib.new(dig_alg, b[spc_cs:spc_ce]).digest():
        sig.state, sig.note = INVALID, "the signed data doesn't match its signature's attributes"
        return sig
    # 3. the RSA signature over the attributes, as a SET (tag 0x31 instead of [0])
    signed_attrs = b"\x31" + b[attrs[1] + 1:attrs[3]]
    want = hashlib.new(dig_alg, signed_attrs).digest()
    s_int = int.from_bytes(b[enc_digest[2]:enc_digest[3]], "big")
    k = (n.bit_length() + 7) // 8
    em = pow(s_int, exp, n).to_bytes(k, "big")
    if not (em[:2] == b"\x00\x01" and b"\x00" in em[2:]):
        sig.state, sig.note = INVALID, "the signature doesn't decrypt with the signer's key"
        return sig
    pad_end = em.index(b"\x00", 2)
    if set(em[2:pad_end]) != {0xFF}:
        sig.state, sig.note = INVALID, "the signature doesn't decrypt with the signer's key"
        return sig
    if not em.endswith(want):
        sig.state, sig.note = INVALID, "the signature was made over other data"
        return sig
    sig.note = f"signed by {subject} (certificate from {issuer})"
    return sig


def _time(raw: bytes, tag: int) -> str:
    t = raw.decode("ascii", "replace")
    if tag == 0x17 and len(t) >= 6:              # UTCTime YYMMDD…
        y = int(t[:2])
        return f"{1900 + y if y >= 50 else 2000 + y}-{t[2:4]}-{t[4:6]}"
    if tag == 0x18 and len(t) >= 8:              # GeneralizedTime YYYYMMDD…
        return f"{t[:4]}-{t[4:6]}-{t[6:8]}"
    return ""


def _first_time(b: bytes, s: int, e: int, depth: int = 0) -> str:
    """The first UTCTime / GeneralizedTime inside an element (a time stamp's signing time, or its TSTInfo's genTime,
    which is inside an OCTET STRING)."""
    if depth > 12:
        return ""
    try:
        for tag, _h, cs, ce in _children(b, s, e):
            if tag in (0x17, 0x18):
                return _time(b[cs:ce], tag)
            if tag & 0x20 or tag == 0x04:            # constructed, or an OCTET STRING that may hold DER
                found = _first_time(b, cs, ce, depth + 1)
                if found:
                    return found
    except _Bad:
        return ""
    return ""
