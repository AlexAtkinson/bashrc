import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import call, patch


path = Path(__file__).resolve().parents[1] / ".bashrc.d/bin/git-org-cloner.py"
spec = importlib.util.spec_from_file_location("git_org_cloner", path)
cloner = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = cloner
spec.loader.exec_module(cloner)


def not_found():
    return urllib.error.HTTPError("https://api.github.com/orgs/example", 404, "Not Found", {}, None)


class ListReposTests(unittest.TestCase):
    def test_organization_listing_is_unchanged(self):
        repos = [{"id": 1}]
        with patch.object(cloner, "api_get_all", return_value=repos) as api:
            self.assertEqual(cloner.list_repos("example", "token"), repos)
        api.assert_called_once_with("/orgs/example/repos?type=all", "token")

    def test_anonymous_user_listing(self):
        repos = [{"id": 1}]
        with patch.object(cloner, "api_get_all", side_effect=[not_found(), repos]) as api:
            self.assertEqual(cloner.list_repos("example", None), repos)
        self.assertEqual(api.call_args_list, [
            call("/orgs/example/repos?type=all", None),
            call("/users/example/repos?type=owner", None),
        ])

    def test_authenticated_user_listing_includes_accessible_private_repos(self):
        public = {"id": 1, "owner": {"login": "Example"}}
        private = {"id": 2, "owner": {"login": "example"}}
        other = {"id": 3, "owner": {"login": "other"}}
        with patch.object(cloner, "api_get_all",
                          side_effect=[not_found(), [public], [public, private, other]]) as api:
            self.assertEqual(cloner.list_repos("EXAMPLE", "token"), [public, private])
        self.assertEqual(api.call_args_list, [
            call("/orgs/EXAMPLE/repos?type=all", "token"),
            call("/users/EXAMPLE/repos?type=owner", "token"),
            call("/user/repos?affiliation=owner,collaborator&visibility=all", "token"),
        ])

    def test_authenticated_listing_errors_are_not_hidden(self):
        error = urllib.error.HTTPError("https://api.github.com/user/repos", 403, "Forbidden", {}, None)
        with patch.object(cloner, "api_get_all", side_effect=[not_found(), [], error]):
            with self.assertRaises(urllib.error.HTTPError) as raised:
                cloner.list_repos("example", "token")
        self.assertIs(raised.exception, error)


class CloneTransportTests(unittest.TestCase):
    def test_transport_options(self):
        repo = {"name": "example"}
        for options, https in (([], True), (["--https"], True), (["--ssh"], False)):
            with self.subTest(options=options), tempfile.TemporaryDirectory() as dest:
                args = ["git-org-cloner", "--org", "example", "--dest", dest, *options]
                with patch.object(sys, "argv", args), \
                     patch.object(cloner, "get_token", return_value="token"), \
                     patch.object(cloner, "list_repos", return_value=[repo]), \
                     patch.object(cloner, "run", return_value=0) as run:
                    self.assertEqual(cloner.main(), 0)
                self.assertEqual(run.call_args.args[1].https, https)

    def test_clone_uses_selected_url(self):
        repo = {
            "name": "example",
            "clone_url": "https://github.com/example/example.git",
            "ssh_url": "git@github.com:example/example.git",
        }
        for https, url in ((True, repo["clone_url"]), (False, repo["ssh_url"])):
            with self.subTest(https=https), tempfile.TemporaryDirectory() as dest:
                with patch.object(cloner, "git", return_value=(0, "", "")) as git:
                    result = cloner.process_repo(repo, Path(dest), False, https, lambda _: None)
                self.assertEqual(result.status, "cloned")
                git.assert_called_once_with(["clone", "--quiet", url, str(Path(dest) / "example")])


class PullBranchTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_COUNT": "0",
            "GIT_TERMINAL_PROMPT": "0",
        }))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.remote = self.root / "remote.git"
        self.source = self.root / "source"
        self.clone = self.root / "clone"
        self.git("init", "--bare", str(self.remote))
        self.git("init", "-b", "main", str(self.source))
        (self.source / "file").write_text("initial\n")
        self.git("add", "file", cwd=self.source)
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.com",
                 "commit", "-m", "initial", cwd=self.source)
        self.git("remote", "add", "origin", str(self.remote), cwd=self.source)
        self.git("push", "origin", "HEAD:main", "HEAD:master", "HEAD:trunk", cwd=self.source)
        self.git("symbolic-ref", "HEAD", "refs/heads/trunk", cwd=self.remote)
        self.git("clone", str(self.remote), str(self.clone))
        self.git("branch", "main", "origin/main", cwd=self.clone)
        self.git("branch", "master", "origin/master", cwd=self.clone)
        self.before = self.git("rev-parse", "HEAD", cwd=self.clone)
        (self.source / "file").write_text("updated\n")
        self.git("add", "file", cwd=self.source)
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.com",
                 "commit", "-m", "update", cwd=self.source)
        self.after = self.git("rev-parse", "HEAD", cwd=self.source)
        self.git("push", "origin", "HEAD:main", "HEAD:master", "HEAD:trunk", cwd=self.source)

    @staticmethod
    def git(*args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd, check=True,
                              capture_output=True, text=True).stdout.strip()

    def pull(self, default=None):
        repo = {"name": "clone", "default_branch": default}
        return cloner.process_repo(repo, self.root, True, True, lambda _: None)

    def assert_branches(self, main, master, trunk):
        for branch, expected in (("main", main), ("master", master), ("trunk", trunk)):
            self.assertEqual(self.git("rev-parse", f"refs/heads/{branch}", cwd=self.clone), expected)
        self.assertEqual(self.git("branch", "--show-current", cwd=self.clone), "trunk")

    def test_api_default_takes_precedence_over_remote_head(self):
        result = self.pull("main")
        self.assertEqual(result.status, "updated")
        self.assert_branches(self.after, self.before, self.before)

    def test_remote_head_is_used_when_api_default_is_missing(self):
        result = self.pull()
        self.assertEqual(result.status, "updated")
        self.assert_branches(self.before, self.before, self.after)

    def test_both_fallback_branches_are_updated_when_remote_head_is_missing(self):
        self.git("symbolic-ref", "HEAD", "refs/heads/missing", cwd=self.remote)
        result = self.pull()
        self.assertEqual(result.status, "updated")
        self.assertIn("main: updated", result.detail)
        self.assertIn("master: updated", result.detail)
        self.assert_branches(self.after, self.after, self.before)

    def test_only_existing_fallback_branch_is_updated(self):
        self.git("symbolic-ref", "HEAD", "refs/heads/missing", cwd=self.remote)
        self.git("update-ref", "-d", "refs/heads/master", cwd=self.remote)
        result = self.pull()
        self.assertEqual(result.status, "updated")
        self.assert_branches(self.after, self.before, self.before)

    def test_fallback_reports_failure_and_still_updates_other_branch(self):
        self.git("symbolic-ref", "HEAD", "refs/heads/missing", cwd=self.remote)
        self.git("checkout", "main", cwd=self.clone)
        (self.clone / "file").write_text("local\n")
        self.git("add", "file", cwd=self.clone)
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.com",
                 "commit", "-m", "local", cwd=self.clone)
        local = self.git("rev-parse", "HEAD", cwd=self.clone)
        self.git("checkout", "trunk", cwd=self.clone)
        result = self.pull()
        self.assertEqual(result.status, "failed")
        self.assertIn("main: failed", result.detail)
        self.assertIn("master: updated", result.detail)
        self.assert_branches(local, self.after, self.before)

    def test_no_default_or_fallback_branches_is_skipped(self):
        self.git("symbolic-ref", "HEAD", "refs/heads/missing", cwd=self.remote)
        self.git("update-ref", "-d", "refs/heads/main", cwd=self.remote)
        self.git("update-ref", "-d", "refs/heads/master", cwd=self.remote)
        result = self.pull()
        self.assertEqual(result.status, "skipped")
        self.assertIn("no default branch", result.detail)
        self.assert_branches(self.before, self.before, self.before)

    def test_discovery_failure_is_reported(self):
        self.git("remote", "remove", "origin", cwd=self.clone)
        result = self.pull()
        self.assertEqual(result.status, "failed")
        self.assertIn("cannot discover remote branches", result.detail)


if __name__ == "__main__":
    unittest.main()
