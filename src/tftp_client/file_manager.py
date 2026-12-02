
import os
import stat
import tempfile

from pathlib import Path
from typing import BinaryIO

from tftp_client.config import get_client_files_directory


class FileManagerError(Exception):
    """Raised when a local file operation fails."""


class DownloadFileExistsError(FileManagerError):
    """Raised when a download target already exists."""


class DownloadTarget:
    """Manages a temporary file used for downloading."""

    def __init__(
        self,
        target_path: Path,
        temporary_path: Path,
        file: BinaryIO,
        overwrite: bool,
    ) -> None:
        self.target_path = target_path
        self.temporary_path: Path | None = temporary_path
        self._file = file
        self._overwrite = overwrite
        self._committed = False

    def write(self, data: bytes) -> None:
        """Write received bytes to the temporary file."""

        if self._file.closed:
            raise FileManagerError("Download file is already closed")

        if not isinstance(data, bytes):
            raise TypeError("Download data must be bytes")

        try:
            self._file.write(data)
        except OSError as exc:
            raise FileManagerError(
                f"Could not write downloaded data: {exc}"
            ) from exc


    def commit(self) -> None:
        """Finish the download and move the temporary file to its destination."""

        if self._committed:
            raise FileManagerError("Download is already committed")

        if self._file.closed:
            raise FileManagerError("Download file is already closed")

        temporary_path = self.temporary_path

        if temporary_path is None:
            raise FileManagerError("Temporary file is unavailable")

        try:
            self._file.flush()
            os.fsync(self._file.fileno())
            self._file.close()

            if self._overwrite:
                os.replace(temporary_path, self.target_path)
                self.temporary_path = None
            else:
                os.link(temporary_path, self.target_path)
                self._committed = True

                try:
                    temporary_path.unlink()
                finally:
                    self.temporary_path = None

            self._committed = True

        except FileExistsError as exc:
            raise DownloadFileExistsError(
                f"File already exists: {self.target_path.name}"
            ) from exc
        except OSError as exc:
            raise FileManagerError(
                f"Could not finalize downloaded file: {exc}"
            ) from exc


    def cleanup(self) -> None:
        """Close the temporary file and remove it if it still exists."""

        if not self._file.closed:
            try:
                self._file.close()
            except OSError:
                pass

        if self.temporary_path is not None:
            try:
                self.temporary_path.unlink(missing_ok=True)
            except OSError:
                pass

            self.temporary_path = None

    def __enter__(self) -> "DownloadTarget":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        if not self._committed:
            self.cleanup()


class UploadSource:
    """Represents an opened local file prepared for uploading."""

    def __init__(self, path: Path, file: BinaryIO, size: int) -> None:
        self.path = path
        self.filename = path.name
        self.file = file
        self.size = size

    def close(self) -> None:
        self.file.close()

    def __enter__(self) -> "UploadSource":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()


class FileManager:
    """Validates and manages local files used by TFTP transfers."""

    def __init__(
        self,
        client_files_directory: Path | None = None,
    ) -> None:
        self.client_files_directory = (
            Path(client_files_directory)
            if client_files_directory is not None
            else get_client_files_directory()
        )

    @staticmethod
    def _validate_filename(filename: str) -> None:
        """Ensure that a remote filename cannot escape the target directory."""

        if not isinstance(filename, str):
            raise FileManagerError("Filename must be a string")

        if not filename or filename in {".", ".."}:
            raise FileManagerError("Invalid filename")

        if "\0" in filename:
            raise FileManagerError("Filename cannot contain null bytes")

        if "/" in filename or "\\" in filename:
            raise FileManagerError(
                "Filename must not contain directory separators"
            )

    def _validate_download_directory(self) -> None:
        """Check that the download directory exists and is usable."""

        directory = self.client_files_directory

        if not directory.exists():
            raise FileManagerError(
                f"Download directory does not exist: {directory}"
            )

        if not directory.is_dir():
            raise FileManagerError(
                f"Download path is not a directory: {directory}"
            )

        if not os.access(directory, os.W_OK | os.X_OK):
            raise FileManagerError(
                f"Download directory is not writable: {directory}"
            )

    def prepare_download(
        self,
        filename: str,
        overwrite: bool = False,
    ) -> DownloadTarget:
        """
        Prepare a temporary download file inside client_files/.

        The existing destination is not modified until commit().
        """

        self._validate_filename(filename)
        self._validate_download_directory()

        target_path = self.client_files_directory / filename

        if target_path.is_dir():
            raise FileManagerError(
                f"Destination is a directory: {filename}"
            )

        if os.path.lexists(target_path) and not overwrite:
            raise DownloadFileExistsError(
                f"File already exists: {filename}"
            )

        try:
            file_descriptor, temporary_name = tempfile.mkstemp(
                prefix=f".{filename}.",
                suffix=".part",
                dir=self.client_files_directory,
            )

            temporary_path = Path(temporary_name)

            try:
                file = os.fdopen(file_descriptor, "wb")
            except OSError:
                os.close(file_descriptor)
                temporary_path.unlink(missing_ok=True)
                raise

            return DownloadTarget(
                target_path=target_path,
                temporary_path=temporary_path,
                file=file,
                overwrite=overwrite,
            )

        except OSError as exc:
            raise FileManagerError(
                f"Could not prepare download: {exc}"
            ) from exc

    def open_upload(self, path: str | Path) -> UploadSource:
        """
        Validate and open a local file for uploading.

        The returned object contains the file's basename and size.
        """

        try:
            source_path = Path(path).expanduser().resolve(strict=True)
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            raise FileManagerError(
                f"File does not exist or cannot be accessed: {path}"
            ) from exc

        try:
            file = open(source_path, "rb")
        except OSError as exc:
            raise FileManagerError(
                f"Could not open file for reading: {exc}"
            ) from exc

        try:
            file_stat = os.fstat(file.fileno())

            if not stat.S_ISREG(file_stat.st_mode):
                raise FileManagerError(
                    "Selected path is not a regular file"
                )

            return UploadSource(
                path=source_path,
                file=file,
                size=file_stat.st_size,
            )

        except Exception:
            file.close()
            raise
