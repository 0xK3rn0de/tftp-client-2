
import io

import pytest

from tftp_client.progress import ProgressDisplay


class TestDownloadProgress:

    def test_displays_received_bytes(self):
        output = io.StringIO()
        progress = ProgressDisplay(output)

        progress.update_download(1024)

        assert output.getvalue() == "\rПолучено: 1024 байт"

    def test_updates_existing_line(self):
        output = io.StringIO()
        progress = ProgressDisplay(output)

        progress.update_download(100)
        progress.update_download(200)

        assert output.getvalue() == (
            "\rПолучено: 100 байт"
            "\rПолучено: 200 байт"
        )

    def test_clears_progress_line(self):
        output = io.StringIO()
        progress = ProgressDisplay(output)

        progress.update_download(1024)
        progress.clear()

        expected = (
            "\rПолучено: 1024 байт"
            "\r"
            + (" " * len("Получено: 1024 байт"))
            + "\r"
        )

        assert output.getvalue() == expected

    def test_clear_does_nothing_when_line_is_empty(self):
        output = io.StringIO()
        progress = ProgressDisplay(output)

        progress.clear()

        assert output.getvalue() == ""


class TestUploadProgress:

    def test_displays_upload_percentage(self):
        output = io.StringIO()
        progress = ProgressDisplay(output)

        progress.update_upload(
            sent_bytes=512,
            total_bytes=1024,
        )

        assert output.getvalue() == (
            "\r 50.00% (512 / 1024 байт)"
        )

    def test_displays_complete_upload(self):
        output = io.StringIO()
        progress = ProgressDisplay(output)

        progress.update_upload(
            sent_bytes=1024,
            total_bytes=1024,
        )

        assert output.getvalue() == (
            "\r100.00% (1024 / 1024 байт)"
        )

    def test_displays_empty_file_upload(self):
        output = io.StringIO()
        progress = ProgressDisplay(output)

        progress.update_upload(
            sent_bytes=0,
            total_bytes=0,
        )

        assert output.getvalue() == (
            "\r100.00% (0 / 0 байт)"
        )

    def test_rejects_sent_bytes_greater_than_total(self):
        output = io.StringIO()
        progress = ProgressDisplay(output)

        with pytest.raises(ValueError):
            progress.update_upload(
                sent_bytes=1025,
                total_bytes=1024,
            )


class TestProgressValidation:

    @pytest.mark.parametrize(
        "value",
        [-1, 1.5, True, "100"],
    )
    def test_rejects_invalid_download_byte_count(self, value):
        progress = ProgressDisplay(io.StringIO())

        with pytest.raises(ValueError):
            progress.update_download(value)

    @pytest.mark.parametrize(
        "sent_bytes, total_bytes",
        [
            (-1, 100),
            (0, -1),
            (1.5, 100),
            (True, 100),
            (101, 100),
        ],
    )
    def test_rejects_invalid_upload_byte_count(
        self,
        sent_bytes,
        total_bytes,
    ):
        progress = ProgressDisplay(io.StringIO())

        with pytest.raises(ValueError):
            progress.update_upload(
                sent_bytes,
                total_bytes,
            )
