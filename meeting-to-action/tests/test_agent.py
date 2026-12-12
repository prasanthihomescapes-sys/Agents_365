import re
import unittest
from pathlib import Path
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
    def test_draft_escapes_untrusted_markdown(self):
        img_marker='![marker](https://example.invalid/marker.png)'
        link_marker='[marker-link](https://example.invalid/check)'
        heading_marker='## Injected Heading'
        transcript=f'Maya: Review {img_marker} and {link_marker} by Friday.\n{heading_marker}\nArun: Noted.'
        extracted_item={
            'kind':'action',
            'text':f'Review {img_marker} and {link_marker}\n{heading_marker}',
            'owner':'Maya',
            'deadline':'Friday',
            'evidence':f'Maya: Review {img_marker} and {link_marker} by Friday.\n{heading_marker}',
        }
        state={'transcript':transcript,'items':[extracted_item]}
        state.update(verify(state))
        state['issues'].append(f'Warning {img_marker}\r\n{heading_marker}')
        state.update(draft(state))
        minutes=state['minutes']
        self.assertTrue(minutes.startswith('# Draft meeting minutes'))
        self.assertIsNone(re.search(r'(?<!\\)!\[marker\]\(https://example\.invalid/marker\.png\)',minutes))
        self.assertIsNone(re.search(r'(?<!\\)\[marker-link\]\(https://example\.invalid/check\)',minutes))
        self.assertTrue(all(line.strip()!=heading_marker for line in minutes.splitlines()))
        self.assertIn(r'\!\[marker\]\(https://example.invalid/marker.png\)',minutes)
        self.assertIn(r'\[marker-link\]\(https://example.invalid/check\)',minutes)
        self.assertIn(r'\#\# Injected Heading',minutes)
        # Email remains readable plain text without backslash escapes.
        self.assertIn(img_marker,state['email'])
        self.assertIn(link_marker,state['email'])
    def test_streamlit_app_renders_escaped_minutes(self):
        from streamlit.testing.v1 import AppTest
        img_marker='![marker](https://example.invalid/marker.png)'
        link_marker='[marker-link](https://example.invalid/check)'
        heading_marker='## Injected Heading'
        transcript=f'Maya: Review {img_marker} and {link_marker} by Friday.\n{heading_marker}\nArun: Noted.'
        extracted_item={
            'kind':'action',
            'text':f'Review {img_marker} and {link_marker}\n{heading_marker}',
            'owner':'Maya',
            'deadline':'Friday',
            'evidence':f'Maya: Review {img_marker} and {link_marker} by Friday.\n{heading_marker}',
        }
        state={'transcript':transcript,'items':[extracted_item]}
        state.update(verify(state))
        state.update(draft(state))
        app_path=Path(__file__).resolve().parents[1]/'app.py'
        at=AppTest.from_file(str(app_path))
        at.session_state['result']=state
        at.run(timeout=30)
        self.assertFalse(at.exception)
        rendered='\n'.join(el.value for el in at.markdown)
        self.assertIsNone(re.search(r'(?<!\\)!\[marker\]\(https://example\.invalid/marker\.png\)',rendered))
        self.assertIsNone(re.search(r'(?<!\\)\[marker-link\]\(https://example\.invalid/check\)',rendered))
        self.assertTrue(all(line.strip()!=heading_marker for line in rendered.splitlines()))

if __name__=='__main__': unittest.main()
