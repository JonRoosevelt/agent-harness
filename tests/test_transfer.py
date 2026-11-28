import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
import zipfile
from unittest import mock

from agent_harness import cli, transfer
from fixtures import SandboxTest, make_home, write


def tree(root):
    """Relative path -> file content or ('link', target), for everything under root."""
    out = {}
    for folder, dirs, files in os.walk(root):
        for name in dirs + files:
            path = os.path.join(folder, name)
            rel = os.path.relpath(path, root)
            if os.path.islink(path):
                out[rel] = ("link", os.readlink(path))
            elif os.path.isfile(path):
                with open(path, "rb") as f:
                    out[rel] = f.read()
            else:
                out[rel] = None
    return out


class TransferTest(SandboxTest):
    def export(self, **kw):
        out = os.path.join(self.tmp.name, "export.zip")
        with mock.patch.dict(os.environ, {"AGENT_HARNESS_REPO": "https://example.invalid/tool.git"}):
            return transfer.export(self.profile_file, self.home, out, **kw)[0]

    def new_home(self):
        home = os.path.join(self.tmp.name, "new-home")
        os.makedirs(home, exist_ok=True)
        return home

    def test_lean_export_drops_media_only_inside_notes(self):
        zip_path = self.export(lean=True)
        names = zipfile.ZipFile(zip_path).namelist()
        self.assertIn("profile/projects/demo/README.md", names)
        self.assertNotIn("profile/projects/demo/media/clip.mp4", names)
        self.assertFalse([n for n in names if "/artifacts" in n])
        full = zipfile.ZipFile(self.export()).namelist()
        self.assertIn("profile/projects/demo/media/clip.mp4", full)

    def test_round_trip_restores_profile_links_and_extra_folders(self):
        os.symlink("/etc/hosts", os.path.join(self.profile_dir, "skills", "outside"))
        zip_path = self.export()
        names = zipfile.ZipFile(zip_path).namelist()
        self.assertIn("bootstrap.sh", names)
        self.assertNotIn("profile/skills/outside", names)
        self.assertNotIn("home/bot/.env", names)
        self.assertNotIn("home/bot/logs/run.log", names)
        home = self.new_home()
        restored = transfer.import_zip(zip_path, home)
        self.assertEqual(restored.profile_dir, os.path.join(home, ".agent-profile"))
        want = tree(self.profile_dir)
        want.pop("skills/outside")
        self.assertEqual(tree(restored.profile_dir), want)
        self.assertTrue(os.path.isfile(os.path.join(home, "bot", "brief.md")))
        self.assertTrue(os.access(os.path.join(restored.profile_dir, "scripts", "hello.sh"), os.X_OK))

    def test_copies_of_secret_files_in_extra_folders_stay_out(self):
        with open(self.profile_file) as f:
            profile = json.load(f)
        profile["backup"]["secrets"].append("~/.tool/settings.json")
        write(self.profile_file, json.dumps(profile))
        write(os.path.join(self.home, "bot", "archive", "2026-01-01", "settings.json"), '{"env": {"TOKEN": "old"}}')
        names = zipfile.ZipFile(self.export()).namelist()
        self.assertIn("home/bot/brief.md", names)
        self.assertNotIn("home/bot/archive/2026-01-01/settings.json", names)

    def test_bootstrap_carries_the_tool_repo(self):
        with zipfile.ZipFile(self.export()) as zf:
            self.assertIn("https://example.invalid/tool.git", zf.read("bootstrap.sh").decode())

    def test_import_keeps_existing_files_as_pre_migrate(self):
        zip_path = self.export()
        home = self.new_home()
        write(os.path.join(home, ".agent-profile", "AGENTS.md"), "mine")
        restored = transfer.import_zip(zip_path, home)
        with open(os.path.join(home, ".agent-profile", "AGENTS.md" + transfer.BACKUP_SUFFIX)) as f:
            self.assertEqual(f.read(), "mine")
        self.assertIn(os.path.join(home, ".agent-profile", "AGENTS.md"), restored.backed_up)
        again = transfer.import_zip(zip_path, home)
        self.assertEqual(again.backed_up, [])

    @unittest.skipUnless(shutil.which("openssl"), "openssl needed for secrets")
    def test_secrets_are_encrypted_and_restored_with_mode_600(self):
        with mock.patch.dict(os.environ, {"MIGRATE_PASSPHRASE": "pw"}):
            with contextlib.redirect_stdout(io.StringIO()):
                zip_path = self.export(with_secrets=True)
            with open(zip_path, "rb") as f:
                self.assertNotIn(b"TOKEN=abc", f.read())
            home = self.new_home()
            transfer.import_zip(zip_path, home)
        env = os.path.join(home, "bot", ".env")
        with open(env) as f:
            self.assertEqual(f.read(), "TOKEN=abc\n")
        self.assertEqual(os.stat(env).st_mode & 0o777, 0o600)
        with mock.patch.dict(os.environ, {"MIGRATE_PASSPHRASE": "wrong"}):
            with self.assertRaises(transfer.TransferError):
                transfer.import_zip(zip_path, self.new_home())

    def test_unsafe_zip_entries_are_rejected(self):
        bad = os.path.join(self.tmp.name, "bad.zip")
        with zipfile.ZipFile(bad, "w") as zf:
            zf.writestr("meta.json", "{}")
            zf.writestr("profile/../escape.txt", "x")
        with self.assertRaises(transfer.TransferError):
            transfer.import_zip(bad, self.new_home())
        with self.assertRaises(transfer.TransferError):
            transfer.import_zip(os.path.join(self.tmp.name, "missing.zip"), self.new_home())

    def test_cli_import_applies_checks_and_prints_manual_steps(self):
        self.apply()
        zip_path = self.export()
        home = make_home(self.tmp.name, "new-home")
        buf = io.StringIO()
        with mock.patch.dict(os.environ, {"HOME": home}), contextlib.redirect_stdout(buf):
            code = cli.main(["import", zip_path])
        printed = buf.getvalue()
        self.assertEqual(code, 0, printed)
        self.assertIn("Read ~/.agents/AGENTS.md first.", printed)
        self.assertIn("All checks passed.", printed)
        self.assertTrue(os.path.islink(os.path.join(home, "code", "demo", ".artifacts")))

    def test_export_leaves_the_profile_git_folder_out(self):
        write(os.path.join(self.profile_dir, ".git", "HEAD"), "ref: refs/heads/main\n")
        names = zipfile.ZipFile(self.export()).namelist()
        self.assertFalse([n for n in names if "/.git/" in n])

    def test_notes_import_fills_only_what_the_git_profile_lacks(self):
        zip_path = self.export()
        home = self.new_home()
        shutil.copytree(self.profile_dir, os.path.join(home, ".agent-profile"), symlinks=True,
                        ignore=shutil.ignore_patterns("projects"))
        write(os.path.join(home, ".agent-profile", "AGENTS.md"), "edited after the export")
        restored = transfer.import_zip(zip_path, home, only_missing=True)
        self.assertEqual(restored.backed_up, [])
        with open(os.path.join(home, ".agent-profile", "AGENTS.md")) as f:
            self.assertEqual(f.read(), "edited after the export")
        self.assertTrue(os.path.isfile(os.path.join(home, ".agent-profile", "projects", "demo", "README.md")))

    def test_cli_notes_import_needs_the_profile_first(self):
        zip_path = self.export()
        home = self.new_home()
        buf = io.StringIO()
        with mock.patch.dict(os.environ, {"HOME": home}), contextlib.redirect_stderr(buf):
            code = cli.main(["import", "--notes", zip_path])
        self.assertEqual(code, 2)
        self.assertIn("setup --import", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
