
import time

from dataclasses import dataclass
from typing import BinaryIO

from tftp_client.config import (
    BLOCK_SIZE,
    ERROR_UNDEFINED,
    OP_DATA,
)
from tftp_client.file_manager import (
    DownloadTarget,
    UploadSource,
)
from tftp_client.network import UDPTransport
from tftp_client.progress import ProgressDisplay
from tftp_client.protocol import (
    ACKPacket,
    DATAPacket,
    ERRORPacket,
    ProtocolCodec,
    ProtocolError,
    RRQPacket,
    WRQPacket,
)


class TransferError(Exception):
    """Raised when a file transfer cannot be completed."""


class TFTPServerError(TransferError):
    """Raised when the server responds with a TFTP ERROR packet."""

    def __init__(self, error_code: int, message: str) -> None:
        self.error_code = error_code
        self.message = message

        super().__init__(
            f"TFTP error {error_code}: {message}"
        )


class TransferCancelled(TransferError):
    """Raised when the user cancels a transfer."""


@dataclass(frozen=True)
class TransferResult:
    """Information about a completed transfer."""

    filename: str
    size: int
    duration: float


class TransferClient:
    """Implements TFTP file download and upload operations."""

    def __init__(
        self,
        transport: UDPTransport,
        progress: ProgressDisplay | None = None,
    ) -> None:
        self.transport = transport
        self.progress = (
            progress
            if progress is not None
            else ProgressDisplay()
        )

    @staticmethod
    def _decode_response(data: bytes):
        """Decode a response and convert server errors into exceptions."""

        try:
            packet = ProtocolCodec.decode(data)
        except ProtocolError as exc:
            raise TransferError(
                f"Invalid TFTP response: {exc}"
            ) from exc

        if isinstance(packet, ERRORPacket):
            raise TFTPServerError(
                packet.error_code,
                packet.message,
            )

        return packet

    def _send_cancel(self) -> None:
        """Best-effort notification that the transfer was cancelled."""

        try:
            packet = ProtocolCodec.encode(
                ERRORPacket(
                    error_code=ERROR_UNDEFINED,
                    message="Transfer cancelled",
                )
            )
            self.transport.send(packet)
        except Exception:
            # Cancellation must not be blocked by a network error.
            pass

    def download(
        self,
        remote_filename: str,
        target: DownloadTarget,
    ) -> TransferResult:
        """Download a remote file using RRQ."""

        started_at = time.monotonic()
        received_bytes = 0

        try:
            with target:
                request = ProtocolCodec.encode(
                    RRQPacket(filename=remote_filename)
                )

                response = self.transport.exchange(request)
                packet = self._decode_response(response)

                if not isinstance(packet, DATAPacket):
                    raise TransferError(
                        "Expected DATA packet after RRQ"
                    )

                if packet.block_number != 1:
                    raise TransferError(
                        "First DATA block must have number 1"
                    )

                expected_block = 1

                while True:
                    if packet.block_number == expected_block:
                        target.write(packet.data)
                        received_bytes += len(packet.data)

                        self.progress.update_download(
                            received_bytes
                        )

                        is_last_block = len(packet.data) < BLOCK_SIZE

                        acknowledgement = ProtocolCodec.encode(
                            ACKPacket(packet.block_number)
                        )

                        if is_last_block:
                            # The final ACK does not expect another response.
                            self.transport.send(acknowledgement)
                            target.commit()

                            return TransferResult(
                                filename=target.target_path.name,
                                size=received_bytes,
                                duration=time.monotonic() - started_at,
                            )

                        if expected_block == 65535:
                            raise TransferError(
                                "File exceeds the supported TFTP block range"
                            )

                        expected_block += 1

                        response = self.transport.exchange(
                            acknowledgement
                        )
                        packet = self._decode_response(response)

                    elif packet.block_number < expected_block:
                        # Duplicate DATA: acknowledge it again.
                        acknowledgement = ProtocolCodec.encode(
                            ACKPacket(packet.block_number)
                        )

                        response = self.transport.exchange(
                            acknowledgement
                        )
                        packet = self._decode_response(response)

                    else:
                        # Future block: repeat the last valid ACK.
                        last_block = expected_block - 1

                        acknowledgement = ProtocolCodec.encode(
                            ACKPacket(last_block)
                        )

                        response = self.transport.exchange(
                            acknowledgement
                        )
                        packet = self._decode_response(response)

                    if not isinstance(packet, DATAPacket):
                        raise TransferError(
                            "Expected DATA packet during download"
                        )

        except KeyboardInterrupt as exc:
            self._send_cancel()
            raise TransferCancelled(
                "Download cancelled by user"
            ) from exc

        finally:
            self.progress.clear()
            self.transport.close()

    def upload(
        self,
        remote_filename: str,
        source: UploadSource,
    ) -> TransferResult:
        """Upload a local file using WRQ."""

        started_at = time.monotonic()
        sent_bytes = 0

        try:
            request = ProtocolCodec.encode(
                WRQPacket(filename=remote_filename)
            )

            response = self.transport.exchange(request)
            packet = self._decode_response(response)

            if not isinstance(packet, ACKPacket):
                raise TransferError(
                    "Expected ACK packet after WRQ"
                )

            if packet.block_number != 0:
                raise TransferError(
                    "First ACK block must have number 0"
                )

            source.file.seek(0)
            block_number = 1

            while True:
                data = source.file.read(BLOCK_SIZE)

                if not isinstance(data, bytes):
                    raise TransferError(
                        "Upload source must be opened in binary mode"
                    )

                if sent_bytes + len(data) > source.size:
                    raise TransferError(
                        "Source file changed during upload"
                    )

                data_packet = ProtocolCodec.encode(
                    DATAPacket(
                        block_number=block_number,
                        data=data,
                    )
                )

                while True:
                    response = self.transport.exchange(data_packet)
                    packet = self._decode_response(response)

                    if not isinstance(packet, ACKPacket):
                        raise TransferError(
                            "Expected ACK packet during upload"
                        )

                    if packet.block_number == block_number:
                        break

                    if packet.block_number > block_number:
                        # Unexpected future ACK: resend the current DATA.
                        continue

                    # A duplicate ACK was received.
                    # Resend the current DATA block.

                sent_bytes += len(data)

                self.progress.update_upload(
                    sent_bytes,
                    source.size,
                )

                is_last_block = len(data) < BLOCK_SIZE

                if is_last_block:
                    if sent_bytes != source.size:
                        raise TransferError(
                            "Source file changed during upload"
                        )

                    return TransferResult(
                        filename=source.filename,
                        size=sent_bytes,
                        duration=time.monotonic() - started_at,
                    )

                if block_number == 65535:
                    raise TransferError(
                        "File exceeds the supported TFTP block range"
                    )

                block_number += 1

        except KeyboardInterrupt as exc:
            self._send_cancel()
            raise TransferCancelled(
                "Upload cancelled by user"
            ) from exc

        finally:
            self.progress.clear()
            source.close()
            self.transport.close()
