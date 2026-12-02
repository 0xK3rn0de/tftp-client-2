
import socket

from types import SimpleNamespace

import pytest

from tftp_client.cli import ConsoleCLI
from tftp_client.config import AppConfig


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
        client_files_directory=None,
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
            "tftp_client.cli.psutil.net_if_addrs",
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

        assert result == "read_only"

    def test_select_upload_directory(self):
        cli = create_cli(inputs=["2"])

        result = cli._choose_remote_directory("upload")

        assert result == "write_only"

    def test_cancel_directory_selection(self):
        cli = create_cli(inputs=["0"])

        result = cli._choose_remote_directory("download")

        assert result is None
