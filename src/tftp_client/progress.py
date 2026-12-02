
import sys

from typing import TextIO


class ProgressDisplay:
    """Displays file transfer progress in a single console line."""

    def __init__(self, stream: TextIO | None = None) -> None:
        self._stream = stream if stream is not None else sys.stdout
        self._previous_line_length = 0

    @staticmethod
    def _validate_byte_count(value: int, field_name: str) -> None:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{field_name} must be an integer")

        if value < 0:
            raise ValueError(f"{field_name} cannot be negative")

    def _write_line(self, message: str) -> None:
        """Overwrite the previous progress line."""

        padding = max(
            0,
            self._previous_line_length - len(message),
        )

        self._stream.write(
            "\r" + message + (" " * padding)
        )
        self._stream.flush()

        self._previous_line_length = len(message)

    def update_download(self, received_bytes: int) -> None:
        """Display the number of bytes received from the server."""

        self._validate_byte_count(
            received_bytes,
            "Received bytes",
        )

        self._write_line(
            f"Получено: {received_bytes} байт"
        )

    def update_upload(
        self,
        sent_bytes: int,
        total_bytes: int,
    ) -> None:
        """Display upload percentage and transferred bytes."""

        self._validate_byte_count(sent_bytes, "Sent bytes")
        self._validate_byte_count(total_bytes, "Total bytes")

        if sent_bytes > total_bytes:
            raise ValueError(
                "Sent bytes cannot exceed total bytes"
            )

        if total_bytes == 0:
            percentage = 100.0
        else:
            percentage = sent_bytes / total_bytes * 100

        self._write_line(
            f"{percentage:6.2f}% "
            f"({sent_bytes} / {total_bytes} байт)"
        )

    def clear(self) -> None:
        """Clear the current progress line."""

        if self._previous_line_length == 0:
            return

        self._stream.write(
            "\r" + (" " * self._previous_line_length) + "\r"
        )
        self._stream.flush()

        self._previous_line_length = 0
