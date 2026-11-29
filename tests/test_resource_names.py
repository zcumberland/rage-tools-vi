"""Tests for tools/resource_names.py embedded-name recovery."""

import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import resource_names as rn


def test_accepts_real_multi_token_names():
    for name in [
        "blip_ambient_gym_treadmill",
        "vfx_decal_liquid_pool_blood_ab",
        "ptfx_model_debris_creditcard_nm",
        "photomode_overlays_nostalgia02_overlay",
        "vehicle_nitroboost",
        "ptfx_fire_v4_tm",
    ]:
        assert rn.looks_like_name(name), name


def test_rejects_binary_chance_runs():
    for junk in [
        "ogwggfvfh",      # single token, no boundary
        "z3u3u3u3",       # periodic, no underscore
        "q_sgtlu",        # no token with a real word
        "vou_",           # empty trailing token
        "w_u1",           # tokens too short
        "a1_l7i",         # digit-padded fragments, no 4-letter word
        "AAAA_bbbb",      # uppercase rejected outright
        "aaaa_aaaa",      # dominated by one character
    ]:
        assert not rn.looks_like_name(junk), junk


def test_paged_signature():
    sys_ptr = struct.pack("<Q", 0) + struct.pack("<I", 0x500003E0)
    gfx_ptr = struct.pack("<Q", 0) + struct.pack("<I", 0x60001000)
    assert rn.paged(sys_ptr)
    assert rn.paged(gfx_ptr)
    assert not rn.paged(struct.pack("<Q", 1) + struct.pack("<I", 0x500003E0))
    assert not rn.paged(b"\x00" * 8 + struct.pack("<I", 0x00000010))
    assert not rn.paged(b"\x00" * 4)


def test_names_in_extracts_from_mixed_bytes():
    blob = (b"\x00\x01\x02" + b"blip_ambient_bar\x00"
            + b"\xff\xfe" + b"ptfx_smoke_thin_v1_nm\x00"
            + b"UUUU" + b"q_sgtlu\x00")
    found = rn.names_in(blob)
    assert "blip_ambient_bar" in found
    assert "ptfx_smoke_thin_v1_nm" in found
    assert "q_sgtlu" not in found
    assert "UUUU" not in found


def test_harvest_reads_zlib_streams(tmp_path):
    payload = b"\x00" * 16 + b"selection_arrow_left\x00pad\x00blip_activity_golf\x00"
    comp = zlib.compress(payload)
    archive = tmp_path / "a.rpf"
    archive.write_bytes(b"HEAD" + comp)
    index = tmp_path / "a.tsv"
    start = 4
    end = start + len(comp)
    index.write_text(
        "kind\tstart\tend\tstored_bytes\tdecoded_bytes\tchain_start\n"
        f"zlib\t0x{start:x}\t0x{end:x}\t{len(comp)}\t{len(payload)}\t0x{start:x}\n",
        encoding="utf-8",
    )
    rows = list(rn.harvest(archive, index))
    names = {name for _, name in rows}
    assert names == {"selection_arrow_left", "blip_activity_golf"}
    assert all(start == 4 for start, _ in rows)


def _write_stream(tmp_path, stem, payload):
    comp = zlib.compress(payload)
    (tmp_path / f"{stem}.rpf").write_bytes(b"HEAD" + comp)
    (tmp_path / f"{stem}.tsv").write_text(
        "kind\tstart\tend\tstored_bytes\tdecoded_bytes\tchain_start\n"
        f"zlib\t0x4\t0x{4 + len(comp):x}\t{len(comp)}\t{len(payload)}\t0x4\n",
        encoding="utf-8",
    )


def test_main_aggregates_multiple_archives(tmp_path, capsys):
    _write_stream(tmp_path, "one", b"\x00" * 16 + b"blip_activity_golf\x00")
    _write_stream(tmp_path, "two", b"\x00" * 16 + b"ptfx_smoke_thin_v1_nm\x00")
    out = tmp_path / "agg.tsv"
    rn.main([str(tmp_path / "one.rpf"), str(tmp_path / "two.rpf"),
             "--index-dir", str(tmp_path), "--out", str(out)])
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "archive\tstream\tname\tjoaat\tjoaat_lower"
    body = "\n".join(lines[1:])
    assert "one.rpf\t0x4\tblip_activity_golf" in body
    assert "two.rpf\t0x4\tptfx_smoke_thin_v1_nm" in body


def test_resolve_index_prefers_explicit(tmp_path):
    import argparse
    args = argparse.Namespace(index=tmp_path / "x.tsv", index_dir=tmp_path)
    assert rn.resolve_index(tmp_path / "a.rpf", args) == tmp_path / "x.tsv"
    args.index = None
    assert rn.resolve_index(tmp_path / "a.rpf", args) == tmp_path / "a.tsv"
