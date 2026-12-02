
import pytest

from pathlib import Path

from tftp_client.file_manager import (
    FileManager,
    FileManagerError,
    DownloadFileExistsError,
)


class TestDownload:

    def test_prepare_download_creates_temporary_file(self, tmp_path):
        manager = FileManager(tmp_path)

        download = manager.prepare_download("example.txt")

        try:
            assert download.temporary_path is not None
            assert download.temporary_path.exists()
            assert download.temporary_path.parent == tmp_path
            assert not download.target_path.exists()
        finally:
            download.cleanup()

    def test_download_commit_creates_file(self, tmp_path):
        manager = FileManager(tmp_path)

        with manager.prepare_download("example.txt") as download:
            download.write(b"Hello, ")
            download.write(b"world!")
            download.commit()

        target = tmp_path / "example.txt"

        assert target.exists()
        assert target.read_bytes() == b"Hello, world!"

    def test_download_overwrite_replaces_existing_file(self, tmp_path):
        manager = FileManager(tmp_path)

        target = tmp_path / "example.txt"
        target.write_bytes(b"Old content")

        with manager.prepare_download(
            "example.txt",
            overwrite=True,
        ) as download:
            download.write(b"New content")

            # The old file must remain untouched before commit.
            assert target.read_bytes() == b"Old content"

            download.commit()

        assert target.read_bytes() == b"New content"

    def test_download_rejects_existing_file_without_overwrite(
        self,
        tmp_path,
    ):
        manager = FileManager(tmp_path)

        target = tmp_path / "example.txt"
        target.write_bytes(b"Old content")

        with pytest.raises(DownloadFileExistsError):
            manager.prepare_download("example.txt")

        assert target.read_bytes() == b"Old content"

    def test_download_cleanup_removes_temporary_file(self, tmp_path):
        manager = FileManager(tmp_path)

        download = manager.prepare_download("example.txt")
        temporary_path = download.temporary_path

        assert temporary_path is not None
        assert temporary_path.exists()

        download.cleanup()

        assert not temporary_path.exists()
        assert not (tmp_path / "example.txt").exists()

    def test_context_manager_cleans_up_on_error(self, tmp_path):
        manager = FileManager(tmp_path)

        temporary_path = None

        with pytest.raises(RuntimeError):
            with manager.prepare_download("example.txt") as download:
                temporary_path = download.temporary_path
                download.write(b"Partial content")

                raise RuntimeError("Simulated transfer failure")

        assert temporary_path is not None
        assert not temporary_path.exists()
        assert not (tmp_path / "example.txt").exists()

    def test_download_does_not_overwrite_file_created_during_transfer(
        self,
        tmp_path,
    ):
        manager = FileManager(tmp_path)

        target = tmp_path / "example.txt"

        with manager.prepare_download("example.txt") as download:
            download.write(b"Downloaded content")

            # Another process creates the destination during transfer.
            target.write_bytes(b"Existing content")

            with pytest.raises(DownloadFileExistsError):
                download.commit()

        assert target.read_bytes() == b"Existing content"

    @pytest.mark.parametrize(
        "filename",
        [
            "",
            ".",
            "..",
            "../secret.txt",
            "folder/file.txt",
            "folder\\file.txt",
            "invalid\0name.txt",
        ],
    )
    def test_rejects_invalid_download_filename(
        self,
        tmp_path,
        filename,
    ):
        manager = FileManager(tmp_path)

        with pytest.raises(FileManagerError):
            manager.prepare_download(filename)

    def test_rejects_missing_download_directory(self, tmp_path):
        directory = tmp_path / "missing"
        manager = FileManager(directory)

        with pytest.raises(FileManagerError):
            manager.prepare_download("example.txt")

        assert not directory.exists()

    def test_rejects_directory_as_download_destination(self, tmp_path):
        manager = FileManager(tmp_path)

        (tmp_path / "folder").mkdir()

        with pytest.raises(FileManagerError):
            manager.prepare_download("folder", overwrite=True)


class TestUpload:

    def test_open_upload_file(self, tmp_path):
        manager = FileManager(tmp_path)

        source = tmp_path / "example.txt"
        source.write_bytes(b"Hello, world!")

        with manager.open_upload(source) as upload:
            assert upload.path == source.resolve()
            assert upload.filename == "example.txt"
            assert upload.size == 13
            assert upload.file.read() == b"Hello, world!"

    def test_upload_uses_basename(self, tmp_path):
        manager = FileManager(tmp_path)

        directory = tmp_path / "documents"
        directory.mkdir()

        source = directory / "report.txt"
        source.write_text("Report content")

        with manager.open_upload(source) as upload:
            assert upload.filename == "report.txt"
            assert "/" not in upload.filename

    def test_upload_accepts_relative_path(self, tmp_path, monkeypatch):
        manager = FileManager(tmp_path)

        source = tmp_path / "example.txt"
        source.write_bytes(b"Content")

        monkeypatch.chdir(tmp_path)

        with manager.open_upload("example.txt") as upload:
            assert upload.filename == "example.txt"
            assert upload.size == 7

    def test_rejects_nonexistent_upload_file(self, tmp_path):
        manager = FileManager(tmp_path)

        with pytest.raises(FileManagerError):
            manager.open_upload(tmp_path / "missing.txt")

    def test_rejects_directory_as_upload_source(self, tmp_path):
        manager = FileManager(tmp_path)

        directory = tmp_path / "documents"
        directory.mkdir()

        with pytest.raises(FileManagerError):
            manager.open_upload(directory)

    def test_upload_file_is_closed_after_context(self, tmp_path):
        manager = FileManager(tmp_path)

        source = tmp_path / "example.txt"
        source.write_bytes(b"Content")

        with manager.open_upload(source) as upload:
            file = upload.file
            assert not file.closed

        assert file.closed
