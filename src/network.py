
import ipaddress
import socket
import time

from config import (
    TIMEOUT,
    MAX_RETRIES,
    ERROR_UNKNOWN_TID,
)
from protocol import ERRORPacket, ProtocolCodec


class NetworkError(Exception):
    """Raised when a network operation fails."""


class TransferTimeout(NetworkError):
    """Raised when the server does not respond in time."""


class UDPTransport:
    """IPv4 UDP transport for TFTP communication."""

    def __init__(
        self,
        local_ip: str,
        server_ip: str,
        server_port: int,
        timeout: float = TIMEOUT,
        max_retries: int = MAX_RETRIES,
    ) -> None:
        self._validate_ipv4(local_ip, "Local IP")
        self._validate_ipv4(server_ip, "Server IP")

        if (
            isinstance(server_port, bool)
            or not isinstance(server_port, int)
            or not 1 <= server_port <= 65535
        ):
            raise ValueError("Server port must be between 1 and 65535")

        if timeout <= 0:
            raise ValueError("Timeout must be greater than zero")

        if (
            isinstance(max_retries, bool)
            or not isinstance(max_retries, int)
            or max_retries < 0
        ):
            raise ValueError("Max retries cannot be negative")

        self.server_address = (server_ip, server_port)
        self.transfer_address: tuple[str, int] | None = None

        self.timeout = timeout
        self.max_retries = max_retries

        try:
            self._socket = socket.socket(
                socket.AF_INET,
                socket.SOCK_DGRAM,
            )
            self._socket.bind((local_ip, 0))
        except OSError as exc:
            if hasattr(self, "_socket"):
                self._socket.close()

            raise NetworkError(
                f"Could not initialize UDP socket: {exc}"
            ) from exc

    @staticmethod
    def _validate_ipv4(address: str, field_name: str) -> None:
        try:
            ipaddress.IPv4Address(address)
        except (ipaddress.AddressValueError, TypeError) as exc:
            raise ValueError(
                f"{field_name} must be a valid IPv4 address"
            ) from exc

    @property
    def local_address(self) -> tuple[str, int]:
        """Return the local IP address and assigned UDP port."""

        return self._socket.getsockname()

    def send_to(
        self,
        data: bytes,
        address: tuple[str, int],
    ) -> None:
        """Send a datagram to an explicitly specified address."""

        try:
            self._socket.sendto(data, address)
        except OSError as exc:
            raise NetworkError(
                f"Could not send UDP packet: {exc}"
            ) from exc

    def send(self, data: bytes) -> None:
        """Send a datagram to the current server endpoint."""

        destination = self.transfer_address or self.server_address
        self.send_to(data, destination)

    def exchange(self, data: bytes) -> bytes:
        """
        Send a datagram and wait for one response.

        The packet is retransmitted after a timeout.
        The first valid response establishes the server's transfer ID.
        """

        destination = self.transfer_address or self.server_address

        for attempt in range(self.max_retries + 1):
            self.send_to(data, destination)

            deadline = time.monotonic() + self.timeout

            while True:
                remaining = deadline - time.monotonic()

                if remaining <= 0:
                    break

                try:
                    self._socket.settimeout(remaining)
                    response, address = self._socket.recvfrom(65535)
                except socket.timeout:
                    break
                except OSError as exc:
                    raise NetworkError(
                        f"Could not receive UDP packet: {exc}"
                    ) from exc

                if not self._is_valid_server(address):
                    self._send_unknown_tid_error(address)
                    continue

                if self.transfer_address is None:
                    self.transfer_address = address

                return response

        total_attempts = self.max_retries + 1

        raise TransferTimeout(
            f"Server did not respond after {total_attempts} attempts"
        )

    def _is_valid_server(
        self,
        address: tuple[str, int],
    ) -> bool:
        """Check whether a datagram came from the expected server endpoint."""

        # The server may reply from a different local address than the one
        # addressed (multihomed host, loopback), so only the transfer ID
        # (source port) is pinned after the first response.
        if self.transfer_address is None:
            return True

        return address == self.transfer_address

    def _send_unknown_tid_error(
        self,
        address: tuple[str, int],
    ) -> None:
        """Notify an unexpected sender that its transfer ID is invalid."""

        packet = ProtocolCodec.encode(
            ERRORPacket(
                error_code=ERROR_UNKNOWN_TID,
                message="Unknown transfer ID",
            )
        )

        try:
            self._socket.sendto(packet, address)
        except OSError:
            # An invalid sender may disappear before receiving the error.
            pass

    def close(self) -> None:
        """Close the UDP socket."""

        self._socket.close()

    def __enter__(self) -> "UDPTransport":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()
