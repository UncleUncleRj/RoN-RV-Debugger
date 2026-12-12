"""Little-endian dwords from a bytes buffer (game memory read with g.read): unsigned and signed."""
import struct


def u32(b, o=0):
    """The unsigned dword at offset o of bytes b."""
    return struct.unpack_from('<I', b, o)[0]


def i32(b, o=0):
    """The signed dword at offset o of bytes b."""
    return struct.unpack_from('<i', b, o)[0]
