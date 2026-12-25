#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
State of Decay 2 TEXT TOOL - Flego (Unreal Engine 4.13 | custom .pak 0x00010003)

100% cisty Python lokalizacny nastroj (bez externych binariiek a DLL):
  - Orientuje sa vylucne v priecinku, v ktorom sa nachadza (a v jeho podpriecinkoch).
  - 1. spustenie (ked neexistuju ORIGINAL.TXT a PREKLAD.TXT):
      Extrahuje a deduplikuje vsetky herne texty z Localization/**/<lang>/*.locres
      do ORIGINAL.TXT a PREKLAD.TXT (UTF-8, prisne 1 riadok = 1 text).
  - 2. spustenie (ked existuju ORIGINAL.TXT a PREKLAD.TXT):
      Importuje prelozene texty, automaticky opravi UI fonty na 40/40 SK+CZ diakritiky
      a zabali vsetko do z_StateOfDecay2_SK_P.pak priamo do Saved\Paks hry
      (Xbox Game Pass / MS Store aj Steam / Epic / PC).
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import os
import pathlib
import re
import shutil
import stat
import struct
import sys
import tempfile
import time
import zlib
from collections import Counter, deque
from typing import Callable, Dict, List, NamedTuple, Optional, Tuple

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

APP_TITLE = "State of Decay 2 TEXT TOOL - Flego"
APP_VERSION = "1.0"
PATCH_PAK_NAME = "z_StateOfDecay2_SK_P.pak"
DEFAULT_LANG = "en-US"

ORIGINAL_FILENAME = "ORIGINAL.TXT"
PREKLAD_FILENAME = "PREKLAD.TXT"
SHARE_DIR_NAME = "BALICEK_NA_ZDIELANIE"

PAK_MAGIC = 0x5A6F12E1
PAK_VERSION_SOD2 = 0x00010003
UE_BULK_MAGIC = 0x9E2A83C1
UE_BULK_MAX_CHUNK = 0x20000

LOCRES_COMPACT_MAGIC = bytes.fromhex("0e147475674a03fc4a15909dc3377f1b")

SK_CZ_CHARS = "áäčďéěíĺľňóôŕřšťúůýžÁÄČĎÉĚÍĹĽŇÓÔŔŘŠŤÚŮÝŽ"
PLACEHOLDER_RE = re.compile(r"\{[^{}]+\}|<[^>]+>")

FONT_DIR_PREFIX = "StateOfDecay2/Content/UI/common_art_assets/source/fonts/"
ROBOTO_REG_VFS = "Engine/Content/Slate/Fonts/Roboto-Regular.ttf"
ROBOTO_BOLD_VFS = "Engine/Content/Slate/Fonts/Roboto-Bold.ttf"

SKIP_SCAN_DIRS = frozenset({
    "engine",
    "shaders",
    "resources",
    "binaries",
    "tool_source",
    "balicek_na_zdielanie",
    ".git",
    "__pycache__",
})

# ---------------------------------------------------------------------------
# Console helpers
# ---------------------------------------------------------------------------

_ANSI_ENABLED = False


def enable_windows_ansi() -> None:
    global _ANSI_ENABLED
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if os.name != "nt":
        _ANSI_ENABLED = True
        return
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)
            _ANSI_ENABLED = True
    except Exception:
        _ANSI_ENABLED = False


def _c(code: str, text: str) -> str:
    if not _ANSI_ENABLED or not sys.stdout.isatty():
        return text
    return f"\033[{code}m{text}\033[0m"


def info(msg: str) -> None:
    print(f"{_c('36', '[*]')} {msg}")


def ok(msg: str) -> None:
    print(f"{_c('32', '[OK]')} {msg}")


def warn(msg: str) -> None:
    print(f"{_c('33', '[!]')} {msg}")


def err(msg: str) -> None:
    print(f"{_c('31', '[CHYBA]')} {msg}")


def print_banner() -> None:
    line = "=" * 74
    print(_c("36", line))
    print(_c("1;37", f"  {APP_TITLE}  (v{APP_VERSION} | UE 4.13)"))
    print(_c("90", "  Lokalizačný nástroj + automatická oprava SK+CZ fontov (Xbox aj Steam)"))
    print(_c("36", line))
    print()


def get_app_dir() -> pathlib.Path:
    if getattr(sys, "frozen", False):
        return pathlib.Path(sys.executable).resolve().parent
    return pathlib.Path(__file__).resolve().parent


def natural_sort_key(s: str) -> Tuple:
    parts = re.split(r"(\d+)", s.replace("\\", "/").lower())
    return tuple(int(p) if p.isdigit() else p for p in parts)


# ---------------------------------------------------------------------------
# Local-folder orientation & Platform / Saved\Paks detection
# ---------------------------------------------------------------------------

def is_base_game_pak(file_path: pathlib.Path) -> bool:
    if not file_path.is_file() or file_path.suffix.lower() != ".pak":
        return False
    stem = file_path.stem.lower()
    if stem.startswith("z_"):
        return False
    if stem.startswith("pakchunk"):
        return True
    if stem.endswith("_p") and not stem.endswith("-uwp_p"):
        return False
    return True


def is_valid_paks_dir(path: pathlib.Path) -> bool:
    if not path.is_dir():
        return False
    for f in path.glob("*.pak"):
        if is_base_game_pak(f) and f.stem.lower().startswith("pakchunk"):
            return True
    return False


def resolve_paks_dir(candidate: pathlib.Path, max_depth: int = 5) -> Optional[pathlib.Path]:
    """
    Locate State of Decay 2's Paks directory strictly inside `candidate` and its subfolders.
    Never searches other drives or registry.
    """
    cleaned = str(candidate).strip().strip('"').strip("'").strip("<>").strip()
    if not cleaned:
        return None
    cand_path = pathlib.Path(cleaned)
    try:
        p = cand_path.expanduser().resolve()
    except OSError:
        p = cand_path
    if not p.is_dir():
        return None

    subpaths = [
        p,
        p / "Paks",
        p / "Content" / "Paks",
        p / "StateOfDecay2" / "Content" / "Paks",
        p / "Content" / "StateOfDecay2" / "Content" / "Paks",
    ]
    for sub in subpaths:
        if is_valid_paks_dir(sub):
            return sub

    queue = deque([(p, 0)])
    while queue:
        cur, depth = queue.popleft()
        if depth >= max_depth:
            continue
        try:
            children = sorted(
                (c for c in cur.iterdir() if c.is_dir()),
                key=lambda d: d.name.lower(),
            )
        except OSError:
            continue
        for child in children:
            if child.name.lower() in SKIP_SCAN_DIRS:
                continue
            if is_valid_paks_dir(child):
                return child
            queue.append((child, depth + 1))
    return None


def detect_platform(paks_dir: pathlib.Path) -> str:
    low = str(paks_dir).lower()
    if "xboxgames" in low or "xgames" in low:
        return "Xbox Game Pass / MS Store"
    for anc in list(paks_dir.parents)[:4]:
        if (anc / "MicrosoftGame.config").is_file() or (anc / "appxmanifest.xml").is_file():
            return "Xbox Game Pass / MS Store"
    for f in paks_dir.glob("*-UWP_P.pak"):
        if f.is_file():
            return "Xbox Game Pass / MS Store"
    return "Steam / Epic / PC"


def get_install_dirs(
    paks_dir: pathlib.Path, explicit_install_dir: Optional[str] = None
) -> List[pathlib.Path]:
    if explicit_install_dir:
        cleaned = explicit_install_dir.strip().strip('"').strip("'").strip("<>").strip()
        return [pathlib.Path(cleaned).expanduser().resolve()]

    local_app_data = os.environ.get("LOCALAPPDATA", "")
    if not local_app_data:
        return []
    lad = pathlib.Path(local_app_data)
    standard_saved = lad / "StateOfDecay2" / "Saved" / "Paks"
    platform = detect_platform(paks_dir)
    if platform == "Xbox Game Pass / MS Store":
        ms_pkg = lad / "Packages" / "Microsoft.Dayton_8wekyb3d8bbwe"
        if ms_pkg.is_dir():
            ms_saved = ms_pkg / "LocalCache" / "Local" / "StateOfDecay2" / "Saved" / "Paks"
            return [ms_saved, standard_saved]
    return [standard_saved]


# ---------------------------------------------------------------------------
# Pure-Python LZ4 block decompressor & SoD2 UE 4.13 .pak (0x00010003) I/O
# ---------------------------------------------------------------------------

def lz4_decompress_block(src: bytes, expected_size: int) -> bytes:
    """Fast pure-Python raw LZ4 block decompressor."""
    out = bytearray()
    out_extend = out.extend
    i = 0
    n = len(src)
    while i < n:
        token = src[i]
        i += 1
        lit_len = token >> 4
        if lit_len == 15:
            while True:
                b = src[i]
                i += 1
                lit_len += b
                if b != 255:
                    break
        if lit_len:
            out_extend(src[i : i + lit_len])
            i += lit_len
        if i >= n:
            break
        offset = src[i] | (src[i + 1] << 8)
        i += 2
        if offset == 0:
            raise ValueError("Neplatný LZ4 offset 0")
        match_len = (token & 0x0F) + 4
        if match_len == 19:
            while True:
                b = src[i]
                i += 1
                match_len += b
                if b != 255:
                    break
        start = len(out) - offset
        if offset >= match_len:
            out_extend(out[start : start + match_len])
        elif offset == 1:
            out_extend(bytes((out[start],)) * match_len)
        else:
            pat = out[start:]
            full, rem = divmod(match_len, len(pat))
            if full:
                out_extend(pat * full)
            if rem:
                out_extend(pat[:rem])
    if len(out) != expected_size:
        raise ValueError(f"Chyba dekompresie LZ4: {len(out)} != {expected_size}")
    return bytes(out)


class PakEntry(NamedTuple):
    filename: str
    vfs_path: str
    offset: int
    comp_size: int
    uncomp_size: int
    comp_method: int
    sha1: bytes
    blocks: Tuple[Tuple[int, int], ...]
    flags: int
    comp_block_size: int


def normalize_vfs_path(mount_point: str, rel_path: str) -> str:
    mp = mount_point.replace("\\", "/")
    rp = rel_path.replace("\\", "/").lstrip("/")
    if mp.startswith("../../../"):
        mp = mp[len("../../../"):]
    elif mp == "../../..":
        mp = ""
    combined = (mp.strip("/") + "/" + rp) if mp.strip("/") else rp
    # Collapse any redundant slashes
    parts = [seg for seg in combined.split("/") if seg and seg != "."]
    return "/".join(parts)


def parse_pak_index(pak_path: pathlib.Path) -> Tuple[int, str, List[PakEntry]]:
    sz = pak_path.stat().st_size
    if sz < 44:
        raise ValueError(f"Neplatný .pak súbor (príliš malý): {pak_path.name}")
    with pak_path.open("rb") as fh:
        fh.seek(sz - 44)
        footer = fh.read(44)
        magic, ver, idx_off, idx_sz = struct.unpack_from("<IIQQ", footer, 0)
        if magic != PAK_MAGIC:
            raise ValueError(f"Neplatný .pak magic v {pak_path.name}: 0x{magic:08X}")
        fh.seek(idx_off)
        idx = fh.read(idx_sz)

    pos = 0
    (mp_len,) = struct.unpack_from("<i", idx, pos)
    pos += 4
    if mp_len > 0:
        mount_point = idx[pos : pos + mp_len - 1].decode("utf-8", errors="replace")
        pos += mp_len
    elif mp_len < 0:
        nchars = -mp_len
        mount_point = idx[pos : pos + nchars * 2 - 2].decode("utf-16-le")
        pos += nchars * 2
    else:
        mount_point = ""

    (num_entries,) = struct.unpack_from("<I", idx, pos)
    pos += 4

    entries: List[PakEntry] = []
    for _ in range(num_entries):
        (fn_len,) = struct.unpack_from("<i", idx, pos)
        pos += 4
        if fn_len > 0:
            fn = idx[pos : pos + fn_len - 1].decode("utf-8", errors="replace")
            pos += fn_len
        elif fn_len < 0:
            nchars = -fn_len
            fn = idx[pos : pos + nchars * 2 - 2].decode("utf-16-le")
            pos += nchars * 2
        else:
            fn = ""
        off, csz, usz, cmethod = struct.unpack_from("<QQQI", idx, pos)
        pos += 28
        sha1 = idx[pos : pos + 20]
        pos += 20
        blocks: List[Tuple[int, int]] = []
        if cmethod != 0:
            (nb,) = struct.unpack_from("<I", idx, pos)
            pos += 4
            for _ in range(nb):
                bs, be = struct.unpack_from("<QQ", idx, pos)
                pos += 16
                blocks.append((bs, be))
        flags, cbsz = struct.unpack_from("<BI", idx, pos)
        pos += 5
        vfs_path = normalize_vfs_path(mount_point, fn)
        entries.append(
            PakEntry(fn, vfs_path, off, csz, usz, cmethod, sha1, tuple(blocks), flags, cbsz)
        )
    return ver, mount_point, entries


def extract_pak_entry(pak_path: pathlib.Path, entry: PakEntry) -> bytes:
    with pak_path.open("rb") as fh:
        cm = entry.comp_method
        if cm == 0:
            fh.seek(entry.offset)
            return fh.read(entry.uncomp_size)
        if cm == 1:
            out = bytearray()
            for bs, be in entry.blocks:
                fh.seek(bs)
                out.extend(zlib.decompress(fh.read(be - bs)))
            return bytes(out)
        if cm == 259:
            out = bytearray()
            rem = entry.uncomp_size
            cbsz = entry.comp_block_size
            for bs, be in entry.blocks:
                fh.seek(bs)
                exp = min(cbsz, rem)
                out.extend(lz4_decompress_block(fh.read(be - bs), exp))
                rem -= exp
            return bytes(out)
        raise ValueError(f"Nepodporovaná metóda kompresie {cm} v {pak_path.name} ({entry.filename})")


def _pack_index_fstring(s: str) -> bytes:
    raw = s.encode("utf-8")
    return struct.pack("<i", len(raw) + 1) + raw + b"\x00"


def build_sod2_pak(files: List[Tuple[str, bytes]], out_path: pathlib.Path) -> None:
    """
    Write an uncompressed UE 4.13 State of Decay 2 .pak archive (version 0x00010003,
    mount point '../../../', NO per-file local header, exact 44-byte footer with SHA-1).
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    idx_buf = bytearray()
    idx_buf.extend(_pack_index_fstring("../../../"))
    idx_buf.extend(struct.pack("<I", len(files)))

    with out_path.open("wb") as fh:
        cur_off = 0
        for vfs_path, data in files:
            norm = vfs_path.replace("\\", "/").lstrip("/")
            sz = len(data)
            sha1 = hashlib.sha1(data).digest()
            fh.write(data)

            idx_buf.extend(_pack_index_fstring(norm))
            idx_buf.extend(struct.pack("<QQQI", cur_off, sz, sz, 0))
            idx_buf.extend(sha1)
            idx_buf.extend(struct.pack("<BI", 0, 0))
            cur_off += sz

        idx_off = cur_off
        idx_bytes = bytes(idx_buf)
        idx_sz = len(idx_bytes)
        idx_sha1 = hashlib.sha1(idx_bytes).digest()
        fh.write(idx_bytes)
        fh.write(struct.pack("<IIQQ", PAK_MAGIC, PAK_VERSION_SOD2, idx_off, idx_sz))
        fh.write(idx_sha1)


def scan_game_paks(paks_dir: pathlib.Path) -> Dict[str, Tuple[pathlib.Path, PakEntry]]:
    """
    Scan all base .pak files in natural sort order (later chunks override earlier ones).
    Returns mapping: canonical_lower_vfs_path -> (pak_path, PakEntry).
    """
    base_paks = sorted(
        (p for p in paks_dir.glob("*.pak") if is_base_game_pak(p)),
        key=lambda p: natural_sort_key(p.name),
    )
    if not base_paks:
        raise FileNotFoundError(f"V priečinku {paks_dir} sa nenašli žiadne základné .pak súbory.")
    vfs_map: Dict[str, Tuple[pathlib.Path, PakEntry]] = {}
    for pak_file in base_paks:
        _, _, entries = parse_pak_index(pak_file)
        for entry in entries:
            vfs_map[entry.vfs_path.lower()] = (pak_file, entry)
    return vfs_map


def find_game_locres_entries(
    vfs_map: Dict[str, Tuple[pathlib.Path, PakEntry]], lang: str
) -> List[Tuple[pathlib.Path, PakEntry]]:
    lang_low = lang.lower()
    hits: List[Tuple[pathlib.Path, PakEntry]] = []
    for key in sorted(vfs_map.keys()):
        if not key.endswith(".locres"):
            continue
        if not key.startswith("stateofdecay2/content/localization/"):
            continue
        parts = key.split("/")
        # e.g. stateofdecay2/content/localization/game/en-us/game.locres
        if len(parts) >= 6 and parts[-2] == lang_low:
            hits.append(vfs_map[key])
    return hits


def list_available_languages(vfs_map: Dict[str, Tuple[pathlib.Path, PakEntry]]) -> List[Tuple[str, int, int]]:
    lang_stats: Dict[str, List[int]] = {}
    for key in sorted(vfs_map.keys()):
        if not key.endswith(".locres"):
            continue
        if not key.startswith("stateofdecay2/content/localization/"):
            continue
        pak_file, entry = vfs_map[key]
        parts = entry.vfs_path.split("/")
        if len(parts) >= 6:
            lg = parts[-2]
            st = lang_stats.setdefault(lg, [0, 0])
            st[0] += 1
            st[1] += entry.uncomp_size
    return sorted(((lg, v[0], v[1]) for lg, v in lang_stats.items()), key=lambda t: t[0].lower())


# ---------------------------------------------------------------------------
# Pure-Python UE 4.13 .locres parser & writer (Legacy V0 + Compact V1/V2/V3)
# ---------------------------------------------------------------------------

def read_fstring(buf: bytes, off: int) -> Tuple[str, int]:
    (slen,) = struct.unpack_from("<i", buf, off)
    off += 4
    if slen == 0:
        return "", off
    if slen > 0:
        raw = buf[off : off + slen]
        if raw[-1:] != b"\x00":
            raise ValueError(f"Neplatný ASCII FString bez null terminátora na offsete {off - 4}")
        return raw[:-1].decode("utf-8", errors="surrogateescape"), off + slen
    nchars = -slen
    raw = buf[off : off + nchars * 2]
    if raw[-2:] != b"\x00\x00":
        raise ValueError(f"Neplatný UTF-16 FString bez null terminátora na offsete {off - 4}")
    return raw[:-2].decode("utf-16-le"), off + nchars * 2


def write_fstring(text: str) -> bytes:
    if not text:
        return struct.pack("<i", 0)
    try:
        raw = text.encode("ascii")
        return struct.pack("<i", len(raw) + 1) + raw + b"\x00"
    except UnicodeEncodeError:
        raw = text.encode("utf-16-le")
        code_units = len(raw) // 2 + 1
        return struct.pack("<i", -code_units) + raw + b"\x00\x00"


def process_locres_v0(
    data: bytes, callback: Callable[[str], str]
) -> Tuple[bytes, int, int, int, int]:
    if len(data) < 4:
        raise ValueError("Neplatný .locres súbor (príliš malý).")
    pos = 0
    (ns_cnt,) = struct.unpack_from("<I", data, pos)
    pos += 4

    out = bytearray()
    out.extend(struct.pack("<I", ns_cnt))
    total_keys = 0
    nonempty = 0
    replaced = 0

    for _ in range(ns_cnt):
        ns_start = pos
        _, pos = read_fstring(data, pos)
        out.extend(data[ns_start:pos])

        (k_cnt,) = struct.unpack_from("<I", data, pos)
        pos += 4
        out.extend(struct.pack("<I", k_cnt))

        for _ in range(k_cnt):
            k_start = pos
            _, pos = read_fstring(data, pos)
            out.extend(data[k_start:pos])

            # Preserve 4-byte source string hash
            out.extend(data[pos : pos + 4])
            pos += 4

            v_start = pos
            val, pos = read_fstring(data, pos)
            total_keys += 1
            if val:
                nonempty += 1
                new_val = callback(val)
                if new_val != val:
                    replaced += 1
                    out.extend(write_fstring(new_val))
                else:
                    out.extend(data[v_start:pos])
            else:
                out.extend(data[v_start:pos])

    if pos != len(data):
        raise ValueError(f"Neúplne spracovaný V0 .locres: offset={pos}, koniec={len(data)}")
    return bytes(out), ns_cnt, total_keys, nonempty, replaced


def process_locres_compact(
    data: bytes, callback: Callable[[str], str]
) -> Tuple[bytes, int, int, int, int]:
    """Support UE4 Compact V1/V2/V3 .locres if a future build upgrades format."""
    version = data[16]
    if version not in (1, 2, 3):
        raise ValueError(f"Nepodporovaná verzia Compact .locres: {version}")
    (str_table_off,) = struct.unpack_from("<Q", data, 17)
    pos = 25
    if version >= 2:
        pos += 4  # localized entry count
    (ns_cnt,) = struct.unpack_from("<I", data, pos)
    pos += 4

    # Read string table
    st_pos = str_table_off
    (st_cnt,) = struct.unpack_from("<I", data, st_pos)
    st_pos += 4
    strings: List[str] = []
    ref_counts: List[int] = []
    for _ in range(st_cnt):
        s, st_pos = read_fstring(data, st_pos)
        strings.append(s)
        if version >= 2:
            (rc,) = struct.unpack_from("<i", data, st_pos)
            st_pos += 4
            ref_counts.append(rc)

    # Walk namespace entries to count keys and apply callback to referenced strings
    total_keys = 0
    nonempty = 0
    replaced = 0
    new_strings = list(strings)
    visited = set()

    for _ in range(ns_cnt):
        if version >= 2:
            pos += 4  # ns hash
        _, pos = read_fstring(data, pos)
        (k_cnt,) = struct.unpack_from("<I", data, pos)
        pos += 4
        for _ in range(k_cnt):
            if version >= 2:
                pos += 4  # key hash
            _, pos = read_fstring(data, pos)
            pos += 4  # source hash
            (str_idx,) = struct.unpack_from("<i", data, pos)
            pos += 4
            total_keys += 1
            if 0 <= str_idx < len(strings):
                orig = strings[str_idx]
                if orig:
                    nonempty += 1
                    if str_idx not in visited:
                        visited.add(str_idx)
                        nv = callback(orig)
                        if nv != orig:
                            new_strings[str_idx] = nv
                            replaced += 1

    # Rebuild string table keeping indices intact
    out = bytearray(data[:str_table_off])
    out.extend(struct.pack("<I", len(new_strings)))
    for i, s in enumerate(new_strings):
        out.extend(write_fstring(s))
        if version >= 2:
            out.extend(struct.pack("<i", ref_counts[i]))
    return bytes(out), ns_cnt, total_keys, nonempty, replaced


def process_locres(
    data: bytes, callback: Callable[[str], str]
) -> Tuple[bytes, int, int, int, int]:
    if len(data) >= 25 and data[:16] == LOCRES_COMPACT_MAGIC:
        return process_locres_compact(data, callback)
    return process_locres_v0(data, callback)


# ---------------------------------------------------------------------------
# Pure-Python TTF cmap checker & UE4 .ubulk / .uasset SK+CZ font patcher
# ---------------------------------------------------------------------------

def ttf_supports_chars(ttf_bytes: bytes, chars: str) -> Tuple[bool, List[str]]:
    """Verify via pure-Python SFNT cmap parsing (format 4 / 12) whether TTF/OTF covers `chars`."""
    if len(ttf_bytes) < 12:
        return False, list(chars)
    num_tables = struct.unpack_from(">H", ttf_bytes, 4)[0]
    cmap_off = None
    for i in range(num_tables):
        rec_off = 12 + i * 16
        if rec_off + 16 > len(ttf_bytes):
            break
        tag = ttf_bytes[rec_off : rec_off + 4]
        if tag == b"cmap":
            cmap_off = struct.unpack_from(">I", ttf_bytes, rec_off + 8)[0]
            break
    if cmap_off is None or cmap_off + 4 > len(ttf_bytes):
        return False, list(chars)

    num_enc = struct.unpack_from(">H", ttf_bytes, cmap_off + 2)[0]
    subtable_offsets: List[int] = []
    for i in range(num_enc):
        e_off = cmap_off + 4 + i * 8
        if e_off + 8 > len(ttf_bytes):
            break
        plat_id, enc_id, sub_rel = struct.unpack_from(">HHI", ttf_bytes, e_off)
        if plat_id in (0, 3):
            subtable_offsets.append(cmap_off + sub_rel)

    covered = set()
    needed = {ord(ch) for ch in chars}

    for soff in subtable_offsets:
        if soff + 4 > len(ttf_bytes):
            continue
        fmt = struct.unpack_from(">H", ttf_bytes, soff)[0]
        if fmt == 4 and soff + 14 <= len(ttf_bytes):
            seg_count = struct.unpack_from(">H", ttf_bytes, soff + 6)[0] // 2
            end_codes_off = soff + 14
            start_codes_off = end_codes_off + seg_count * 2 + 2
            id_delta_off = start_codes_off + seg_count * 2
            id_range_off = id_delta_off + seg_count * 2
            if id_range_off + seg_count * 2 > len(ttf_bytes):
                continue
            for si in range(seg_count):
                end_c = struct.unpack_from(">H", ttf_bytes, end_codes_off + si * 2)[0]
                start_c = struct.unpack_from(">H", ttf_bytes, start_codes_off + si * 2)[0]
                if start_c == 0xFFFF and end_c == 0xFFFF:
                    break
                id_delta = struct.unpack_from(">h", ttf_bytes, id_delta_off + si * 2)[0]
                range_off_pos = id_range_off + si * 2
                range_off = struct.unpack_from(">H", ttf_bytes, range_off_pos)[0]
                for cp in needed:
                    if cp in covered or not (start_c <= cp <= end_c):
                        continue
                    if range_off == 0:
                        gid = (cp + id_delta) & 0xFFFF
                    else:
                        g_pos = range_off_pos + range_off + (cp - start_c) * 2
                        if g_pos + 2 > len(ttf_bytes):
                            continue
                        raw_g = struct.unpack_from(">H", ttf_bytes, g_pos)[0]
                        gid = (raw_g + id_delta) & 0xFFFF if raw_g != 0 else 0
                    if gid != 0:
                        covered.add(cp)
        elif fmt == 12 and soff + 16 <= len(ttf_bytes):
            num_groups = struct.unpack_from(">I", ttf_bytes, soff + 12)[0]
            g_base = soff + 16
            if g_base + num_groups * 12 > len(ttf_bytes):
                continue
            for gi in range(num_groups):
                start_c, end_c, start_gid = struct.unpack_from(">III", ttf_bytes, g_base + gi * 12)
                for cp in needed:
                    if cp not in covered and start_c <= cp <= end_c:
                        if start_gid + (cp - start_c) != 0:
                            covered.add(cp)

    missing = [ch for ch in chars if ord(ch) not in covered]
    return len(missing) == 0, missing


def decompress_ue4_ubulk(data: bytes) -> bytes:
    pos = 0
    tag, _, _, tot_u = struct.unpack_from("<QQQQ", data, pos)
    pos += 32
    if tag != UE_BULK_MAGIC:
        raise ValueError(f"Neplatný UE4 ubulk magic: 0x{tag:08X}")
    chunks: List[Tuple[int, int]] = []
    u_sum = 0
    while u_sum < tot_u:
        cc, cu = struct.unpack_from("<QQ", data, pos)
        pos += 16
        chunks.append((cc, cu))
        u_sum += cu
    out = bytearray()
    for cc, cu in chunks:
        dec = zlib.decompress(data[pos : pos + cc])
        pos += cc
        if len(dec) != cu:
            raise ValueError(f"Nesúlad veľkosti ubulk chunku: {len(dec)} != {cu}")
        out.extend(dec)
    return bytes(out)


def compress_ue4_ubulk(raw: bytes, max_chunk: int = UE_BULK_MAX_CHUNK) -> bytes:
    chunks: List[Tuple[bytes, int]] = []
    pos = 0
    while pos < len(raw):
        piece = raw[pos : pos + max_chunk]
        comp = zlib.compress(piece, level=6)
        chunks.append((comp, len(piece)))
        pos += len(piece)
    tot_c = sum(len(c) for c, _ in chunks)
    tot_u = len(raw)
    out = bytearray()
    out.extend(struct.pack("<QQQQ", UE_BULK_MAGIC, max_chunk, tot_c, tot_u))
    for c, u in chunks:
        out.extend(struct.pack("<QQ", len(c), u))
    for c, _ in chunks:
        out.extend(c)
    return bytes(out)


def patch_font_uasset(
    uasset_bytes: bytes, orig_ubulk_len: int, new_ttf_len: int, new_ubulk_len: int
) -> bytes:
    if len(uasset_bytes) < 28:
        raise ValueError("Font .uasset je príliš malý.")
    tail_off = len(uasset_bytes) - 24
    flags, _, disk_sz, bulk_off, magic = struct.unpack_from("<IIIqI", uasset_bytes, tail_off)
    if magic != UE_BULK_MAGIC:
        raise ValueError(f"Chýba UE magic v pätičke font .uasset: 0x{magic:08X}")
    if (flags & 0x03) != 0x03:
        raise ValueError(f"Neočakávané BulkDataFlags v font .uasset: 0x{flags:04X}")
    if disk_sz != orig_ubulk_len:
        raise ValueError(f"Veľkosť .ubulk nesedí: .uasset={disk_sz} vs skutočná={orig_ubulk_len}")
    if bulk_off != -(len(uasset_bytes) - 4):
        raise ValueError(f"Neočakávaný BulkDataOffsetInFile: {bulk_off}")

    buf = bytearray(uasset_bytes)
    struct.pack_into("<II", buf, tail_off + 4, new_ttf_len, new_ubulk_len)
    return bytes(buf)


def _load_windows_font_if_ok(filename: str) -> Optional[Tuple[str, bytes]]:
    win_dir = os.environ.get("WINDIR", r"C:\Windows")
    fp = pathlib.Path(win_dir) / "Fonts" / filename
    if not fp.is_file():
        return None
    try:
        raw = fp.read_bytes()
    except OSError:
        return None
    ok_cov, _ = ttf_supports_chars(raw, SK_CZ_CHARS)
    if ok_cov:
        return (fp.name, raw)
    return None


def build_patched_font_files(
    vfs_map: Dict[str, Tuple[pathlib.Path, PakEntry]]
) -> Tuple[List[Tuple[str, bytes]], List[str]]:
    """
    Inspect all UI fonts under StateOfDecay2/Content/UI/common_art_assets/source/fonts/,
    and patch any font missing SK+CZ diacritics with a matching 40/40 SK+CZ font
    (Windows Arial Narrow / Georgia Bold, falling back to game's own Roboto).
    """
    prefix_low = FONT_DIR_PREFIX.lower()
    font_uassets = sorted(
        key for key in vfs_map.keys() if key.startswith(prefix_low) and key.endswith(".uasset")
    )
    if not font_uassets:
        return [], []

    # Prepare fallback fonts from game's own Slate folder
    rob_reg: Optional[bytes] = None
    rob_bold: Optional[bytes] = None
    if ROBOTO_REG_VFS.lower() in vfs_map:
        p, e = vfs_map[ROBOTO_REG_VFS.lower()]
        cand = extract_pak_entry(p, e)
        if ttf_supports_chars(cand, SK_CZ_CHARS)[0]:
            rob_reg = cand
    if ROBOTO_BOLD_VFS.lower() in vfs_map:
        p, e = vfs_map[ROBOTO_BOLD_VFS.lower()]
        cand = extract_pak_entry(p, e)
        if ttf_supports_chars(cand, SK_CZ_CHARS)[0]:
            rob_bold = cand

    win_arialn = _load_windows_font_if_ok("arialn.ttf")
    win_arialnb = _load_windows_font_if_ok("arialnb.ttf")
    win_georgiab = _load_windows_font_if_ok("georgiab.ttf")

    def choose_replacement(stem_low: str) -> Tuple[str, bytes]:
        if "chunkfive" in stem_low:
            if win_georgiab:
                return win_georgiab
            if rob_bold:
                return ("Roboto-Bold.ttf", rob_bold)
        elif "bdcn" in stem_low or "bold" in stem_low or "black" in stem_low:
            if win_arialnb:
                return win_arialnb
            if rob_bold:
                return ("Roboto-Bold.ttf", rob_bold)
        else:
            if win_arialn:
                return win_arialn
            if rob_reg:
                return ("Roboto-Regular.ttf", rob_reg)
        if rob_reg:
            return ("Roboto-Regular.ttf", rob_reg)
        if rob_bold:
            return ("Roboto-Bold.ttf", rob_bold)
        raise RuntimeError("Nenašiel sa žiadny náhradný font so SK+CZ diakritikou!")

    packed_files: List[Tuple[str, bytes]] = []
    report_lines: List[str] = []
    compressed_cache: Dict[str, Tuple[int, bytes]] = {}

    for ua_key in font_uassets:
        ub_key = ua_key[:-7] + ".ubulk"
        if ub_key not in vfs_map:
            continue
        ua_pak, ua_entry = vfs_map[ua_key]
        ub_pak, ub_entry = vfs_map[ub_key]
        ua_bytes = extract_pak_entry(ua_pak, ua_entry)
        ub_bytes = extract_pak_entry(ub_pak, ub_entry)

        orig_ttf = decompress_ue4_ubulk(ub_bytes)
        covers, missing = ttf_supports_chars(orig_ttf, SK_CZ_CHARS)
        stem = pathlib.PurePosixPath(ua_entry.vfs_path).stem
        if covers:
            report_lines.append(f"  - {stem}: už má 40/40 SK+CZ (ponechaný pôvodný)")
            continue

        rep_name, rep_ttf = choose_replacement(stem.lower())
        if rep_name not in compressed_cache:
            compressed_cache[rep_name] = (len(rep_ttf), compress_ue4_ubulk(rep_ttf))
        new_ttf_len, new_ubulk = compressed_cache[rep_name]
        new_uasset = patch_font_uasset(ua_bytes, len(ub_bytes), new_ttf_len, len(new_ubulk))

        packed_files.append((ua_entry.vfs_path, new_uasset))
        packed_files.append((ub_entry.vfs_path, new_ubulk))
        report_lines.append(
            f"  - {stem}: chýbalo {len(missing)} znakov -> opravené cez {rep_name} (40/40 SK+CZ)"
        )

    return packed_files, report_lines


# ---------------------------------------------------------------------------
# Line escaping & strict UTF-8 file I/O
# ---------------------------------------------------------------------------

def escape_line(s: str) -> str:
    return (
        s.replace("\r", "\\r")
        .replace("\n", "\\n")
        .replace("\t", "\\t")
        .replace("\x0b", "\\v")
        .replace("\x0c", "\\f")
    )


def unescape_line(s: str) -> str:
    mapping = {
        "\\r": "\r",
        "\\n": "\n",
        "\\t": "\t",
        "\\v": "\x0b",
        "\\f": "\x0c",
    }
    return re.sub(r"\\[rntvf]", lambda m: mapping[m.group(0)], s)


def read_lines_strict(path: pathlib.Path) -> List[str]:
    raw = path.read_text(encoding="utf-8-sig")
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    lines = raw.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def write_lines_strict(path: pathlib.Path, lines: List[str]) -> None:
    content = "\n".join(lines) + ("\n" if lines else "")
    path.write_text(content, encoding="utf-8", newline="\n")


def count_placeholder_mismatches(orig_s: str, trans_s: str) -> bool:
    return Counter(PLACEHOLDER_RE.findall(orig_s)) != Counter(PLACEHOLDER_RE.findall(trans_s))


# ---------------------------------------------------------------------------
# Process check & safe install / cleanup
# ---------------------------------------------------------------------------

def is_sod2_running() -> bool:
    if os.name != "nt":
        return False
    TH32CS_SNAPPROCESS = 0x00000002
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", ctypes.c_uint32),
            ("cntUsage", ctypes.c_uint32),
            ("th32ProcessID", ctypes.c_uint32),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", ctypes.c_uint32),
            ("cntThreads", ctypes.c_uint32),
            ("th32ParentProcessID", ctypes.c_uint32),
            ("pcPriClassBase", ctypes.c_int32),
            ("dwFlags", ctypes.c_uint32),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    kernel32.CreateToolhelp32Snapshot.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    kernel32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W)]
    kernel32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W)]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]

    my_pid = os.getpid()
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == INVALID_HANDLE_VALUE:
        return False
    try:
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if kernel32.Process32FirstW(snap, ctypes.byref(pe)):
            while True:
                if pe.th32ProcessID != my_pid:
                    exe_low = pe.szExeFile.lower()
                    if exe_low in (
                        "stateofdecay2-win64-shipping.exe",
                        "stateofdecay2.exe",
                    ):
                        return True
                if not kernel32.Process32NextW(snap, ctypes.byref(pe)):
                    break
    finally:
        kernel32.CloseHandle(snap)
    return False


def cleanup_tmp_files(target_dir: pathlib.Path) -> None:
    tmp_fp = target_dir / f"{PATCH_PAK_NAME}.tmp"
    if tmp_fp.exists():
        try:
            os.chmod(tmp_fp, stat.S_IWRITE)
        except OSError:
            pass
        try:
            tmp_fp.unlink()
        except OSError:
            pass


def remove_patch_from_dir(target_dir: pathlib.Path) -> List[str]:
    removed: List[str] = []
    for name in (PATCH_PAK_NAME, f"{PATCH_PAK_NAME}.tmp"):
        fp = target_dir / name
        if fp.is_file():
            try:
                os.chmod(fp, stat.S_IWRITE)
            except OSError:
                pass
            fp.unlink()
            removed.append(str(fp))
    return removed


def build_share_readme(lang: str, locres_count: int, fonts_patched: int) -> str:
    return (
        "=====================================================================\n"
        "  STATE OF DECAY 2 - SLOVENSKÝ PREKLAD (UE 4.13)\n"
        "=====================================================================\n\n"
        f"Zdrojový jazyk prepisovania: {lang}\n"
        f"Počet .locres súborov: {locres_count}\n"
        f"Opravené UI fonty (40/40 SK+CZ): {fonts_patched}\n\n"
        f"Obsah balíčka: {PATCH_PAK_NAME}\n\n"
        "INŠTALÁCIA:\n"
        f"  Skopíruj {PATCH_PAK_NAME} do priečinka Saved\\Paks:\n\n"
        "  * Steam / Epic Games:\n"
        "    %LOCALAPPDATA%\\StateOfDecay2\\Saved\\Paks\\\n\n"
        "  * Xbox Game Pass / Microsoft Store:\n"
        "    %LOCALAPPDATA%\\Packages\\Microsoft.Dayton_8wekyb3d8bbwe\\LocalCache\\Local\\StateOfDecay2\\Saved\\Paks\\\n\n"
        "ODINŠTALÁCIA:\n"
        f"  Vymaž {PATCH_PAK_NAME} z priečinka Saved\\Paks alebo spusti nástroj s --restore.\n\n"
        f"Vytvorené nástrojom: {APP_TITLE} v{APP_VERSION}\n"
    )


# ---------------------------------------------------------------------------
# Modes: Extract, Update, Import, Restore, List Languages
# ---------------------------------------------------------------------------

def collect_locres_strings(
    locres_entries: List[Tuple[pathlib.Path, PakEntry]]
) -> Tuple[List[str], int]:
    all_strings: List[str] = []
    for pak_file, entry in locres_entries:
        raw = extract_pak_entry(pak_file, entry)
        if entry.uncomp_size <= 4:
            info(f"Preskakujem prázdny súbor [{entry.vfs_path}] ({entry.uncomp_size} B)")
            continue
        collected: List[str] = []
        _, n_ns, n_keys, n_ne, _ = process_locres(raw, lambda s: (collected.append(s), s)[1])
        all_strings.extend(collected)
        ok(
            f"Načítané [{entry.vfs_path}]: {n_ns:,} menných priestorov, {n_ne:,} textov".replace(
                ",", " "
            )
        )
    unique_strings = list(dict.fromkeys(all_strings))
    return unique_strings, len(all_strings)


def run_extract(paks_dir: pathlib.Path, work_dir: pathlib.Path, lang: str) -> int:
    orig_path = work_dir / ORIGINAL_FILENAME
    trans_path = work_dir / PREKLAD_FILENAME

    if trans_path.is_file() and not orig_path.is_file():
        warn(f"Našiel sa súbor {PREKLAD_FILENAME}, ale chýba {ORIGINAL_FILENAME}!")
        warn("Aby si nestratil svoj preklad, program ho neprepíše automaticky.")
        err(f"Doplň {ORIGINAL_FILENAME} alebo presuň {PREKLAD_FILENAME} inam a spusti znova.")
        return 1

    info(f"REŽIM 1: EXTRAKCIA TEXTOV (jazyk: {lang})")
    info(f"Platforma: {detect_platform(paks_dir)}")
    info(f"Priečinok Paks: {paks_dir}")
    print()

    t0 = time.perf_counter()
    info("Skenujem základné .pak archívy hry...")
    vfs_map = scan_game_paks(paks_dir)
    locres_entries = find_game_locres_entries(vfs_map, lang)
    if not locres_entries:
        err(f"Pre jazyk '{lang}' sa nenašli žiadne .locres súbory.")
        info("Dostupné jazyky zobrazíš pomocou parametra --list-langs.")
        return 1

    unique_strings, total_count = collect_locres_strings(locres_entries)
    dups_removed = total_count - len(unique_strings)
    escaped_lines = [escape_line(s) for s in unique_strings]
    for idx, line in enumerate(escaped_lines):
        if "\n" in line or "\r" in line:
            raise RuntimeError(f"Interná chyba escapovania na riadku {idx + 1}")

    write_lines_strict(orig_path, escaped_lines)
    write_lines_strict(trans_path, escaped_lines)

    elapsed = time.perf_counter() - t0
    print()
    print("-" * 74)
    ok(f"EXTRAKCIA DOKONČENÁ za {elapsed:.2f} s!")
    print(f"  Spracované .locres súbory:    {len(locres_entries)}")
    print(f"  Celkový počet záznamov:       {total_count:,}".replace(",", " "))
    print(f"  Odstránené duplicity:         {dups_removed:,}".replace(",", " "))
    print(f"  Unikátne riadky na preklad:   {len(unique_strings):,}".replace(",", " "))
    print()
    print(f"  Vytvorené súbory v: {work_dir}")
    print(f"    - {ORIGINAL_FILENAME}  (NEUPRAVUJ — slúži ako kľúč pre spätný import)")
    print(f"    - {PREKLAD_FILENAME}   (TENTO SÚBOR PRELOŽ — zachovaj počet riadkov!)")
    print()
    print("  POZNÁMKA: \\r\\n / \\n = zalomenie riadku  |  {...} a <...> = herné značky")
    print("-" * 74)
    return 0


def run_update(paks_dir: pathlib.Path, work_dir: pathlib.Path, lang: str) -> int:
    orig_path = work_dir / ORIGINAL_FILENAME
    trans_path = work_dir / PREKLAD_FILENAME
    if not orig_path.is_file() or not trans_path.is_file():
        err(f"Pre --update musia existovať {ORIGINAL_FILENAME} aj {PREKLAD_FILENAME}.")
        return 1

    old_orig_lines = read_lines_strict(orig_path)
    old_trans_lines = read_lines_strict(trans_path)
    if len(old_orig_lines) != len(old_trans_lines):
        err("POČET RIADKOV V EXISTUJÚCICH SÚBOROCH SA NEZHODUJE!")
        print(f"  {ORIGINAL_FILENAME}: {len(old_orig_lines)} riadkov")
        print(f"  {PREKLAD_FILENAME}:  {len(old_trans_lines)} riadkov")
        return 1

    existing_map = dict(zip(old_orig_lines, old_trans_lines))
    t0 = time.perf_counter()
    info(f"REŽIM: AKTUALIZÁCIA TEXTOV (jazyk: {lang})")
    vfs_map = scan_game_paks(paks_dir)
    locres_entries = find_game_locres_entries(vfs_map, lang)
    if not locres_entries:
        err(f"Pre jazyk '{lang}' sa nenašli žiadne .locres súbory.")
        return 1

    unique_strings, total_count = collect_locres_strings(locres_entries)
    new_orig_lines = [escape_line(s) for s in unique_strings]
    new_trans_lines: List[str] = []
    kept_translated = 0
    kept_untranslated = 0
    added = 0
    for line in new_orig_lines:
        if line in existing_map:
            t_val = existing_map[line]
            new_trans_lines.append(t_val)
            if t_val != line:
                kept_translated += 1
            else:
                kept_untranslated += 1
        else:
            new_trans_lines.append(line)
            added += 1

    new_set = set(new_orig_lines)
    removed = sum(1 for l in old_orig_lines if l not in new_set)

    shutil.copy2(orig_path, work_dir / f"{ORIGINAL_FILENAME}.bak")
    shutil.copy2(trans_path, work_dir / f"{PREKLAD_FILENAME}.bak")
    write_lines_strict(orig_path, new_orig_lines)
    write_lines_strict(trans_path, new_trans_lines)

    elapsed = time.perf_counter() - t0
    print()
    print("-" * 74)
    ok(f"AKTUALIZÁCIA DOKONČENÁ za {elapsed:.2f} s!")
    print(f"  Zálohy: {ORIGINAL_FILENAME}.bak, {PREKLAD_FILENAME}.bak")
    print(f"  Celkom unikátnych riadkov:  {len(new_orig_lines):,} (z {total_count:,} záznamov)".replace(",", " "))
    print(f"  Zachované preložené riadky: {kept_translated:,}".replace(",", " "))
    print(f"  Zachované nepreložené:      {kept_untranslated:,}".replace(",", " "))
    print(f"  Novo pridané riadky:        {added:,}".replace(",", " "))
    print(f"  Odstránené staré riadky:    {removed:,}".replace(",", " "))
    print("-" * 74)
    return 0


def run_import(
    paks_dir: pathlib.Path,
    work_dir: pathlib.Path,
    lang: str,
    install_to_game: bool = True,
    explicit_install_dir: Optional[str] = None,
    patch_fonts: bool = True,
    make_package: bool = False,
) -> int:
    orig_path = work_dir / ORIGINAL_FILENAME
    trans_path = work_dir / PREKLAD_FILENAME

    info(f"REŽIM 2: IMPORT PREKLADU A VYTVORENIE PATCHU (jazyk: {lang})")
    info(f"Platforma: {detect_platform(paks_dir)}")
    info(f"Priečinok Paks: {paks_dir}")
    print()

    t0 = time.perf_counter()
    info(f"Načítavam {ORIGINAL_FILENAME} a {PREKLAD_FILENAME}...")
    orig_lines = read_lines_strict(orig_path)
    trans_lines = read_lines_strict(trans_path)

    if len(orig_lines) != len(trans_lines):
        err("POČET RIADKOV SA NEZHODUJE!")
        print(f"  {ORIGINAL_FILENAME}: {len(orig_lines)} riadkov")
        print(f"  {PREKLAD_FILENAME}:  {len(trans_lines)} riadkov")
        print("  Oprav počet riadkov v PREKLAD.TXT tak, aby presne sedel s ORIGINAL.TXT.")
        return 1

    if not orig_lines:
        err(f"Súbor {ORIGINAL_FILENAME} je prázdny!")
        return 1

    trans_map: Dict[str, str] = {}
    changed_unique = 0
    empty_trans_skipped = 0
    placeholder_warnings = 0
    for o_line, t_line in zip(orig_lines, trans_lines):
        o_str = unescape_line(o_line)
        t_str = unescape_line(t_line)
        if not t_str:
            if o_str:
                empty_trans_skipped += 1
            continue
        if t_str != o_str:
            trans_map[o_str] = t_str
            changed_unique += 1
            if count_placeholder_mismatches(o_str, t_str):
                placeholder_warnings += 1

    ok(
        f"Načítaných {len(orig_lines):,} riadkov | preložených unikátnych: {changed_unique:,}".replace(
            ",", " "
        )
    )
    if empty_trans_skipped:
        warn(f"{empty_trans_skipped} prázdnych riadkov v {PREKLAD_FILENAME} ponechaných v originále.")
    if placeholder_warnings:
        warn(
            f"Upozornenie: {placeholder_warnings} preložených riadkov má odlišné značky {{...}} alebo <...> oproti originálu."
        )
    if changed_unique == 0:
        warn("V PREKLAD.TXT zatiaľ nie sú žiadne zmeny oproti ORIGINAL.TXT — patch sa aj tak vytvorí.")

    info("Skenujem základné .pak archívy hry...")
    vfs_map = scan_game_paks(paks_dir)
    locres_entries = find_game_locres_entries(vfs_map, lang)
    if not locres_entries:
        err(f"Pre jazyk '{lang}' sa nenašli žiadne .locres súbory.")
        return 1

    packed_files: List[Tuple[str, bytes]] = []
    total_nonempty_all = 0
    total_replaced_all = 0
    locres_packed = 0

    def translate_cb(orig_text: str) -> str:
        return trans_map.get(orig_text, orig_text)

    for pak_file, entry in locres_entries:
        if entry.uncomp_size <= 4:
            continue
        raw = extract_pak_entry(pak_file, entry)
        new_raw, _, _, n_ne, n_rep = process_locres(raw, translate_cb)
        packed_files.append((entry.vfs_path, new_raw))
        total_nonempty_all += n_ne
        total_replaced_all += n_rep
        locres_packed += 1
        ok(
            f"Importované [{entry.vfs_path}]: {n_rep:,} / {n_ne:,} nahradených "
            f"({len(raw) / 1024 / 1024:.2f} MB -> {len(new_raw) / 1024 / 1024:.2f} MB)".replace(
                ",", " "
            )
        )

    fonts_patched_count = 0
    if patch_fonts:
        info("Kontrolujem a opravujem UI fonty pre slovenskú a českú diakritiku (40/40)...")
        font_files, font_report = build_patched_font_files(vfs_map)
        for line in font_report:
            print(line)
        packed_files.extend(font_files)
        fonts_patched_count = len(font_files) // 2
    else:
        info("Úprava fontov preskočená (--no-fonts).")

    tmp_work = pathlib.Path(tempfile.mkdtemp(prefix="sod2_pack_"))
    try:
        built_pak = tmp_work / PATCH_PAK_NAME
        info(f"Balím {len(packed_files)} súborov do {PATCH_PAK_NAME} (UE 4.13 | ver 0x00010003)...")
        build_sod2_pak(packed_files, built_pak)
        pak_size_mb = built_pak.stat().st_size / (1024 * 1024)

        installed_dirs: List[pathlib.Path] = []
        if install_to_game:
            target_dirs = get_install_dirs(paks_dir, explicit_install_dir)
            if not target_dirs:
                shutil.copy2(built_pak, work_dir / PATCH_PAK_NAME)
                err("Nepodarilo sa určiť priečinok Saved\\Paks (%LOCALAPPDATA% nie je nastavené).")
                info(f"Patch uložený do: {work_dir / PATCH_PAK_NAME}")
                return 1
            if not explicit_install_dir and is_sod2_running():
                shutil.copy2(built_pak, work_dir / PATCH_PAK_NAME)
                print()
                err("Hra State of Decay 2 práve beží! Zatvor hru a spusti nástroj znova.")
                info(f"Nový patch bol dočasne uložený do: {work_dir / PATCH_PAK_NAME}")
                return 1

            for tdir in target_dirs:
                try:
                    tdir.mkdir(parents=True, exist_ok=True)
                    cleanup_tmp_files(tdir)
                    dst = tdir / PATCH_PAK_NAME
                    if dst.exists():
                        try:
                            os.chmod(dst, stat.S_IWRITE)
                        except OSError:
                            pass
                    tmp_dst = tdir / f"{PATCH_PAK_NAME}.tmp"
                    shutil.copy2(built_pak, tmp_dst)
                    os.replace(tmp_dst, dst)
                    installed_dirs.append(tdir)
                    ok(f"Nainštalované do: {dst}")
                except OSError as ex:
                    cleanup_tmp_files(tdir)
                    shutil.copy2(built_pak, work_dir / PATCH_PAK_NAME)
                    print()
                    err(f"INŠTALÁCIA DO '{tdir}' ZLYHALA: {ex}")
                    info(f"Nový patch bol uložený do: {work_dir / PATCH_PAK_NAME}")
                    return 1
        else:
            shutil.copy2(built_pak, work_dir / PATCH_PAK_NAME)
            ok(f"Patch uložený do pracovného priečinka (--no-install): {work_dir / PATCH_PAK_NAME}")

        share_dir: Optional[pathlib.Path] = None
        if make_package:
            share_dir = work_dir / SHARE_DIR_NAME
            share_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(built_pak, share_dir / PATCH_PAK_NAME)
            (share_dir / "INSTALACIA.txt").write_text(
                build_share_readme(lang, locres_packed, fonts_patched_count), encoding="utf-8"
            )
            ok(f"Vytvorený komunitný balíček: {share_dir}")

        elapsed = time.perf_counter() - t0
        print()
        print("-" * 74)
        ok(f"IMPORT A BALENIE DOKONČENÉ za {elapsed:.2f} s!")
        print(f"  Spracované .locres súbory:             {locres_packed}")
        print(
            f"  Nahradených textov (vrátane duplicít): {total_replaced_all:,} / {total_nonempty_all:,}".replace(
                ",", " "
            )
        )
        print(f"  Opravené UI fonty (SK+CZ 40/40):       {fonts_patched_count}")
        print(f"  Veľkosť {PATCH_PAK_NAME}:      {pak_size_mb:.2f} MB")
        if installed_dirs:
            for d in installed_dirs:
                print(f"  Nainštalované v: {d}")
        if share_dir is not None:
            print(f"  Balíček na zdieľanie: {share_dir}")
        print("-" * 74)
        return 0
    finally:
        shutil.rmtree(tmp_work, ignore_errors=True)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def parse_args(argv: List[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="State of Decay 2 - Lokalizačný nástroj (extrakcia / import / fonty / obnova)"
    )
    parser.add_argument(
        "dropped_path",
        nargs="?",
        default=None,
        help="Voliteľná cesta k priečinku hry (napr. pretiahnutím na .exe)",
    )
    parser.add_argument("--game", dest="game_dir", default=None, help="Voliteľná cesta k hre alebo priečinku Paks")
    parser.add_argument("--work-dir", dest="work_dir", default=None, help="Pracovný priečinok pre TXT a výstup")
    parser.add_argument("--install-dir", dest="install_dir", default=None, help="Vlastný cieľový priečinok Saved\\Paks")
    parser.add_argument("--extract", action="store_true", help="Vynútiť extrakciu ORIGINAL.TXT a PREKLAD.TXT")
    parser.add_argument("--import", dest="do_import", action="store_true", help="Vynútiť import prekladu")
    parser.add_argument("--update", action="store_true", help="Aktualizovať TXT súbory o nové texty z patchu hry")
    parser.add_argument("--restore", action="store_true", help=f"Odstrániť {PATCH_PAK_NAME} zo Saved\\Paks")
    parser.add_argument("--lang", default=DEFAULT_LANG, help=f"Kód jazyka (predvolené: {DEFAULT_LANG})")
    parser.add_argument("--list-langs", action="store_true", help="Zobraziť všetky dostupné jazyky v hre")
    parser.add_argument("--no-fonts", action="store_true", help="Neopravovať UI fonty (len texty)")
    parser.add_argument("--no-install", action="store_true", help="Uložiť patch vedľa nástroja namiesto inštalácie")
    parser.add_argument("--make-package", action="store_true", help=f"Vytvoriť aj priečinok {SHARE_DIR_NAME} s návodom")
    parser.add_argument("--no-pause", action="store_true", help="Nečakať na stlačenie Enter po skončení")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    enable_windows_ansi()
    args = parse_args(sys.argv[1:] if argv is None else argv)
    print_banner()

    work_dir = pathlib.Path(args.work_dir).resolve() if args.work_dir else get_app_dir()
    work_dir.mkdir(parents=True, exist_ok=True)

    explicit_game = args.game_dir or args.dropped_path
    if explicit_game:
        paks_dir = resolve_paks_dir(pathlib.Path(explicit_game))
        if not paks_dir:
            err(
                f"Zadaná cesta (ani jej podpriečinky) neobsahuje súbory hry "
                f"State of Decay 2 (pakchunk*.pak): {explicit_game}"
            )
            return 1
    else:
        paks_dir = resolve_paks_dir(work_dir)
        if not paks_dir:
            err(f"V priečinku '{work_dir}' ani v jeho podpriečinkoch sa nenašli súbory hry State of Decay 2.")
            info("Umiestni State of Decay 2_TEXT_TOOL_Flego.exe priamo do priečinka hry")
            info("(napr. 'State of Decay 2\\' alebo 'State of Decay 2\\Content\\') a spusti ho tam.")
            info("Prípadne pretiahni priečinok hry na .exe alebo použi parameter --game <cesta>.")
            return 1

    try:
        if args.list_langs:
            info(f"Platforma: {detect_platform(paks_dir)}")
            info(f"Priečinok Paks: {paks_dir}")
            vfs_map = scan_game_paks(paks_dir)
            langs = list_available_languages(vfs_map)
            print()
            ok(f"Dostupné jazyky v hre ({len(langs)}):")
            for code, cnt, sz in langs:
                print(f"  - {code:8s} ({cnt} súbor, {sz / 1024 / 1024:.2f} MB)")
            return 0

        if args.restore:
            info(f"Platforma: {detect_platform(paks_dir)}")
            removed_all: List[str] = []
            for tdir in get_install_dirs(paks_dir, args.install_dir):
                if tdir.is_dir():
                    removed_all.extend(remove_patch_from_dir(tdir))
            if removed_all:
                for item in removed_all:
                    ok(f"Odstránené: {item}")
            else:
                info(f"Žiadny súbor {PATCH_PAK_NAME} nebol v Saved\\Paks nájdený.")
            return 0

        if args.update:
            return run_update(paks_dir=paks_dir, work_dir=work_dir, lang=args.lang)

        orig_exists = (work_dir / ORIGINAL_FILENAME).is_file()
        trans_exists = (work_dir / PREKLAD_FILENAME).is_file()

        if args.extract:
            return run_extract(paks_dir=paks_dir, work_dir=work_dir, lang=args.lang)

        if args.do_import:
            if not orig_exists or not trans_exists:
                err(f"Pre --import musia existovať {ORIGINAL_FILENAME} aj {PREKLAD_FILENAME}.")
                return 1
            return run_import(
                paks_dir=paks_dir,
                work_dir=work_dir,
                lang=args.lang,
                install_to_game=not args.no_install,
                explicit_install_dir=args.install_dir,
                patch_fonts=not args.no_fonts,
                make_package=args.make_package,
            )

        if orig_exists and trans_exists:
            return run_import(
                paks_dir=paks_dir,
                work_dir=work_dir,
                lang=args.lang,
                install_to_game=not args.no_install,
                explicit_install_dir=args.install_dir,
                patch_fonts=not args.no_fonts,
                make_package=args.make_package,
            )
        return run_extract(paks_dir=paks_dir, work_dir=work_dir, lang=args.lang)

    except Exception as ex:
        print()
        err(f"Došlo k chybe: {ex}")
        return 1


if __name__ == "__main__":
    rc = 1
    no_pause = "--no-pause" in sys.argv
    try:
        rc = main()
    except KeyboardInterrupt:
        print("\nPrerušené používateľom.")
        rc = 130
    except Exception as ex:
        err(f"Neočakávaná chyba: {ex}")
        rc = 1
    if not no_pause:
        print()
        try:
            input("Stlač Enter pre ukončenie...")
        except EOFError:
            pass
    sys.exit(rc)
