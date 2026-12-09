
import socket

from pathlib import Path

from types import SimpleNamespace

import pytest

from cli import (
    ACCESS_DENIED_MESSAGE,
    ConsoleCLI,
)
from config import AppConfig
from transfer import TFTPServerError


class DummyFileManager:
    pass


def create_cli(
    inputs=None,
    config=None,
    output=None,
):
    answers = iter(inputs or [])

    def fake_input(prompt):
        try:
            return next(answers)
        except StopIteration:
            raise AssertionError(
                f"Unexpected input request: {prompt}"
            )

    return ConsoleCLI(
        config=config or AppConfig(),
        file_manager=DummyFileManager(),
        client_files_directory=Path("."),
        input_func=fake_input,
        output_func=output if output is not None else lambda message: None,
    )


class TestFilenameValidation:

    @pytest.mark.parametrize(
        "filename",
        [
            "document.txt",
            "image.png",
            "archive.tar.gz",
            "file name.txt",
            "файл.txt",
        ],
    )
    def test_valid_filename(self, filename):
        assert ConsoleCLI._is_valid_filename(filename)

    @pytest.mark.parametrize(
        "filename",
        [
            "",
            ".",
            "..",
            "../file.txt",
            "folder/file.txt",
            "folder\\file.txt",
            "file\n.txt",
        ],
    )
    def test_invalid_filename(self, filename):
        assert not ConsoleCLI._is_valid_filename(filename)


class TestLocalAddresses:

    def test_get_local_ipv4_addresses(self, monkeypatch):
        addresses = {
            "eth0": [
                SimpleNamespace(
                    family=socket.AF_INET,
                    address="192.168.1.10",
                ),
                SimpleNamespace(
                    family=socket.AF_INET6,
                    address="fe80::1",
                ),
            ],
            "wlan0": [
                SimpleNamespace(
                    family=socket.AF_INET,
                    address="192.168.1.20",
                ),
            ],
        }

        monkeypatch.setattr(
            "cli.psutil.net_if_addrs",
            lambda: addresses,
        )

        result = ConsoleCLI._get_local_ipv4_addresses()

        assert result == [
            ("eth0", "192.168.1.10"),
            ("wlan0", "192.168.1.20"),
        ]

    def test_select_local_ip(self):
        config = AppConfig()

        cli = create_cli(
            inputs=["2"],
            config=config,
        )

        cli._get_local_ipv4_addresses = lambda: [
            ("eth0", "192.168.1.10"),
            ("wlan0", "192.168.1.20"),
        ]

        cli._select_local_ip()

        assert config.local_ip == "192.168.1.20"


class TestServerConfiguration:

    def test_configure_server(self):
        config = AppConfig()

        cli = create_cli(
            inputs=[
                "192.168.1.100",
                "",
            ],
            config=config,
        )

        cli._configure_server(initial=True)

        assert config.server_ip == "192.168.1.100"
        assert config.server_port == 6767

    def test_configure_server_with_custom_port(self):
        config = AppConfig()

        cli = create_cli(
            inputs=[
                "10.0.0.5",
                "70000",
                "6768",
            ],
            config=config,
        )

        cli._configure_server(initial=True)

        assert config.server_ip == "10.0.0.5"
        assert config.server_port == 6768

    def test_keep_existing_server_settings(self):
        config = AppConfig(
            server_ip="192.168.1.50",
            server_port=7000,
        )

        cli = create_cli(
            inputs=["", ""],
            config=config,
        )

        cli._configure_server()

        assert config.server_ip == "192.168.1.50"
        assert config.server_port == 7000


class TestRemoteDirectorySelection:

    def test_select_download_directory(self):
        cli = create_cli(inputs=["2"])

        result = cli._choose_remote_directory("download")

        assert result == "write_only"

    def test_select_upload_directory(self):
        cli = create_cli(inputs=["2"])

        result = cli._choose_remote_directory("upload")

        assert result == "write_only"

    def test_select_read_only_directory(self):
        cli = create_cli(inputs=["3", "3"])

        assert cli._choose_remote_directory("download") == "read_only"
        assert cli._choose_remote_directory("upload") == "read_only"

    def test_cancel_directory_selection(self):
        cli = create_cli(inputs=["0"])

        result = cli._choose_remote_directory("download")

        assert result is None


class FakeDownloadTarget:
    def cleanup(self):
        pass


class FakeUploadSource:
    filename = "example.txt"

    def close(self):
        pass


class FakeTransferFileManager:
    def prepare_download(self, filename, overwrite=False):
        return FakeDownloadTarget()

    def open_upload(self, path):
        return FakeUploadSource()


def create_transfer_cli(monkeypatch, inputs, output, error_code):
    cli = create_cli(inputs=inputs, output=output.append)

    cli.file_manager = FakeTransferFileManager()
    cli._create_transport = lambda: None

    class FakeTransferClient:
        def __init__(self, transport, progress):
            pass

        def download(self, remote_path, target):
            raise TFTPServerError(error_code, "server error")

        def upload(self, remote_path, source):
            raise TFTPServerError(error_code, "server error")

    monkeypatch.setattr("cli.TransferClient", FakeTransferClient)

    return cli


class TestServerErrorHandling:

    def test_download_access_violation(self, monkeypatch):
        output = []

        cli = create_transfer_cli(
            monkeypatch,
            inputs=["3", "example.txt"],
            output=output,
            error_code=2,
        )

        cli._download()

        text = "\n".join(output)

        assert ACCESS_DENIED_MESSAGE in text
        assert "Попробуйте указать другое имя файла." not in text

    def test_upload_access_violation(self, monkeypatch):
        output = []

        cli = create_transfer_cli(
            monkeypatch,
            inputs=["3", "example.txt"],
            output=output,
            error_code=2,
        )

        cli._upload()

        assert ACCESS_DENIED_MESSAGE in "\n".join(output)

    def test_download_file_not_found_retries(self, monkeypatch):
        output = []

        cli = create_transfer_cli(
            monkeypatch,
            inputs=["1", "missing.txt", ""],
            output=output,
            error_code=1,
        )

        cli._download()

        assert "Попробуйте указать другое имя файла." in "\n".join(output)
