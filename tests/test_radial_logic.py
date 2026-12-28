import unittest
from radial_logic import sector_at,cycle_sector

class RadialGeometry(unittest.TestCase):
    def test_six_directions_clockwise(self):
        for i,p in enumerate([(0,-110),(95,-55),(95,55),(0,110),(-95,55),(-95,-55)]):
            self.assertEqual(sector_at(*p),i)
    def test_dead_zone_and_outside(self):
        self.assertIsNone(sector_at(0,0))
        self.assertIsNone(sector_at(0,-61))
        self.assertIsNone(sector_at(0,156))
    def test_keyboard_wrap(self):
        self.assertEqual(cycle_sector(0,-1),5)
        self.assertEqual(cycle_sector(5,1),0)
        self.assertEqual(cycle_sector(None,1),0)
    def test_boundary(self):
        self.assertEqual(sector_at(0,-62),0)
        self.assertEqual(sector_at(0,155),3)
