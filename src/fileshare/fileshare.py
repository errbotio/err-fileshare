import shutil
from pathlib import Path

from errbot import BotPlugin, botcmd
from errbot.backends.base import Message, Stream


class FileShare(BotPlugin):
    """Make a shared folder available to exchange files over chat."""

    def activate(self) -> None:
        super().activate()
        self.fileshare_path.mkdir(parents=True, exist_ok=True)

    @property
    def fileshare_path(self) -> Path:
        return Path(self.bot_config.BOT_DATA_DIR) / "public"

    def target(self, name: str) -> Path | None:
        """Resolve *name* within the shared folder, rejecting traversal attempts."""
        cleaned = name.strip()
        if not cleaned or "\x00" in cleaned:
            self.log.warning("Refused the filename '%s': is it an injection attempt?", name)
            return None

        candidate = Path(cleaned)
        if candidate.is_absolute() or ".." in candidate.parts:
            self.log.warning("Refused the filename '%s': is it an injection attempt?", name)
            return None

        base_dir = self.fileshare_path.resolve()
        try:
            full_path = (base_dir / candidate).resolve()
        except OSError:
            self.log.warning("Refused the filename '%s': is it an injection attempt?", name)
            return None

        if full_path == base_dir or not full_path.is_relative_to(base_dir):
            self.log.warning("Refused the filename '%s': is it an injection attempt?", name)
            return None

        return full_path

    def callback_stream(self, stream: Stream) -> None:
        """Accept and save an incoming file stream into the shared folder."""
        if not stream.name:
            self.log.info("Anonymous stream, I can't save that")
            stream.reject()
            return

        self.log.debug("Receiving the file '%s'", stream.name)
        destination_path = self.target(stream.name)
        if destination_path is None or destination_path.is_dir():
            stream.reject()
            self.send(stream.identifier, f"Invalid filename {stream.name}.")
            return

        stream.accept()
        try:
            destination_path.parent.mkdir(parents=True, exist_ok=True)
            with destination_path.open("wb") as destination:
                shutil.copyfileobj(stream, destination)
        except OSError:
            self.log.exception("Failed to save incoming file '%s'", stream.name)
            stream.error("Failed to save file.")
            self.send(stream.identifier, f"Failed to save file {stream.name}.")
            return

        stream.success()
        self.send(stream.identifier, f"File {stream.name} well received.")

    @botcmd
    def download(self, msg: Message, args: str) -> str:
        """Download a file from the shared folder."""
        filename = args.strip()
        target = self.target(filename)
        if target is None:
            return f"Invalid filename '{filename}'"

        if not target.is_file():
            return f"File not found {filename}"

        if not callable(getattr(self._bot, "send_stream_request", None)):
            return f"File transfers are not supported by the '{self.mode}' backend."

        fsource = target.open("rb")
        try:
            stream = self.send_stream_request(
                msg.frm,
                fsource,
                name=filename,
                size=target.stat().st_size,
            )
        except NotImplementedError:
            fsource.close()
            return f"File transfers are not supported by the '{self.mode}' backend."
        except Exception:
            fsource.close()
            raise
        if stream is None:
            fsource.close()
        return "File request sent"

    @botcmd
    def ls(self, msg: Message, args: str) -> str:
        """List files available in the shared folder."""
        base_dir = self.fileshare_path
        if not base_dir.exists():
            return "No files available."

        files = sorted(path.relative_to(base_dir).as_posix() for path in base_dir.rglob("*") if path.is_file())
        if not files:
            return "No files available."
        return "\n".join(files)
