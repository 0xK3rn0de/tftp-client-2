
import socket
import threading

import pytest

from tftp_client.network import (
    UDPTransport,
    NetworkError,
    TransferTimeout,
)
from tftp_client.protocol import (
    ProtocolCodec,
    ERRORPacket,
)


class TestUDPTransport:

    def test_socket_binds_to_local_interface(self):
        with UDPTransport(
            local_ip="127.0.0.1",
            server_ip="127.0.0.1",
            server_port=6767,
        ) as transport:
            local_ip, local_port = transport.local_address

            assert local_ip == "127.0.0.1"
            assert local_port != 0

    def test_exchange_establishes_server_tid(self):
        listener = socket.socket(
            socket.AF_INET,
            socket.SOCK_DGRAM,
        )
        listener.bind(("127.0.0.1", 0))

        server = socket.socket(
            socket.AF_INET,
            socket.SOCK_DGRAM,
        )
        server.bind(("127.0.0.1", 0))
        server.settimeout(1)

        server_address = listener.getsockname()
        received_packets = []

        def server_worker():
            request, client_address = listener.recvfrom(1024)

            server.sendto(b"response", client_address)

            packet, _ = server.recvfrom(1024)
            received_packets.append(packet)

        thread = threading.Thread(target=server_worker)
        thread.start()

        try:
            with UDPTransport(
                local_ip="127.0.0.1",
                server_ip="127.0.0.1",
                server_port=server_address[1],
            ) as transport:

                response = transport.exchange(b"request")

                assert response == b"response"
                assert transport.transfer_address == server.getsockname()

                transport.send(b"next packet")

            thread.join(timeout=1)

            assert received_packets == [b"next packet"]

        finally:
            listener.close()
            server.close()

    def test_exchange_retries_after_timeout(self):
        server = socket.socket(
            socket.AF_INET,
            socket.SOCK_DGRAM,
        )
        server.bind(("127.0.0.1", 0))
        server.settimeout(1)

        received_packets = []

        def server_worker():
            first, client_address = server.recvfrom(1024)
            received_packets.append(first)

            second, client_address = server.recvfrom(1024)
            received_packets.append(second)

            server.sendto(b"response", client_address)

        thread = threading.Thread(target=server_worker)
        thread.start()

        try:
            with UDPTransport(
                local_ip="127.0.0.1",
                server_ip="127.0.0.1",
                server_port=server.getsockname()[1],
                timeout=0.05,
                max_retries=1,
            ) as transport:

                response = transport.exchange(b"request")

            thread.join(timeout=1)

            assert response == b"response"
            assert received_packets == [b"request", b"request"]

        finally:
            server.close()

    def test_exchange_raises_timeout(self):
        with UDPTransport(
            local_ip="127.0.0.1",
            server_ip="127.0.0.1",
            server_port=65000,
            timeout=0.01,
            max_retries=1,
        ) as transport:

            with pytest.raises(TransferTimeout):
                transport.exchange(b"request")


    def test_unexpected_tid_receives_error_5(self):
        server = socket.socket(
            socket.AF_INET,
            socket.SOCK_DGRAM,
        )
        server.bind(("127.0.0.1", 0))
        server.settimeout(1)

        rogue = socket.socket(
            socket.AF_INET,
            socket.SOCK_DGRAM,
        )
        rogue.bind(("127.0.0.1", 0))
        rogue.settimeout(1)

        def server_worker():
            _, client_address = server.recvfrom(1024)

            # Establish the legitimate server TID.
            server.sendto(b"initial response", client_address)

            # Receive the next client packet.
            _, client_address = server.recvfrom(1024)

            # Send a packet from an unexpected TID.
            rogue.sendto(b"unexpected", client_address)

            error_data, _ = rogue.recvfrom(1024)
            error_packet = ProtocolCodec.decode(error_data)

            assert error_packet == ERRORPacket(
                error_code=5,
                message="Unknown transfer ID",
            )

            # Continue communication from the legitimate TID.
            server.sendto(b"valid response", client_address)

        thread = threading.Thread(target=server_worker)
        thread.start()

        try:
            with UDPTransport(
                local_ip="127.0.0.1",
                server_ip="127.0.0.1",
                server_port=server.getsockname()[1],
                timeout=1,
                max_retries=0,
            ) as transport:

                initial = transport.exchange(b"request")
                assert initial == b"initial response"

                response = transport.exchange(b"next request")
                assert response == b"valid response"

            thread.join(timeout=1)

        finally:
            server.close()
            rogue.close()


    @pytest.mark.parametrize(
        "server_ip",
        [
            "invalid",
            "192.168.1.999",
        ],
    )
    def test_rejects_invalid_server_ip(self, server_ip):
        with pytest.raises(ValueError):
            UDPTransport(
                local_ip="127.0.0.1",
                server_ip=server_ip,
                server_port=6767,
            )

    def test_rejects_invalid_server_port(self):
        with pytest.raises(ValueError):
            UDPTransport(
                local_ip="127.0.0.1",
                server_ip="127.0.0.1",
                server_port=70000,
            )
