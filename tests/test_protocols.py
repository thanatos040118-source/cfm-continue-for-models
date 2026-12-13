"""Fully offline. All model responses in this file are synthetic."""
from pathlib import Path
import tempfile
import unittest

from verify_continue.engine import Task, encode
from examples.inspection import CRITERIA, GOAL, Inspection, scripted
from verify_continue.protocols import final_output

PROTOCOLS = ("codex", "claude", "gemini", "deepseek")
HERE = Path(__file__).absolute().parent
TESTS = HERE.parent/"work"/"continuity"/"tests"


def envelope(protocol, text):
    return {
        "codex": {"status":"completed", "phase":"final_answer", "text":text},
        "claude":{"role":"assistant", "stop_reason":"end_turn",
                  "content":[{"type":"redacted_thinking"}, {"type":"text","text":text}]},
        "gemini":{"candidates":[{"finishReason":"STOP", "content":{"role":"model",
                  "parts":[{"thought":True,"text":"ignored"},{"text":text}]}}]},
        "deepseek":{"choices":[{"finish_reason":"stop","message":{
                    "role":"assistant","reasoning_content":"ignored","content":text}}]}
    }[protocol]


class Sandbox(unittest.TestCase):
    def setUp(self):
        TESTS.mkdir(parents=True,exist_ok=True)
        td = tempfile.TemporaryDirectory(dir=str(TESTS))
        self.addCleanup(td.cleanup)
        self.folder = Path(td.name)


class Formats(Sandbox):
    def test_same_state_machine(self):
        for name in PROTOCOLS:
            with self.subTest(name):
                def agent(ctx):
                    return final_output(name, envelope(name, encode(scripted(ctx))))
                t = Task(self.folder/(name+".sqlite"))
                t.create(GOAL,CRITERIA,calls=2)
                s=t.run(agent,Inspection())
                self.assertEqual((s["status"],s["calls"]),("passed",2))
                self.assertEqual(set(t.history()[4]["feedback"]),{"旧格式","混合表"})

    def test_early_stops(self):
        text=encode({"candidate":{}})
        items=[envelope(k,text) for k in PROTOCOLS]
        items[0]["status"]="interrupted"
        items[1]["stop_reason"]="max_tokens"
        items[2]["candidates"][0]["finishReason"]="SAFETY"
        items[3]["choices"][0]["finish_reason"]="length"
        for name,item in zip(PROTOCOLS,items):
            with self.subTest(name), self.assertRaises(ValueError):
                final_output(name,item)

    def test_invalid_or_ambiguous(self):
        bad=['{}', '{"passed":true}', '{"candidate":{},"tool":"send"}',
             '{"candidate":{},"candidate":{"x":1}}','{"candidate":{"bad":NaN}}',
             '{"candidate":{"bad":1e900}}','{"blocked":" "}',"[]","not JSON"]
        for name in PROTOCOLS:
            for text in bad:
                with self.subTest(name,text=text),self.assertRaises(ValueError):
                    final_output(name,envelope(name,text))
            with self.assertRaises(ValueError):
                final_output(name,{})

    def test_nonfinal_and_tools(self):
        items=[envelope(k,'{"candidate":{}}') for k in PROTOCOLS]
        items[0]["phase"]="commentary"
        items[1]["content"].append({"type":"tool_use"})
        items[2]["candidates"][0]["content"]["parts"].append({"functionCall":{}})
        items[3]["choices"][0]["message"]["tool_calls"]=[{}]
        for name,item in zip(PROTOCOLS,items):
            with self.subTest(name),self.assertRaises(ValueError):
                final_output(name,item)

    def test_explicit_blocked(self):
        for name in PROTOCOLS:
            obj={"blocked":"需要输入"}
            self.assertEqual(final_output(name,envelope(name,encode(obj))),obj)

    def test_bad_reply_never_checks_out(self):
        t=Task(self.folder/"bad.sqlite")
        t.create(GOAL,CRITERIA)
        bad=lambda ctx:final_output("deepseek",envelope("deepseek",'{"passed":true}'))
        s=t.run(bad,Inspection())
        self.assertEqual((s["status"],s["calls"],s["receipt"]),("blocked",1,None))
