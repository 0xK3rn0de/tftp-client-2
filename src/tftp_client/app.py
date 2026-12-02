
from tftp_client.config import (
    AppConfig,
    get_client_files_directory,
)
from tftp_client.file_manager import FileManager
from tftp_client.cli import ConsoleCLI


def main() -> None:
    """Application entry point."""

    config = AppConfig()

    client_files_directory = get_client_files_directory()
    file_manager = FileManager(
        client_files_directory=client_files_directory,
    )

    cli = ConsoleCLI(
        config=config,
        file_manager=file_manager,
        client_files_directory=client_files_directory,
    )

    cli.run()


if __name__ == "__main__":
    main()
