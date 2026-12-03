from __future__ import annotations

import pytest

from wmedf.decoder import WMEDFError
from wmedf.statistic import _varint


def test_protobuf_varint_accepts_uint64_maximum():
    value, offset = _varint(b"\xff\xff\xff\xff\xff\xff\xff\xff\xff\x01", 0)
    assert value == (1 << 64) - 1
    assert offset == 10


def test_protobuf_varint_rejects_more_than_64_bits():
    with pytest.raises(WMEDFError, match="exceeds 64 bits"):
        _varint(b"\x80\x80\x80\x80\x80\x80\x80\x80\x80\x02", 0)
