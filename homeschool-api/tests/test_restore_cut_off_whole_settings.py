"""test_restore_cut_off_matrix.py's cases where the settings file is whole but does
not open the records here: it is the backup's, or belongs to other records.
"""
from test_restore_cut_off_matrix import every_stage
from test_snapshot import pytestmark  # noqa: F401


def test_every_stage_with_a_whole_settings_file_that_does_not_fit(tmp_path):
    every_stage(tmp_path, ("the backup's", "others'"))
