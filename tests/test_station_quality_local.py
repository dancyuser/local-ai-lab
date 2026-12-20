"""Test fixed synthetic snapshots only. No inference, network or collector access."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import station_quality as quality
import station_quality_onnx as onnx
import station_quality_offers as offers


class LocalInferenceTests(unittest.TestCase):
    def test_json_only(self):
        self.assertEqual(onnx.parse_answer('{"x":false}'), {"x": False})
        for response in ('[{"x":1}]', '{"x":2,"x":1}', '{"x":NaN}', '{"x":1e500}',
                         'error', '{"x":1} trailing', '```json\n{"x":1}\n```'):
            self.assertIsNone(onnx.parse_answer(response))

    def test_skip_context_preserves_input(self):
        class Tokenizer:
            def encode(self, value):
                self.ids = list(range(onnx.CONTEXT + 1))
                return self
        tasks = quality.prompts()["tasks"]
        self.assertEqual(onnx.generate(None, None, tasks["pdf"], None), {"skip": "modality"})
        self.assertEqual(onnx.generate(None, Tokenizer(), tasks["long_4096"], None),
                         {"skip": "context", "input_tokens": onnx.CONTEXT + 1})

    def test_distinguish_attempts_invalid_and_skipped(self):
        run = dict(version=quality.VERSION, model="test", engine="test", quant="int8",
                   station="local", answers={"audit": None, "regulation": {"days": 30, "section": 2}})
        trials, summary = quality.summarize_runs(dict(trials=[run, run]))
        self.assertEqual(trials[0]["invalid"], ["audit"])
        self.assertEqual((summary["attempted"], summary["exact"]), (2, [1, 1]))
        self.assertIsNone(summary["decode_tps"])
        with self.assertRaises(ValueError):
            quality.summarize_runs(dict(trials=[run, dict(run, answers={})]))
        with self.assertRaises(ValueError):
            quality.summarize_runs(dict(trials=[run, dict(run, model="another")]))

    def test_no_accidental_product(self):
        predictions = {k:x[-1] for k,x in offers.EXAMPLES.items()}
        predictions["avito"] = "parts"
        predictions["box_title"] = "product"
        self.assertEqual(offers.scores(predictions)["false_products"], ["box_title"])
        del predictions["wanted"]
        with self.assertRaises(ValueError):
            offers.scores(predictions)

    def test_external_run_rejects_ambiguous_json(self):
        for raw in ('{"answers":{"x":1,"x":2}}', '{"x":1e500}', '{"x":NaN}'):
            path = Mock(spec=Path)
            path.read_text.return_value = raw
            with self.assertRaises(ValueError):
                quality.load_run(path)

    def test_json_fence_is_diagnostic_only(self):
        run = dict(version=quality.VERSION, model="test", engine="test", station="here",
                   quant="q4", answers={"regulation": None})
        content = '```json\n{"days":30,"section":2}\n```'
        run["detail"] = {"regulation": {"text": content}}
        self.assertEqual(quality.unwrapped_score(run), 1)
        self.assertEqual(quality.evaluate(run)["quality"], 0)
        run["detail"]["regulation"]["text"] = "other\n"+content
        self.assertEqual(quality.unwrapped_score(run), 0)

    def test_input_positions_and_cache_flow(self):
        # A minimal array stand-in avoids installing ONNX and numpy in the unit suite.
        class Array(list):
            def __getitem__(self, key):
                return self if isinstance(key, tuple) else super().__getitem__(key)
            def argmax(self):
                return self[0]
        class Arrays:
            int64 = float32 = None
            empty = staticmethod(lambda shape, dtype: 0)
            ones = staticmethod(lambda shape, dtype: shape[1])
            array = staticmethod(lambda rows, dtype: rows[0])
            arange = staticmethod(lambda start, stop, dtype: Array(range(start, stop)))
        tok = Mock()
        tok.encode.return_value.ids = [4, 5, 6]
        tok.decode.return_value = "{}"
        for stepwise in (False, True):
            seen = []
            def run(names, feed):
                start = sum(map(len, seen))
                seen.append(feed["input_ids"])
                end = start + len(seen[-1])
                self.assertEqual(feed["position_ids"], list(range(start, end)))
                self.assertEqual(feed["attention_mask"], end)
                for name in names[1:]:
                    self.assertEqual(feed[name.replace("present", "past_key_values")], start)
                return [Array([42 if end == 3 else 151645])] + [end]*(len(names)-1)
            session = Mock()
            session.run.side_effect = run
            result = onnx.generate(session, tok, {"prompt":"x"}, Arrays, stepwise=stepwise)
            self.assertEqual(result["generated_tokens"], 1)
            self.assertEqual(seen, [[4],[5],[6],[42]] if stepwise else [[4,5,6],[42]])

    def test_reference_profiles(self):
        profiles = quality.report()["offer_profiles"]
        self.assertEqual(profiles[0]["role"], "active")
        self.assertEqual(len(set(row["model_sha256"] for row in profiles)), len(profiles))
        self.assertTrue(all(row["cases"] == len(offers.EXAMPLES) for row in profiles))

    def test_reference_runs(self):
        refs = quality.report()["references"]
        files = (("qwen_batch", "station_quality_onnx.json", onnx.FILES, onnx.REVISION),
                 ("qwen_stepwise", "station_quality_stepwise.json", onnx.FILES, onnx.REVISION),
                 ("smol_q4", "station_quality_smol.json", onnx.SMOL_FILES, onnx.SMOL_REVISION))
        for key, filename, hashes, revision in files:
            with self.subTest(reference=key):
                record = quality.load_run(ROOT/"datasets"/filename)
                self.assertEqual(record["hashes"], hashes)
                self.assertEqual(record["revision"], revision)
                self.assertEqual(len(record["trials"]), onnx.REPEATS)
                self.assertEqual(refs[key], quality.summarize_runs(record)[1])
                for row in record["trials"]:
                    self.assertEqual(set(row["detail"]), set(quality.suite()))
                    for name, info in row["detail"].items():
                        if "skip" in info:
                            self.assertNotIn(name, row["answers"])
                            continue
                        self.assertEqual(onnx.parse_answer(info["text"]), row["answers"][name])
                        self.assertLessEqual(info["input_tokens"] + info["generated_tokens"], onnx.CONTEXT)
