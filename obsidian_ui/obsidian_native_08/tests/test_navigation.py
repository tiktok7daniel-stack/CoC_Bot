import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from presentation import find_pages
from state import PAGES

class NavigationTests(unittest.TestCase):
    def test_blank(self): self.assertEqual(find_pages(''),list(PAGES))
    def test_whitespace(self): self.assertEqual(find_pages('   '),list(PAGES))
    def test_case_and_trim(self): self.assertEqual(find_pages('  OvEr  '),['Overview'])
    def test_substring(self): self.assertEqual(find_pages('lect'),['Collection'])
    def test_prefix_order(self): self.assertEqual(find_pages('s'),['Settings','Research'])
    def test_unknown(self): self.assertEqual(find_pages('nonexistent'),[])
    def test_only_real_pages(self):
        for query in ('e','a','i','o','', 'settings'):
            found=find_pages(query)
            self.assertEqual(len(found),len(set(found)))
            self.assertTrue(set(found)<=set(PAGES))
