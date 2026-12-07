import tempfile
import unittest
from pathlib import Path

from wuwa_account_switcher.installation import CLIENT_RELATIVE, locate_installation


class LocateInstallationTest(unittest.TestCase):
    def test_official_launcher_root_or_game_subfolder(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            game = root / "Wuthering Waves Game"
            client = make_file(game / CLIENT_RELATIVE)
            launcher = make_file(root / "launcher.exe")
            make_file(game / "Wuthering Waves.exe")
            self.assertEqual(locate_installation(root), (client, launcher))
            self.assertEqual(locate_installation(game), (client, launcher))

    def test_direct_start_when_official_launcher_is_absent(self):
        with tempfile.TemporaryDirectory() as directory:
            game = Path(directory)
            client = make_file(game / CLIENT_RELATIVE)
            launcher = make_file(game / "Wuthering Waves.exe")
            self.assertEqual(locate_installation(game), (client, launcher))

    def test_requires_both_files_and_rejects_ambiguous_siblings(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            make_file(root / "first" / CLIENT_RELATIVE)
            with self.assertRaisesRegex(ValueError, "未找到 launcher.exe"):
                locate_installation(root)
            make_file(root / "second" / CLIENT_RELATIVE)
            with self.assertRaisesRegex(ValueError, "多个鸣潮客户端"):
                locate_installation(root)


def make_file(file: Path) -> Path:
    file.parent.mkdir(parents=True, exist_ok=True)
    file.touch()
    return file.resolve()
