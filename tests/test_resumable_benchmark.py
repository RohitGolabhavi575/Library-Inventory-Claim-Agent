import importlib.util, json, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]

def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / filename)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); return mod
bench = load('bench_resume', 'book_inventory_benchmark.py')
validator = load('annotation_validator', 'annotation_validator.py')

class ResumeTests(unittest.TestCase):
    def test_checkpoint_roundtrip_and_last_record_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'checkpoints.jsonl'
            bench._append_checkpoint(p, {'frame_ref':'a.jpg','status':'failed'})
            bench._append_checkpoint(p, {'frame_ref':'a.jpg','status':'success'})
            self.assertEqual(bench._load_checkpoint(p)['a.jpg']['status'], 'success')

    def test_error_classification(self):
        self.assertEqual(bench._classify_error(Exception('503 UNAVAILABLE high demand')), 'service_unavailable')
        self.assertEqual(bench._classify_error(Exception('429 RESOURCE_EXHAUSTED')), 'rate_limited')

    def test_evaluate_saved_predictions_without_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp); pred=d/'pred.json'; ann=d/'ann.json'; out=d/'out.json'
            pred.write_text(json.dumps({'frames':[{'frame_ref':'frame_000001.jpg','status':'success','prediction_count':3}]}))
            ann.write_text(json.dumps([{'data':{'image':'frame_000001.jpg'},'annotations':[{'result':[{'type':'rectanglelabels','value':{'rectanglelabels':['book']}},{'type':'rectanglelabels','value':{'rectanglelabels':['book']}}]}]}]))
            report=bench.evaluate_saved_predictions(pred,ann,out)
            self.assertEqual(report['mean_absolute_count_error'],1)
            self.assertTrue(out.exists())

class AnnotationValidatorTests(unittest.TestCase):
    def test_rotated_box_structure(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'ann.json'
            p.write_text(json.dumps([{'data':{'image':'frame_000001.jpg'},'annotations':[{'result':[{'type':'rectanglelabels','value':{'x':10,'y':5,'width':20,'height':80,'rotation':357,'rectanglelabels':['book']}}]}]}]))
            report=validator.validate(p)
            self.assertEqual(report['book_boxes'],1)
            self.assertEqual(report['issue_count'],0)
            self.assertEqual(report['rotation_degrees']['non_zero_count'],1)

if __name__ == '__main__': unittest.main()
