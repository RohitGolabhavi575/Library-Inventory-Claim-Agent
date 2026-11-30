import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / 'book_inventory_benchmark.py'
spec = importlib.util.spec_from_file_location('book_inventory_benchmark', MODULE_PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class BenchmarkAnnotationTests(unittest.TestCase):
    def test_counts_label_studio_book_rectangles_by_frame(self):
        payload = [{
            'data': {'image': '/data/local-files/?d=development_frames/frame_000008.jpg'},
            'annotations': [{'result': [
                {'type': 'rectanglelabels', 'value': {'rectanglelabels': ['book']}},
                {'type': 'rectanglelabels', 'value': {'rectanglelabels': ['book']}},
                {'type': 'rectanglelabels', 'value': {'rectanglelabels': ['shelf']}},
            ]}],
        }]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'labels.json'
            path.write_text(json.dumps(payload), encoding='utf-8')
            self.assertEqual(module.load_gt_counts(path), {'frame_000008.jpg': 2})


if __name__ == '__main__':
    unittest.main()
