
import struct

import pytest

from tftp_client.protocol import (
    ProtocolCodec,
    ProtocolError,
    RRQPacket,
    WRQPacket,
    DATAPacket,
    ACKPacket,
    ERRORPacket,
)


class TestRequestPackets:

    def test_encode_rrq(self):
        packet = RRQPacket("example.txt")

        result = ProtocolCodec.encode(packet)

        expected = (
            struct.pack("!H", 1)
            + b"example.txt\0octet\0"
        )

        assert result == expected

    def test_encode_wrq(self):
        packet = WRQPacket("example.txt")

        result = ProtocolCodec.encode(packet)

        expected = (
            struct.pack("!H", 2)
            + b"example.txt\0octet\0"
        )

        assert result == expected

    @pytest.mark.parametrize(
        "packet_type, expected_type",
        [
            (RRQPacket, RRQPacket),
            (WRQPacket, WRQPacket),
        ],
    )
    def test_decode_request(self, packet_type, expected_type):
        packet = packet_type("example.txt")

        encoded = ProtocolCodec.encode(packet)
        decoded = ProtocolCodec.decode(encoded)

        assert isinstance(decoded, expected_type)
        assert decoded.filename == "example.txt"
        assert decoded.mode == "octet"

    def test_decode_request_with_case_insensitive_mode(self):
        data = b"\x00\x01example.txt\0OCTET\0"

        decoded = ProtocolCodec.decode(data)

        assert isinstance(decoded, RRQPacket)
        assert decoded.mode == "OCTET"

    def test_reject_unsupported_mode(self):
        packet = RRQPacket(
            filename="example.txt",
            mode="netascii",
        )

        with pytest.raises(ProtocolError):
            ProtocolCodec.encode(packet)

    def test_reject_empty_filename(self):
        packet = RRQPacket(filename="")

        with pytest.raises(ProtocolError):
            ProtocolCodec.encode(packet)

    def test_reject_invalid_request(self):
        with pytest.raises(ProtocolError):
            ProtocolCodec.decode(b"\x00\x01example.txt")


class TestDataPackets:

    def test_encode_data(self):
        packet = DATAPacket(
            block_number=1,
            data=b"Hello",
        )

        result = ProtocolCodec.encode(packet)

        expected = b"\x00\x03\x00\x01Hello"

        assert result == expected

    def test_decode_data(self):
        data = b"\x00\x03\x00\x01Hello"

        decoded = ProtocolCodec.decode(data)

        assert decoded == DATAPacket(
            block_number=1,
            data=b"Hello",
        )

    def test_empty_data(self):
        packet = DATAPacket(
            block_number=1,
            data=b"",
        )

        encoded = ProtocolCodec.encode(packet)
        decoded = ProtocolCodec.decode(encoded)

        assert decoded.data == b""

    def test_maximum_data_size(self):
        packet = DATAPacket(
            block_number=1,
            data=b"A" * 512,
        )

        encoded = ProtocolCodec.encode(packet)

        assert len(encoded) == 516

        decoded = ProtocolCodec.decode(encoded)

        assert len(decoded.data) == 512

    def test_reject_oversized_data(self):
        packet = DATAPacket(
            block_number=1,
            data=b"A" * 513,
        )

        with pytest.raises(ProtocolError):
            ProtocolCodec.encode(packet)

    def test_reject_invalid_data_size(self):
        with pytest.raises(ProtocolError):
            ProtocolCodec.decode(b"\x00\x03\x00")


class TestAckPackets:

    def test_encode_ack(self):
        packet = ACKPacket(block_number=1)

        result = ProtocolCodec.encode(packet)

        assert result == b"\x00\x04\x00\x01"

    def test_decode_ack(self):
        data = b"\x00\x04\x00\x01"

        decoded = ProtocolCodec.decode(data)

        assert decoded == ACKPacket(block_number=1)

    def test_reject_invalid_ack_size(self):
        with pytest.raises(ProtocolError):
            ProtocolCodec.decode(b"\x00\x04\x00\x01\x00")


class TestErrorPackets:

    def test_encode_error(self):
        packet = ERRORPacket(
            error_code=1,
            message="File not found",
        )

        result = ProtocolCodec.encode(packet)

        expected = (
            b"\x00\x05\x00\x01"
            + b"File not found\0"
        )

        assert result == expected

    def test_decode_error(self):
        data = (
            b"\x00\x05\x00\x01"
            + b"File not found\0"
        )

        decoded = ProtocolCodec.decode(data)

        assert decoded == ERRORPacket(
            error_code=1,
            message="File not found",
        )

    def test_decode_unknown_error_code(self):
        data = b"\x00\x05\x00\x07Unknown error\0"

        decoded = ProtocolCodec.decode(data)

        assert decoded.error_code == 7
        assert decoded.message == "Unknown error"

    def test_reject_invalid_error(self):
        with pytest.raises(ProtocolError):
            ProtocolCodec.decode(b"\x00\x05\x00\x01Error")


class TestProtocolValidation:

    def test_reject_unknown_opcode(self):
        with pytest.raises(ProtocolError):
            ProtocolCodec.decode(b"\x00\x06")

    def test_reject_short_packet(self):
        with pytest.raises(ProtocolError):
            ProtocolCodec.decode(b"\x00")

    @pytest.mark.parametrize(
        "block_number",
        [-1, 65536],
    )
    def test_reject_invalid_block_number(self, block_number):
        packet = ACKPacket(block_number=block_number)

        with pytest.raises(ProtocolError):
            ProtocolCodec.encode(packet)

    def test_reject_bool_block_number(self):
        packet = ACKPacket(block_number=True)

        with pytest.raises(ProtocolError):
            ProtocolCodec.encode(packet)

    def test_reject_null_byte_in_filename(self):
        packet = RRQPacket(filename="example\0.txt")

        with pytest.raises(ProtocolError):
            ProtocolCodec.encode(packet)
