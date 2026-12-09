
import ipaddress
import socket

from pathlib import Path
from typing import Callable

import psutil

from config import (
    AppConfig,
    ERROR_ACCESS_VIOLATION,
    ERROR_FILE_EXISTS,
    ERROR_FILE_NOT_FOUND,
)
from file_manager import (
    FileManager,
    FileManagerError,
)
from network import (
    NetworkError,
    TransferTimeout,
    UDPTransport,
)
from progress import ProgressDisplay
from transfer import (
    TFTPServerError,
    TransferCancelled,
    TransferClient,
    TransferError,
    TransferResult,
)


ACCESS_DENIED_MESSAGE = (
    "Отказ в доступе. Убедитесь, что действие разрешено "
    "для выбранной директории."
)


class ConsoleCLI:
    """Interactive console interface for the TFTP client."""

    REMOTE_DIRECTORIES = {
        "download": ("read_write", "write_only", "read_only"),
        "upload": ("read_write", "write_only", "read_only"),
    }

    def __init__(
        self,
        config: AppConfig,
        file_manager: FileManager,
        client_files_directory: Path,
        input_func: Callable[[str], str] | None = None,
        output_func: Callable[[str], None] | None = None,
    ) -> None:
        self.config = config
        self.file_manager = file_manager
        self.client_files_directory = Path(client_files_directory)

        self._input = input_func if input_func is not None else input
        self._print = output_func if output_func is not None else print

    def run(self) -> None:
        """Start the interactive application."""

        self._print("=" * 42)
        self._print("                 TFTP CLIENT")
        self._print("=" * 42)

        try:
            self._select_local_ip()
            self._configure_server(initial=True)
            self._main_menu()

        except (KeyboardInterrupt, EOFError):
            self._print("\nЗавершение работы клиента.")

        except RuntimeError as exc:
            self._print(f"\nОшибка конфигурации: {exc}")

    def _select_local_ip(self) -> None:
        """Let the user select a local IPv4 address."""

        addresses = self._get_local_ipv4_addresses()

        if not addresses:
            raise RuntimeError(
                "Не удалось обнаружить локальные IPv4-адреса."
            )

        self._print("\nДоступные локальные IPv4-адреса:")

        for index, (interface, address) in enumerate(
            addresses,
            start=1,
        ):
            self._print(
                f"  {index}. {interface}: {address}"
            )

        while True:
            choice = self._input(
                "\nВыберите сетевой интерфейс: "
            ).strip()

            try:
                index = int(choice)
            except ValueError:
                self._print("Введите номер из списка.")
                continue

            if 1 <= index <= len(addresses):
                self.config.local_ip = addresses[index - 1][1]
                self._print(
                    f"Выбран локальный адрес: {self.config.local_ip}"
                )
                return

            self._print("Такого номера нет в списке.")

    @staticmethod
    def _get_local_ipv4_addresses() -> list[tuple[str, str]]:
        """Return available local IPv4 addresses with interface names."""

        result: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()

        for interface, interface_addresses in (
            psutil.net_if_addrs().items()
        ):
            for address in interface_addresses:
                if address.family != socket.AF_INET:
                    continue

                item = (interface, address.address)

                if item in seen:
                    continue

                seen.add(item)
                result.append(item)

        return result

    def _configure_server(self, initial: bool = False) -> None:
        """Ask for the server IPv4 address and UDP port."""

        self._print("\nНастройка TFTP-сервера")

        while True:
            current_ip = self.config.server_ip

            if current_ip is None:
                prompt = "IPv4-адрес сервера: "
            else:
                prompt = f"IPv4-адрес сервера [{current_ip}]: "

            raw_ip = self._input(prompt).strip()

            if not raw_ip and current_ip is not None:
                server_ip = current_ip
            else:
                try:
                    server_ip = str(ipaddress.IPv4Address(raw_ip))
                except ipaddress.AddressValueError:
                    self._print("Некорректный IPv4-адрес.")
                    continue

            break

        while True:
            raw_port = self._input(
                f"Порт сервера [{self.config.server_port}]: "
            ).strip()

            if not raw_port:
                server_port = self.config.server_port
            else:
                try:
                    server_port = int(raw_port)
                except ValueError:
                    self._print("Порт должен быть целым числом.")
                    continue

            if not 1 <= server_port <= 65535:
                self._print("Порт должен быть в диапазоне 1–65535.")
                continue

            break

        self.config.server_ip = server_ip
        self.config.server_port = server_port

        self._print(
            f"Сервер: {self.config.server_ip}:{self.config.server_port}"
        )

    def _main_menu(self) -> None:
        """Display the main menu and process user choices."""

        while True:
            self._print("\n" + "=" * 42)
            self._print("Главное меню")
            self._print("=" * 42)
            self._print("1. Скачать файл")
            self._print("2. Загрузить файл")
            self._print("3. Изменить адрес или порт сервера")
            self._print("4. Выход")

            choice = self._input("\nВыберите действие: ").strip()

            if choice == "1":
                self._download()
            elif choice == "2":
                self._upload()
            elif choice == "3":
                self._configure_server()
            elif choice == "4":
                self._print("Завершение работы клиента.")
                return
            else:
                self._print("Неизвестная команда. Попробуйте ещё раз.")

    def _choose_remote_directory(
        self,
        operation: str,
    ) -> str | None:
        """Let the user choose a remote directory."""

        directories = self.REMOTE_DIRECTORIES[operation]

        self._print("\nУдалённые директории:")

        for index, directory in enumerate(directories, start=1):
            self._print(f"  {index}. {directory}")

        self._print("  0. Отмена")

        while True:
            choice = self._input(
                "\nВыберите директорию: "
            ).strip()

            if choice == "0":
                return None

            try:
                index = int(choice)
            except ValueError:
                self._print("Введите номер из списка.")
                continue

            if 1 <= index <= len(directories):
                return directories[index - 1]

            self._print("Такого номера нет в списке.")

    @staticmethod
    def _is_valid_filename(filename: str) -> bool:
        """Check that a filename is a single safe path component."""

        if not filename or filename in {".", ".."}:
            return False

        if "/" in filename or "\\" in filename:
            return False

        if any(ord(character) < 32 for character in filename):
            return False

        return True

    def _prompt_remote_filename(self) -> str | None:
        """Ask for a remote filename."""

        while True:
            filename = self._input(
                "\nИмя удалённого файла (пустая строка — отмена): "
            ).strip()

            if not filename:
                return None

            if self._is_valid_filename(filename):
                return filename

            self._print(
                "Укажите только имя файла, без директорий."
            )

    def _create_transport(self) -> UDPTransport:
        """Create a fresh UDP transport for one transfer."""

        if self.config.local_ip is None:
            raise RuntimeError("Не выбран локальный IPv4-адрес.")

        if self.config.server_ip is None:
            raise RuntimeError("Не задан адрес TFTP-сервера.")

        return UDPTransport(
            local_ip=self.config.local_ip,
            server_ip=self.config.server_ip,
            server_port=self.config.server_port,
        )

    def _download(self) -> None:
        """Run the interactive file download workflow."""

        remote_directory = self._choose_remote_directory("download")

        if remote_directory is None:
            return

        while True:
            filename = self._prompt_remote_filename()

            if filename is None:
                return

            destination = self.client_files_directory / filename
            overwrite = False

            if destination.exists():
                if not destination.is_file():
                    self._print(
                        "По этому пути находится не обычный файл. "
                        "Выберите другое имя."
                    )
                    continue

                overwrite = self._ask_yes_no(
                    f"Файл {filename} уже существует. Перезаписать?"
                )

                if not overwrite:
                    self._print("Выберите другое имя файла.")
                    continue

            try:
                target = self.file_manager.prepare_download(
                    filename,
                    overwrite=overwrite,
                )
            except FileManagerError as exc:
                self._print(f"Ошибка подготовки файла: {exc}")
                return

            try:
                transport = self._create_transport()
            except (NetworkError, ValueError, RuntimeError) as exc:
                target.cleanup()
                self._print(f"Ошибка сети: {exc}")
                return

            remote_path = f"{remote_directory}/{filename}"

            self._print(
                f"\nНачинается скачивание: {remote_path}"
            )

            try:
                client = TransferClient(
                    transport,
                    ProgressDisplay(),
                )

                result = client.download(remote_path, target)

                self._print_transfer_result(
                    "Файл успешно скачан.",
                    result,
                )
                return

            except TransferCancelled:
                self._print("\nСкачивание отменено.")
                return

            except TFTPServerError as exc:
                self._print(
                    f"\nОшибка сервера ({exc.error_code}): "
                    f"{exc.message}"
                )

                if exc.error_code == ERROR_ACCESS_VIOLATION:
                    self._print(ACCESS_DENIED_MESSAGE)
                    return

                if exc.error_code == ERROR_FILE_NOT_FOUND:
                    self._print(
                        "Попробуйте указать другое имя файла."
                    )
                    continue

                return

            except (TransferTimeout, NetworkError) as exc:
                self._print(f"\nСетевая ошибка: {exc}")
                return

            except TransferError as exc:
                self._print(f"\nОшибка передачи: {exc}")
                return

    def _upload(self) -> None:
        """Run the interactive file upload workflow."""

        remote_directory = self._choose_remote_directory("upload")

        if remote_directory is None:
            return

        while True:
            raw_path = self._input(
                "\nПуть к локальному файлу "
                "(пустая строка — отмена): "
            ).strip()

            if not raw_path:
                return

            local_path = Path(raw_path).expanduser()

            # Без пути (только имя файла) — ищем в client_files/,
            # куда клиент складывает скачанные файлы.
            if not local_path.is_absolute() and local_path.name == raw_path:
                candidate = self.client_files_directory / raw_path

                if candidate.exists():
                    local_path = candidate

            try:
                source = self.file_manager.open_upload(local_path)
            except FileManagerError as exc:
                self._print(f"Не удалось открыть файл: {exc}")
                continue

            remote_path = f"{remote_directory}/{source.filename}"

            try:
                transport = self._create_transport()
            except (NetworkError, ValueError, RuntimeError) as exc:
                source.close()
                self._print(f"Ошибка сети: {exc}")
                return

            self._print(
                f"\nНачинается загрузка: {source.filename}"
            )

            try:
                client = TransferClient(
                    transport,
                    ProgressDisplay(),
                )

                result = client.upload(remote_path, source)

                self._print_transfer_result(
                    "Файл успешно загружен.",
                    result,
                )
                return

            except TransferCancelled:
                self._print("\nЗагрузка отменена.")
                return

            except TFTPServerError as exc:
                self._print(
                    f"\nОшибка сервера ({exc.error_code}): "
                    f"{exc.message}"
                )

                if exc.error_code == ERROR_ACCESS_VIOLATION:
                    self._print(ACCESS_DENIED_MESSAGE)
                    return

                if exc.error_code == ERROR_FILE_EXISTS:
                    self._print(
                        "Файл уже существует на сервере. "
                        "Укажите другой локальный файл."
                    )
                    continue

                return

            except (TransferTimeout, NetworkError) as exc:
                self._print(f"\nСетевая ошибка: {exc}")
                return

            except TransferError as exc:
                self._print(f"\nОшибка передачи: {exc}")
                return

    def _ask_yes_no(self, question: str) -> bool:
        """Ask a yes/no question."""

        while True:
            answer = self._input(
                f"{question} [y/n]: "
            ).strip().lower()

            if answer in {"y", "yes", "д", "да"}:
                return True

            if answer in {"n", "no", "н", "нет"}:
                return False

            self._print("Введите y или n.")

    def _print_transfer_result(
        self,
        message: str,
        result: TransferResult,
    ) -> None:
        """Display information about a completed transfer."""

        self._print(f"\n{message}")
        self._print(f"Файл: {result.filename}")
        self._print(f"Размер: {result.size} байт")
        self._print(f"Время передачи: {result.duration:.2f} сек.")
