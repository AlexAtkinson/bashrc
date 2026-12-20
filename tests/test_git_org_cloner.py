import importlib.util
import sys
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


if __name__ == "__main__":
    unittest.main()
