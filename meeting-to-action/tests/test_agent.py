import unittest
from agent import SAMPLE, SAMPLE_ITEMS, extract, verify, route, draft, build_graph

class TestWorkflow(unittest.TestCase):
    def test_demo(self):
        s={'transcript':SAMPLE,'demo':True}
        s.update(extract(s)); s.update(verify(s)); s.update(draft(s))
        self.assertEqual(len(s['accepted']),5)
        self.assertIn('Not specified',s['minutes'])
        self.assertIn('Draft meeting follow-up',s['email'])
    def test_fake_evidence(self):
        item={**SAMPLE_ITEMS[1],'evidence':'Invented evidence'}
        s={'transcript':SAMPLE,'items':[item],'attempts':1}; s.update(verify(s))
        self.assertFalse(s['accepted']); self.assertEqual(route(s),'extract')
        s['attempts']=2; self.assertEqual(route(s),'draft')
    def test_fake_deadline(self):
        item={**SAMPLE_ITEMS[1],'deadline':'Monday'}
        self.assertFalse(verify({'transcript':SAMPLE,'items':[item]})['accepted'])
    def test_demo_rejects_custom(self):
        with self.assertRaises(ValueError): extract({'transcript':'Custom','demo':True})
    def test_graph(self):
        try: import langgraph
        except ImportError: self.skipTest('LangGraph not installed')
        result=build_graph().invoke({'transcript':SAMPLE,'demo':True})
        self.assertEqual(len(result['accepted']),5)

if __name__=='__main__': unittest.main()
