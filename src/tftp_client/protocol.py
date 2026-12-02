
import struct

from dataclasses import dataclass
from typing import TypeAlias

from tftp_client.config import (
    BLOCK_SIZE,
    TRANSFER_MODE,
    OP_RRQ,
    OP_WRQ,
    OP_DATA,
    OP_ACK,
    OP_ERROR,
)


class ProtocolError(Exception):
    """Raised when a TFTP packet is invalid."""


@dataclass(frozen=True)
class RRQPacket:
    filename: str
    mode: str = TRANSFER_MODE


@dataclass(frozen=True)
class WRQPacket:
    filename: str
    mode: str = TRANSFER_MODE


@dataclass(frozen=True)
class DATAPacket:
    block_number: int
    data: bytes


@dataclass(frozen=True)
class ACKPacket:
    block_number: int


@dataclass(frozen=True)
class ERRORPacket:
    error_code: int
    message: str


TFTPPacket: TypeAlias = (
    RRQPacket
    | WRQPacket
    | DATAPacket
    | ACKPacket
    | ERRORPacket
)


class ProtocolCodec:
    """Encodes and decodes TFTP packets."""

    @staticmethod
    def _encode_string(value: str, field_name: str) -> bytes:
        if not isinstance(value, str):
            raise ProtocolError(f"{field_name} must be a string")

        if not value:
            raise ProtocolError(f"{field_name} cannot be empty")

        if "\0" in value:
            raise ProtocolError(
                f"{field_name} cannot contain null bytes"
            )

        try:
            return value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ProtocolError(
                f"Invalid {field_name} encoding"
            ) from exc

    @staticmethod
    def _validate_block_number(block_number: int) -> None:
        if isinstance(block_number, bool) or not isinstance(block_number, int):
            raise ProtocolError("Block number must be an integer")

        if not 0 <= block_number <= 65535:
            raise ProtocolError(
                "Block number must be between 0 and 65535"
            )

    @staticmethod
    def encode(packet: TFTPPacket) -> bytes:
        """Convert a TFTP packet into bytes."""

        if isinstance(packet, RRQPacket):
            return ProtocolCodec._encode_request(
                OP_RRQ,
                packet.filename,
                packet.mode,
            )

        if isinstance(packet, WRQPacket):
            return ProtocolCodec._encode_request(
                OP_WRQ,
                packet.filename,
                packet.mode,
            )

        if isinstance(packet, DATAPacket):
            ProtocolCodec._validate_block_number(
                packet.block_number
            )

            if not isinstance(packet.data, bytes):
                raise ProtocolError("DATA payload must be bytes")

            if len(packet.data) > BLOCK_SIZE:
                raise ProtocolError(
                    f"DATA payload cannot exceed {BLOCK_SIZE} bytes"
                )

            return struct.pack(
                "!HH",
                OP_DATA,
                packet.block_number,
            ) + packet.data

        if isinstance(packet, ACKPacket):
            ProtocolCodec._validate_block_number(
                packet.block_number
            )

            return struct.pack(
                "!HH",
                OP_ACK,
                packet.block_number,
            )

        if isinstance(packet, ERRORPacket):
            if (
                isinstance(packet.error_code, bool)
                or not isinstance(packet.error_code, int)
                or not 0 <= packet.error_code <= 65535
            ):
                raise ProtocolError("Invalid ERROR code")

            if not isinstance(packet.message, str):
                raise ProtocolError("ERROR message must be a string")

            if "\0" in packet.message:
                raise ProtocolError(
                    "ERROR message cannot contain null bytes"
                )

            message = packet.message.encode("utf-8")

            return (
                struct.pack("!HH", OP_ERROR, packet.error_code)
                + message
                + b"\0"
            )

        raise ProtocolError(
            f"Unsupported packet type: {type(packet).__name__}"
        )

    @staticmethod
    def _encode_request(
        opcode: int,
        filename: str,
        mode: str,
    ) -> bytes:
        filename_bytes = ProtocolCodec._encode_string(
            filename,
            "Filename",
        )

        mode_bytes = ProtocolCodec._encode_string(
            mode,
            "Mode",
        )

        if mode.lower() != TRANSFER_MODE:
            raise ProtocolError(
                f"Unsupported transfer mode: {mode}"
            )

        return (
            struct.pack("!H", opcode)
            + filename_bytes
            + b"\0"
            + mode_bytes
            + b"\0"
        )

    @staticmethod
    def decode(data: bytes) -> TFTPPacket:
        """Convert bytes into a TFTP packet."""

        if not isinstance(data, bytes):
            raise ProtocolError("Packet data must be bytes")

        if len(data) < 2:
            raise ProtocolError("Packet is too short")

        opcode = struct.unpack("!H", data[:2])[0]

        if opcode in (OP_RRQ, OP_WRQ):
            return ProtocolCodec._decode_request(data, opcode)

        if opcode == OP_DATA:
            return ProtocolCodec._decode_data(data)

        if opcode == OP_ACK:
            return ProtocolCodec._decode_ack(data)

        if opcode == OP_ERROR:
            return ProtocolCodec._decode_error(data)

        raise ProtocolError(f"Unknown TFTP opcode: {opcode}")

    @staticmethod
    def _decode_request(
        data: bytes,
        opcode: int,
    ) -> RRQPacket | WRQPacket:
        parts = data[2:].split(b"\0")

        if len(parts) != 3 or parts[-1] != b"":
            raise ProtocolError("Invalid request packet structure")

        filename_bytes, mode_bytes, _ = parts

        if not filename_bytes or not mode_bytes:
            raise ProtocolError(
                "Filename and mode cannot be empty"
            )

        try:
            filename = filename_bytes.decode("utf-8")
            mode = mode_bytes.decode("ascii")
        except UnicodeDecodeError as exc:
            raise ProtocolError(
                "Invalid request string encoding"
            ) from exc

        if mode.lower() != TRANSFER_MODE:
            raise ProtocolError(
                f"Unsupported transfer mode: {mode}"
            )

        if opcode == OP_RRQ:
            return RRQPacket(filename=filename, mode=mode)

        return WRQPacket(filename=filename, mode=mode)

    @staticmethod
    def _decode_data(data: bytes) -> DATAPacket:
        if not 4 <= len(data) <= 4 + BLOCK_SIZE:
            raise ProtocolError("Invalid DATA packet size")

        _, block_number = struct.unpack("!HH", data[:4])

        return DATAPacket(
            block_number=block_number,
            data=data[4:],
        )

    @staticmethod
    def _decode_ack(data: bytes) -> ACKPacket:
        if len(data) != 4:
            raise ProtocolError("Invalid ACK packet size")

        _, block_number = struct.unpack("!HH", data)

        return ACKPacket(block_number=block_number)

    @staticmethod
    def _decode_error(data: bytes) -> ERRORPacket:
        if len(data) < 5 or data[-1] != 0:
            raise ProtocolError("Invalid ERROR packet structure")

        _, error_code = struct.unpack("!HH", data[:4])

        message_bytes = data[4:-1]

        if b"\0" in message_bytes:
            raise ProtocolError(
                "ERROR message contains unexpected null byte"
            )

        message = message_bytes.decode(
            "utf-8",
            errors="replace",
        )

        return ERRORPacket(
            error_code=error_code,
            message=message,
        )
