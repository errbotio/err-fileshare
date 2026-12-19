import importlib.metadata
import io
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from errbot.backends.base import (
    STREAM_ERROR,
    STREAM_REJECTED,
    STREAM_SUCCESSFULLY_TRANSFERED,
    Stream,
)
from errbot.utils import entry_point_plugins, find_roots

pytest_plugins = ["errbot.backends.test"]


class TestPackaging:
    def test_entry_point_registered(self):
        eps = importlib.metadata.entry_points(group="errbot.plugins")
        names = [ep.name for ep in eps]
        assert "fileshare" in names

        ep = next(ep for ep in eps if ep.name == "fileshare")
        plugin_cls = ep.load()
        assert plugin_cls.__name__ == "FileShare"

    def test_entry_point_discovers_plug_file(self):
        paths = entry_point_plugins("errbot.plugins")
        plug_files = [Path(p) / "fileshare.plug" for p in paths if (Path(p) / "fileshare.plug").exists()]
        assert plug_files, "Expected fileshare.plug to be discoverable via errbot.plugins entry point"

    def test_repo_root_discovers_plug_file(self):
        repo_root = Path(__file__).resolve().parent.parent
        roots = find_roots(str(repo_root))
        expected = str(repo_root / "src" / "fileshare")
        assert expected in roots


class TestFileshareCommands:
    def _plugin(self, testbot):
        return testbot.bot.plugin_manager.plugins["Fileshare"]

    def test_plugin_loads_and_shows_in_status(self, testbot):
        testbot.push_message("!status plugins")
        assert "Fileshare" in testbot.pop_message()
        plugin = self._plugin(testbot)
        assert plugin.fileshare_path.is_dir()

    @pytest.mark.parametrize("name", ["hello.txt", "nested/file.txt", "  spaced.txt  "])
    def test_target_valid_names(self, testbot, name):
        plugin = self._plugin(testbot)
        resolved = plugin.target(name)
        assert resolved is not None
        assert resolved.is_relative_to(plugin.fileshare_path.resolve())
        assert resolved.name == Path(name.strip()).name

    @pytest.mark.parametrize(
        "name",
        [
            "",
            "   ",
            ".",
            "./",
            "..",
            "../secret.txt",
            "sub/../secret.txt",
            "/etc/passwd",
            "bad\x00name.txt",
        ],
    )
    def test_target_rejects_invalid_names(self, testbot, name):
        plugin = self._plugin(testbot)
        assert plugin.target(name) is None

    def test_target_rejects_escaping_symlink(self, testbot, tmp_path):
        plugin = self._plugin(testbot)
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_text("top-secret")
        escape_link = plugin.fileshare_path / "escape"
        escape_link.symlink_to(outside)

        assert plugin.target("escape/secret.txt") is None

    def test_ls_empty(self, testbot):
        testbot.push_message("!ls")
        assert testbot.pop_message() == "No files available."

    def test_ls_when_folder_missing(self, testbot):
        plugin = self._plugin(testbot)
        plugin.fileshare_path.rmdir()

        testbot.push_message("!ls")
        assert testbot.pop_message() == "No files available."

    def test_ls_lists_files_sorted(self, testbot):
        plugin = self._plugin(testbot)
        (plugin.fileshare_path / "zebra.txt").write_text("z")
        (plugin.fileshare_path / "alpha.txt").write_text("a")
        subdir = plugin.fileshare_path / "docs"
        subdir.mkdir()
        (subdir / "readme.md").write_text("doc")

        testbot.push_message("!ls")
        assert testbot.pop_message() == "alpha.txt\ndocs/readme.md\nzebra.txt"

    def test_download_success(self, testbot):
        plugin = self._plugin(testbot)
        payload = b"hello fileshare"
        (plugin.fileshare_path / "sample.txt").write_bytes(payload)

        testbot.push_message("!download sample.txt")
        streamed_bytes = testbot.pop_message()
        reply = testbot.pop_message()

        assert streamed_bytes == payload
        assert reply == "File request sent"

    def test_download_missing_file(self, testbot):
        testbot.push_message("!download nonexistent.txt")
        assert testbot.pop_message() == "File not found nonexistent.txt"

    def test_download_directory_returns_not_found(self, testbot):
        plugin = self._plugin(testbot)
        (plugin.fileshare_path / "subdir").mkdir()

        testbot.push_message("!download subdir")
        assert testbot.pop_message() == "File not found subdir"

    @pytest.mark.parametrize(
        ("cmd", "expected"),
        [
            ("!download", "Invalid filename ''"),
            ("!download ../secret.txt", "Invalid filename '../secret.txt'"),
            ("!download /etc/passwd", "Invalid filename '/etc/passwd'"),
        ],
    )
    def test_download_invalid_filename(self, testbot, cmd, expected):
        testbot.push_message(cmd)
        assert testbot.pop_message() == expected

    def test_download_keeps_file_open_for_async_stream(self, testbot):
        plugin = self._plugin(testbot)
        payload = b"async transfer content"
        (plugin.fileshare_path / "async.bin").write_bytes(payload)

        captured_fsource = None

        def fake_send_stream_request(user, fsource, name=None, size=None, stream_type=None):
            nonlocal captured_fsource
            captured_fsource = fsource
            return MagicMock(spec=Stream)

        with patch.object(plugin, "send_stream_request", side_effect=fake_send_stream_request) as mock_send:
            testbot.push_message("!download async.bin")
            reply = testbot.pop_message()

        assert reply == "File request sent"
        mock_send.assert_called_once()
        assert captured_fsource is not None
        assert not captured_fsource.closed
        assert captured_fsource.read() == payload
        captured_fsource.close()

    def test_download_closes_file_on_stream_error(self, testbot):
        plugin = self._plugin(testbot)
        (plugin.fileshare_path / "fail.bin").write_bytes(b"data")

        captured_fsource = None

        def failing_send_stream_request(user, fsource, name=None, size=None, stream_type=None):
            nonlocal captured_fsource
            captured_fsource = fsource
            raise RuntimeError("stream failed")

        with patch.object(plugin, "send_stream_request", side_effect=failing_send_stream_request):
            testbot.push_message("!download fail.bin")
            reply = testbot.pop_message()

        assert "stream failed" in reply
        assert captured_fsource is not None
        assert captured_fsource.closed

    def test_download_unsupported_backend_missing_method(self, testbot):
        plugin = self._plugin(testbot)
        (plugin.fileshare_path / "sample.txt").write_bytes(b"data")

        with patch.object(plugin._bot, "send_stream_request", None):
            testbot.push_message("!download sample.txt")
            reply = testbot.pop_message()

        assert reply == f"File transfers are not supported by the '{plugin.mode}' backend."

    def test_download_unsupported_backend_not_implemented(self, testbot):
        plugin = self._plugin(testbot)
        (plugin.fileshare_path / "sample.txt").write_bytes(b"data")

        with patch.object(plugin, "send_stream_request", side_effect=NotImplementedError):
            testbot.push_message("!download sample.txt")
            reply = testbot.pop_message()

        assert reply == f"File transfers are not supported by the '{plugin.mode}' backend."

    def test_callback_stream_saves_file(self, testbot):
        plugin = self._plugin(testbot)
        payload = b"uploaded file bytes"
        stream = Stream(testbot.bot.sender, io.BytesIO(payload), name="upload.txt", size=len(payload))

        plugin.callback_stream(stream)

        assert stream.status == STREAM_SUCCESSFULLY_TRANSFERED
        assert (plugin.fileshare_path / "upload.txt").read_bytes() == payload
        assert testbot.pop_message() == "File upload.txt well received."

    def test_callback_stream_via_bot_tee(self, testbot):
        plugin = self._plugin(testbot)
        payload = b"streamed through tee"
        stream = Stream(testbot.bot.sender, io.BytesIO(payload), name="tee_upload.txt", size=len(payload))

        testbot.bot.callback_stream(stream)

        assert testbot.pop_message() == "File tee_upload.txt well received."
        assert (plugin.fileshare_path / "tee_upload.txt").read_bytes() == payload

    def test_callback_stream_nested_path(self, testbot):
        plugin = self._plugin(testbot)
        payload = b"nested bytes"
        stream = Stream(testbot.bot.sender, io.BytesIO(payload), name="nested/dir/upload.txt", size=len(payload))

        plugin.callback_stream(stream)

        assert stream.status == STREAM_SUCCESSFULLY_TRANSFERED
        assert (plugin.fileshare_path / "nested" / "dir" / "upload.txt").read_bytes() == payload
        assert testbot.pop_message() == "File nested/dir/upload.txt well received."

    @pytest.mark.parametrize("name", [None, ""])
    def test_callback_stream_anonymous_rejected(self, testbot, name):
        plugin = self._plugin(testbot)
        stream = Stream(testbot.bot.sender, io.BytesIO(b"data"), name=name)

        plugin.callback_stream(stream)

        assert stream.status == STREAM_REJECTED
        assert list(plugin.fileshare_path.iterdir()) == []

    @pytest.mark.parametrize("name", ["../evil.txt", "/etc/passwd", "a/../b.txt"])
    def test_callback_stream_invalid_filename_rejected(self, testbot, name):
        plugin = self._plugin(testbot)
        stream = Stream(testbot.bot.sender, io.BytesIO(b"data"), name=name)

        plugin.callback_stream(stream)

        assert stream.status == STREAM_REJECTED
        assert testbot.pop_message() == f"Invalid filename {name}."

    def test_callback_stream_existing_directory_rejected(self, testbot):
        plugin = self._plugin(testbot)
        (plugin.fileshare_path / "existing_dir").mkdir()
        stream = Stream(testbot.bot.sender, io.BytesIO(b"data"), name="existing_dir")

        plugin.callback_stream(stream)

        assert stream.status == STREAM_REJECTED
        assert testbot.pop_message() == "Invalid filename existing_dir."

    def test_callback_stream_write_error(self, testbot):
        plugin = self._plugin(testbot)
        stream = Stream(testbot.bot.sender, io.BytesIO(b"data"), name="broken.txt")

        with patch.object(Path, "open", side_effect=OSError("disk full")):
            plugin.callback_stream(stream)

        assert stream.status == STREAM_ERROR
        assert testbot.pop_message() == "Failed to save file broken.txt."
