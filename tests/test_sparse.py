"""Sparse Switch NCAs (a base game packaged without the data its update replaces), with made-up packages."""

import hashlib
import struct

import pytest

from romtools import converter as cv
from romtools import packages as pk

pytest.importorskip("cryptography")
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes  # noqa: E402

HK, KAK, KEY = bytes(range(32)), b"K" * 16, b"C" * 16
GAME, UPD = "0100ABCD00010000", "0100ABCD00010800"
START, SIZE = 0x4000, 0x10000             # the RomFS section in its normal layout
PLAIN = bytes((i * 7 + i // 251) & 0xFF for i in range(SIZE))
BLOCKS = [(0, 0x2000, None), (0x2000, 0x8000, 0), (0x8000, 0xC000, None), (0xC000, SIZE, 0x6000)]


def ctr(data, offset, upper):
    iv = upper[::-1] + (offset >> 4).to_bytes(8, "big")
    return Cipher(algorithms.AES(KEY), modes.CTR(iv)).encryptor().update(data)


def tree(entries, end):
    node = struct.pack("<IIQ", 0, 1, end).ljust(0x4000, b"\0")
    return node + (struct.pack("<IIQ", 0, len(entries), end)
                   + b"".join(struct.pack("<QQI", *e) for e in entries)).ljust(0x4000, b"\0")


def header(sections):
    hd = bytearray(0xC00)
    hd[0x200:0x204] = b"NCA3"
    area = b"\0" * 0x20 + KEY + b"\0" * 0x10
    hd[0x300:0x340] = Cipher(algorithms.AES(KAK), modes.ECB()).encryptor().update(area)
    for i, (start, end, fsh) in enumerate(sections):
        hd[0x240 + 16 * i:0x248 + 16 * i] = struct.pack("<II", start // 0x200, end // 0x200)
        hd[0x400 + 0x200 * i:0x600 + 0x200 * i] = fsh
        hd[0x280 + 32 * i:0x2A0 + 32 * i] = hashlib.sha256(fsh).digest()
    out = b""
    for i in range(6):
        out += Cipher(algorithms.AES(HK), modes.XTS(i.to_bytes(16, "big"))).encryptor().update(
            bytes(hd[i * 0x200:(i + 1) * 0x200]))
    return out


def sparse_nca():
    upper = struct.pack("<II", 5, 9)
    whole = ctr(PLAIN, START, upper)
    stored = b"".join(whole[s:e] for s, e, at in BLOCKS if at is not None)
    phys = 0x1000
    table = tree([(s, at or 0, 0 if at is not None else 1) for s, _e, at in BLOCKS], SIZE)
    table = ctr(table, phys + len(stored), struct.pack("<II", 3 << 16, 9))
    fsh = bytearray(0x200)
    fsh[2], fsh[3], fsh[4] = 0, 3, 3
    fsh[0x140:0x148] = upper
    fsh[0x148:0x172] = struct.pack("<QQ4sIIIQH", len(stored), len(table), b"BKTR", 1, len(BLOCKS), 0, phys, 3)
    code = bytearray(0x200)                # the code: nothing of it is stored
    code[2], code[3], code[4] = 1, 2, 3
    code[0x148:0x172] = struct.pack("<QQ4sIIIQH", 0, 0, b"BKTR", 1, 0, 0, phys + len(stored) + len(table), 3)
    head = header([(0x20000, 0x24000, bytes(code)), (START, START + SIZE, bytes(fsh))])
    return head.ljust(phys, b"\0") + stored + table


def update_nca(from_base):
    """An update whose RomFS takes the given (offset, size) range from the base and the rest from itself."""
    at, size = from_base
    upper = struct.pack("<II", 1, 9)
    table = ctr(tree([(0, at, 0), (size, 0, 1)], SIZE), START, upper)
    fsh = bytearray(0x200)
    fsh[2], fsh[3], fsh[4] = 0, 3, 4
    fsh[0x100:0x11C] = struct.pack("<QQ4sII", 0, len(table), b"BKTR", 1, 2)
    fsh[0x140:0x148] = upper
    return header([(START, START + len(table), bytes(fsh))]).ljust(START, b"\0") + table


def nsp(path, kind, tid, nca):
    xml = (f"<ContentMeta><Type>{kind}</Type><Id>0x{tid.lower()}</Id><Version>0</Version><Content><Type>Program</Type>"
           f"<Id>{'a' * 32}</Id></Content></ContentMeta>").encode()
    files = {"a" * 32 + ".nca": nca, "x.cnmt.xml": xml}
    names = b"".join(n.encode() + b"\0" for n in files)
    ents, off, no = b"", 0, 0
    for n, d in files.items():
        ents += struct.pack("<QQII", off, len(d), no, 0)
        off, no = off + len(d), no + len(n) + 1
    path.write_bytes(b"PFS0" + struct.pack("<III", len(files), len(names), 0) + ents + names + b"".join(files.values()))
    return path, "a" * 32 + ".nca"


@pytest.fixture
def keys(tmp_path):
    f = tmp_path / "prod.keys"
    f.write_text(f"header_key = {HK.hex()}\nkey_area_key_application_00 = {KAK.hex()}\n")
    return f


def test_sparse_nca_gets_its_normal_layout_back(tmp_path, keys):
    base = nsp(tmp_path / "g.nsp", "Application", GAME, sparse_nca())
    before = base[0].read_bytes()
    assert pk.nca_is_sparse(*base, keys)
    out = tmp_path / "out.nca"
    seen = []
    pk.copy_sparse_nca(*base, keys, out, progress=lambda d, t: seen.append((d, t)))
    assert seen[-1] == (0xA000, 0xA000) and base[0].read_bytes() == before
    again = nsp(tmp_path / "dense.nsp", "Application", GAME, out.read_bytes())
    assert not pk.nca_is_sparse(*again, keys)
    c = pk._Container(again[0])
    try:
        n = pk._Nca(c, again[1], pk._Keys(keys, None))
        assert n.section(0)[:2] == (0, 0)                     # nothing stored: left out
        start, end, fsh = n.section(1)
        assert (start, end) == (START, START + SIZE)
        assert hashlib.sha256(fsh).digest() == n.hd[0x2A0:0x2C0]
        assert struct.unpack("<Q", n.hd[0x208:0x210])[0] == out.stat().st_size
        for s, e, at in BLOCKS:
            if at is not None:
                assert n.read_section(1, s, e - s) == PLAIN[s:e]
    finally:
        c.close()


def test_update_must_fill_what_the_base_leaves_out(tmp_path, keys):
    base = nsp(tmp_path / "g.nsp", "Application", GAME, sparse_nca())
    pk.check_update_fills(base, nsp(tmp_path / "ok.nsp", "Patch", UPD, update_nca((0x2000, 0x6000))), keys)
    with pytest.raises(pk.PackageError, match="doesn't belong"):
        pk.check_update_fills(base, nsp(tmp_path / "no.nsp", "Patch", UPD, update_nca((0x2000, 0x7000))), keys)


def test_sparse_base_alone_is_skipped_with_the_reason(tmp_path, keys):
    lib = tmp_path / "lib" / "game"
    lib.mkdir(parents=True)
    game, _ = nsp(lib / "g.nsp", "Application", GAME, sparse_nca())
    opts = cv.Options(switch_keys=str(keys))
    job = cv.plan_switch_fs([game], opts)[0]
    assert job.status == "Skipped" and "sparse" in job.message
    nsp(lib / "u.nsp", "Patch", UPD, update_nca((0x2000, 0x6000)))
    assert cv.plan_switch_fs([game], opts)[0].status == "Queued"
