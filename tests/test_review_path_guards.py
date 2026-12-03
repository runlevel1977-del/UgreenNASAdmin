"""Guards from the free-app review: cron names and recursive NAS paths."""
import unittest

import nas_utils


class ReviewPathGuardTests(unittest.TestCase):
    def test_cron_name_is_not_a_substring(self):
        line = "0 2 * * * root /usr/bin/python3 /runner.py --script-name 'rsync.sh'"
        self.assertFalse(nas_utils.cron_line_targets_script(line, "sync.sh"))
        self.assertTrue(nas_utils.cron_line_targets_script(line, "rsync.sh"))
        self.assertFalse(nas_utils.cron_line_targets_script("# Job (Host): rsync.sh", "sync.sh"))
        self.assertTrue(nas_utils.cron_line_targets_script("# Job (Host): sync.sh", "sync.sh"))

    def test_volume_root_and_system_paths_are_blocked(self):
        for path in ("/", "/volume1", "/usr", "/usr/bin", "/etc/cron.d"):
            self.assertFalse(nas_utils.remote_user_tree_allowed(path), path)
        for path in ("/volume1/photos", "/home/admin/docs", "/mnt/usb/stick"):
            self.assertTrue(nas_utils.remote_user_tree_allowed(path), path)


if __name__ == "__main__":
    unittest.main()
