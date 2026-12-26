"""Boundary regression coverage for stateless map practice generation."""
import unittest
from services import map_practice as maps


class CoordinateChoiceTests(unittest.TestCase):
    def test_known_zero_coordinate_corner_seeds(self):
        for seed in (357, 517, 700, 811, 1035, 1045):
            with self.subTest(seed=seed):
                lesson = maps.build_lesson("6", seed, "latitude_longitude")
                self.assertEqual(lesson, maps.build_lesson("6", seed, "latitude_longitude"))
                for step in (lesson["watch"], *lesson["together"], *lesson["your_turn"]):
                    if step["prompt"]["key"] == "latlong_choice":
                        self.assertEqual(len(set(step["choices"])), 4)

    def test_coordinate_tasks_over_reproducible_seed_range(self):
        # Exercise the public lesson generator, including Watch, not just
        # the individual practice task path used by most existing tests.
        for level, skill in (("6", "latitude_longitude"), ("9", "world_coordinates")):
            for seed in range(2000):
                with self.subTest(level=level, seed=seed):
                    lesson = maps.build_lesson(level, seed, skill)
                    for phase in maps.PHASES:
                        for index in range(maps._PHASE_COUNT[phase]):
                            task = maps.build_task(level, skill, seed, phase, index)
                            if task.prompt_key != "latlong_choice":
                                continue
                            col, row = task.scene.where(task.prompt_args["thing"])
                            correct = f"ll:{task.scene.lat_lines[row]}:{task.scene.lon_lines[col]}"
                            self.assertEqual(len(task.choices), 4)
                            self.assertEqual(len(set(task.choices)), 4)
                            self.assertEqual([c for c in task.choices if task.is_right(choice=c)], [correct])
                    watch = lesson["watch"]
                    if watch["prompt"]["key"] == "latlong_choice":
                        self.assertEqual(len(set(watch["choices"])), 4)
