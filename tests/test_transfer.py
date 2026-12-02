
import pytest

from tftp_client.file_manager import (
    FileManager,
)
from tftp_client.network import TransferTimeout
from tftp_client.progress import ProgressDisplay
from tftp_client.protocol import (
    ACKPacket,
    DATAPacket,
    ERRORPacket,
    ProtocolCodec,
    RRQPacket,
    WRQPacket,
)
from tftp_client.transfer import (
    TransferClient,
    TransferError,
    TFTPServerError,
    TransferCancelled,
)


class FakeTransport:
    """Simulates UDP transport for transfer tests."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.sent_packets = []
        self.closed = False


    def exchange(self, data):
        self.sent_packets.append(data)

        if not self.responses:
            raise AssertionError("No response configured")

        response = self.responses.pop(0)

        if isinstance(response, BaseException):
            raise response

        return response


    def send(self, data):
        self.sent_packets.append(data)

    def close(self):
        self.closed = True


def encode(packet):
    return ProtocolCodec.encode(packet)


class TestDownload:

    def test_download_two_blocks(self, tmp_path):
        content = b"A" * 512 + b"Hello"

        transport = FakeTransport([
            encode(DATAPacket(1, b"A" * 512)),
            encode(DATAPacket(2, b"Hello")),
        ])

        manager = FileManager(tmp_path)
        target = manager.prepare_download("example.txt")

        client = TransferClient(
            transport,
            ProgressDisplay(),
        )

        result = client.download("read_write/example.txt", target)

        assert (tmp_path / "example.txt").read_bytes() == content
        assert result.filename == "example.txt"
        assert result.size == len(content)
        assert result.duration >= 0
        assert transport.closed

        packets = [
            ProtocolCodec.decode(packet)
            for packet in transport.sent_packets
        ]

        assert packets == [
            RRQPacket("read_write/example.txt"),
            ACKPacket(1),
            ACKPacket(2),
        ]

    def test_download_empty_file(self, tmp_path):
        transport = FakeTransport([
            encode(DATAPacket(1, b"")),
        ])

        manager = FileManager(tmp_path)
        target = manager.prepare_download("empty.txt")

        client = TransferClient(
            transport,
            ProgressDisplay(),
        )

        result = client.download("read_write/empty.txt", target)

        assert (tmp_path / "empty.txt").read_bytes() == b""
        assert result.size == 0

        packets = [
            ProtocolCodec.decode(packet)
            for packet in transport.sent_packets
        ]

        assert packets[-1] == ACKPacket(1)

    def test_download_exact_block_multiple(self, tmp_path):
        content = b"A" * 512

        transport = FakeTransport([
            encode(DATAPacket(1, content)),
            encode(DATAPacket(2, b"")),
        ])

        manager = FileManager(tmp_path)
        target = manager.prepare_download("exact.txt")

        client = TransferClient(
            transport,
            ProgressDisplay(),
        )

        result = client.download("read_write/exact.txt", target)

        assert (tmp_path / "exact.txt").read_bytes() == content
        assert result.size == 512

        packets = [
            ProtocolCodec.decode(packet)
            for packet in transport.sent_packets
        ]

        assert packets[-2:] == [
            ACKPacket(1),
            ACKPacket(2),
        ]

    def test_download_handles_duplicate_data(self, tmp_path):
        transport = FakeTransport([
            encode(DATAPacket(1, b"A" * 512)),
            encode(DATAPacket(1, b"A" * 512)),
            encode(DATAPacket(2, b"end")),
        ])

        manager = FileManager(tmp_path)
        target = manager.prepare_download("duplicate.txt")

        client = TransferClient(
            transport,
            ProgressDisplay(),
        )

        result = client.download(
            "read_write/duplicate.txt",
            target,
        )

        assert result.size == 515
        assert (tmp_path / "duplicate.txt").read_bytes() == (
            b"A" * 512 + b"end"
        )

        packets = [
            ProtocolCodec.decode(packet)
            for packet in transport.sent_packets
        ]

        assert packets.count(ACKPacket(1)) == 2

    def test_download_handles_server_error(self, tmp_path):
        transport = FakeTransport([
            encode(ERRORPacket(1, "File not found")),
        ])

        manager = FileManager(tmp_path)
        target = manager.prepare_download("missing.txt")

        client = TransferClient(
            transport,
            ProgressDisplay(),
        )

        with pytest.raises(TFTPServerError) as error:
            client.download("read_write/missing.txt", target)

        assert error.value.error_code == 1
        assert error.value.message == "File not found"
        assert not (tmp_path / "missing.txt").exists()
        assert transport.closed

    def test_download_removes_temporary_file_on_timeout(self, tmp_path):
        transport = FakeTransport([
            TransferTimeout("Server did not respond"),
        ])

        manager = FileManager(tmp_path)
        target = manager.prepare_download("timeout.txt")
        temporary_path = target.temporary_path

        client = TransferClient(
            transport,
            ProgressDisplay(),
        )

        with pytest.raises(TransferTimeout):
            client.download("read_write/timeout.txt", target)

        assert temporary_path is not None
        assert not temporary_path.exists()
        assert not (tmp_path / "timeout.txt").exists()


    def test_download_preserves_existing_file_on_failure(self, tmp_path):
        destination = tmp_path / "example.txt"
        destination.write_bytes(b"Old content")

        transport = FakeTransport([
            encode(DATAPacket(1, b"A" * 512)),
            TransferTimeout("Server did not respond"),
        ])

        manager = FileManager(tmp_path)
        target = manager.prepare_download(
            "example.txt",
            overwrite=True,
        )

        client = TransferClient(
            transport,
            ProgressDisplay(),
        )

        with pytest.raises(TransferTimeout):
            client.download("read_write/example.txt", target)

        assert destination.read_bytes() == b"Old content"



class TestUpload:

    def test_upload_two_blocks(self, tmp_path):
        source_path = tmp_path / "example.txt"
        source_path.write_bytes(b"A" * 512 + b"Hello")

        transport = FakeTransport([
            encode(ACKPacket(0)),
            encode(ACKPacket(1)),
            encode(ACKPacket(2)),
        ])

        manager = FileManager(tmp_path)
        source = manager.open_upload(source_path)

        client = TransferClient(
            transport,
            ProgressDisplay(),
        )

        result = client.upload(
            "read_write/example.txt",
            source,
        )

        assert result.filename == "example.txt"
        assert result.size == 517
        assert result.duration >= 0
        assert source.file.closed
        assert transport.closed

        packets = [
            ProtocolCodec.decode(packet)
            for packet in transport.sent_packets
        ]

        assert isinstance(packets[0], WRQPacket)
        assert packets[1] == DATAPacket(1, b"A" * 512)
        assert packets[2] == DATAPacket(2, b"Hello")

    def test_upload_empty_file(self, tmp_path):
        source_path = tmp_path / "empty.txt"
        source_path.write_bytes(b"")

        transport = FakeTransport([
            encode(ACKPacket(0)),
            encode(ACKPacket(1)),
        ])

        manager = FileManager(tmp_path)
        source = manager.open_upload(source_path)

        client = TransferClient(
            transport,
            ProgressDisplay(),
        )

        result = client.upload(
            "read_write/empty.txt",
            source,
        )

        assert result.size == 0

        packets = [
            ProtocolCodec.decode(packet)
            for packet in transport.sent_packets
        ]

        assert packets[-1] == DATAPacket(1, b"")

    def test_upload_exact_block_multiple(self, tmp_path):
        source_path = tmp_path / "exact.txt"
        source_path.write_bytes(b"A" * 512)

        transport = FakeTransport([
            encode(ACKPacket(0)),
            encode(ACKPacket(1)),
            encode(ACKPacket(2)),
        ])

        manager = FileManager(tmp_path)
        source = manager.open_upload(source_path)

        client = TransferClient(
            transport,
            ProgressDisplay(),
        )

        result = client.upload(
            "read_write/exact.txt",
            source,
        )

        assert result.size == 512

        packets = [
            ProtocolCodec.decode(packet)
            for packet in transport.sent_packets
        ]

        assert packets[-2:] == [
            DATAPacket(1, b"A" * 512),
            DATAPacket(2, b""),
        ]

    def test_upload_retransmits_data_after_duplicate_ack(self, tmp_path):
        source_path = tmp_path / "example.txt"
        source_path.write_bytes(b"Hello")

        transport = FakeTransport([
            encode(ACKPacket(0)),
            encode(ACKPacket(0)),
            encode(ACKPacket(1)),
        ])

        manager = FileManager(tmp_path)
        source = manager.open_upload(source_path)

        client = TransferClient(
            transport,
            ProgressDisplay(),
        )

        client.upload("read_write/example.txt", source)

        packets = [
            ProtocolCodec.decode(packet)
            for packet in transport.sent_packets
        ]

        assert packets.count(DATAPacket(1, b"Hello")) == 2

    def test_upload_handles_server_error(self, tmp_path):
        source_path = tmp_path / "example.txt"
        source_path.write_bytes(b"Hello")

        transport = FakeTransport([
            encode(ERRORPacket(6, "File already exists")),
        ])

        manager = FileManager(tmp_path)
        source = manager.open_upload(source_path)

        client = TransferClient(
            transport,
            ProgressDisplay(),
        )

        with pytest.raises(TFTPServerError) as error:
            client.upload("read_write/example.txt", source)

        assert error.value.error_code == 6
        assert error.value.message == "File already exists"
        assert source.file.closed

    def test_upload_handles_timeout(self, tmp_path):
        source_path = tmp_path / "example.txt"
        source_path.write_bytes(b"Hello")

        transport = FakeTransport([
            TransferTimeout("Server did not respond"),
        ])

        manager = FileManager(tmp_path)
        source = manager.open_upload(source_path)

        client = TransferClient(
            transport,
            ProgressDisplay(),
        )

        with pytest.raises(TransferTimeout):
            client.upload("read_write/example.txt", source)

        assert source.file.closed
        assert transport.closed


class TestCancellation:

    def test_download_sends_cancel_error(self, tmp_path):
        transport = FakeTransport([
            KeyboardInterrupt(),
        ])

        manager = FileManager(tmp_path)
        target = manager.prepare_download("cancelled.txt")
        temporary_path = target.temporary_path

        client = TransferClient(
            transport,
            ProgressDisplay(),
        )

        with pytest.raises(TransferCancelled):
            client.download("read_write/cancelled.txt", target)

        cancel_packet = ProtocolCodec.decode(
            transport.sent_packets[-1]
        )

        assert cancel_packet == ERRORPacket(
            error_code=0,
            message="Transfer cancelled",
        )

        assert temporary_path is not None
        assert not temporary_path.exists()
        assert transport.closed

    def test_upload_sends_cancel_error(self, tmp_path):
        source_path = tmp_path / "example.txt"
        source_path.write_bytes(b"Hello")

        transport = FakeTransport([
            KeyboardInterrupt(),
        ])

        manager = FileManager(tmp_path)
        source = manager.open_upload(source_path)

        client = TransferClient(
            transport,
            ProgressDisplay(),
        )

        with pytest.raises(TransferCancelled):
            client.upload("read_write/example.txt", source)

        cancel_packet = ProtocolCodec.decode(
            transport.sent_packets[-1]
        )

        assert cancel_packet == ERRORPacket(
            error_code=0,
            message="Transfer cancelled",
        )

        assert source.file.closed
        assert transport.closed
