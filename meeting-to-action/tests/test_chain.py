from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import socket
import threading
import unittest
from unittest.mock import patch
from agent import SAMPLE, SAMPLE_ITEMS, SCHEMA, build_graph
from chain import (
    MAX_RESPONSE_BYTES,
    OllamaHTTPError,
    OllamaInvalidEnvelopeError,
    OllamaResponseTooLargeError,
    OllamaTimeoutError,
    OllamaUnreachableError,
    PROMPT,
    build_chain,
    extract_items,
    local_transport,
)

class ChainTests(unittest.TestCase):
    def test_lcel_fixture(self):
        self.assertEqual(extract_items(SAMPLE,[],SCHEMA,"unused",fixture=SAMPLE_ITEMS),SAMPLE_ITEMS)
    def test_prompt_is_structured(self):
        seen=[]
        def transport(pv):
            seen.extend(pv.to_messages())
            return '{"items":[]}'
        self.assertEqual(build_chain(transport).invoke({"data":"fixture input"}),{"items":[]})
        self.assertEqual([m.type for m in seen],["system","human"])
        self.assertEqual(seen[1].content,"fixture input")
    def test_invalid_json_and_schema(self):
        for raw in ['{"items":[','{"items":{} }','{"items":[],"extra":true}','{"items":[NaN]}']:
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    build_chain(lambda _:raw).invoke({"data":"fixture"})
    def test_graph_retries_after_unverified_evidence(self):
        bad={**SAMPLE_ITEMS[1],"evidence":"not present"}
        replies=[json.dumps({"items":[bad]}),json.dumps({"items":SAMPLE_ITEMS})]
        with patch("chain.local_transport",side_effect=replies) as transport:
            out=build_graph().invoke({"transcript":SAMPLE,"demo":False})
        self.assertEqual(out["attempts"],2)
        self.assertEqual(out["accepted"],SAMPLE_ITEMS)
        self.assertEqual(transport.call_count,2)
        self.assertIn("missing exact source evidence",transport.call_args_list[1].args[0].to_messages()[1].content)
    def test_graph_stops_after_two_invalid_responses(self):
        with patch("chain.local_transport",return_value='{"items":[') as transport:
            out=build_graph().invoke({"transcript":SAMPLE,"demo":False})
        self.assertEqual(out["attempts"],2)
        self.assertEqual(out["accepted"],[])
        self.assertTrue(out["issues"])
        self.assertEqual(transport.call_count,2)
    def test_graph_preserves_specific_parse_and_schema_errors(self):
        cases=[
            ('{"items":[', "JSON syntax error"),
            ('{"items":[],"extra":true}', "unexpected top-level keys"),
            ('{"items":[NaN]}', "non-finite numeric value"),
        ]
        for raw, expected_substring in cases:
            with self.subTest(raw=raw):
                with patch("chain.local_transport",return_value=raw) as transport:
                    out=build_graph().invoke({"transcript":SAMPLE,"demo":False})
                self.assertEqual(out["attempts"],2)
                self.assertEqual(out["accepted"],[])
                attempt2_payload=json.loads(transport.call_args_list[1].args[0].to_messages()[1].content)
                feedback=attempt2_payload["validation_feedback"]
                self.assertEqual(len(feedback),1)
                self.assertIn(expected_substring,feedback[0])
                self.assertNotIn("Item 1: invalid structure",feedback[0])
                self.assertEqual(out["issues"],feedback)
                self.assertIn(expected_substring,out["minutes"])
                self.assertNotIn("Item 1: invalid structure",out["minutes"])
    def test_graph_clears_parse_error_on_successful_retry(self):
        replies=['{"items":[', json.dumps({"items":SAMPLE_ITEMS})]
        with patch("chain.local_transport",side_effect=replies) as transport:
            out=build_graph().invoke({"transcript":SAMPLE,"demo":False})
        self.assertEqual(out["attempts"],2)
        self.assertEqual(out["accepted"],SAMPLE_ITEMS)
        self.assertEqual(out["issues"],[])
        self.assertEqual(out["parse_error"],"")
        self.assertEqual(transport.call_count,2)


class LocalTransportContractTests(unittest.TestCase):
    def _start_server(self, handler_cls):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        return f"http://127.0.0.1:{port}/api/chat", port

    def _prompt_value(self):
        return PROMPT.invoke({"data": '{"transcript":"hello"}'})

    def test_request_contract_and_success(self):
        captured = {}

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                captured["path"] = self.path
                captured["content_type"] = self.headers.get("Content-Type")
                captured["body"] = json.loads(self.rfile.read(length).decode("utf-8"))
                body = json.dumps({"message": {"content": '{"items":[]}'}}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        endpoint, _ = self._start_server(Handler)
        content = local_transport(self._prompt_value(), "qwen2.5:3b", SCHEMA, endpoint=endpoint)
        self.assertEqual(content, '{"items":[]}')
        self.assertEqual(captured["path"], "/api/chat")
        self.assertEqual(captured["content_type"], "application/json")
        self.assertEqual(captured["body"]["model"], "qwen2.5:3b")
        self.assertIs(captured["body"]["stream"], False)
        self.assertEqual(captured["body"]["format"], SCHEMA)
        self.assertEqual(captured["body"]["options"], {"temperature": 0})
        self.assertEqual([m["role"] for m in captured["body"]["messages"]], ["system", "user"])
        self.assertEqual(captured["body"]["messages"][1]["content"], '{"transcript":"hello"}')

    def test_response_exceeds_two_megabyte_cap(self):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                _ = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                oversized = b"x" * (MAX_RESPONSE_BYTES + 10)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(oversized)))
                self.end_headers()
                self.wfile.write(oversized)

            def log_message(self, *args):
                pass

        endpoint, _ = self._start_server(Handler)
        with self.assertRaises(OllamaResponseTooLargeError) as ctx:
            local_transport(self._prompt_value(), "qwen2.5:3b", SCHEMA, endpoint=endpoint)
        self.assertEqual(ctx.exception.error_code, "ollama_response_too_large")
        self.assertIs(ctx.exception.retryable, False)

    def test_no_redirect_rejects_redirects(self):
        redirected_hits = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                _ = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                if self.path == "/api/chat":
                    self.send_response(302)
                    self.send_header("Location", f"http://127.0.0.1:{self.server.server_address[1]}/redirected")
                    self.end_headers()
                    return
                redirected_hits.append(self.path)
                self.send_response(200)
                self.end_headers()

            def do_GET(self):
                redirected_hits.append(self.path)
                self.send_response(200)
                self.end_headers()

            def log_message(self, *args):
                pass

        endpoint, _ = self._start_server(Handler)
        with self.assertRaises(OllamaHTTPError) as ctx:
            local_transport(self._prompt_value(), "qwen2.5:3b", SCHEMA, endpoint=endpoint)
        self.assertEqual(ctx.exception.error_code, "ollama_http_error")
        self.assertIs(ctx.exception.retryable, False)
        self.assertEqual(redirected_hits, [])

    def test_http_500_raises_http_error(self):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                _ = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                self.send_response(500)
                self.end_headers()
                self.wfile.write(b"internal error")

            def log_message(self, *args):
                pass

        endpoint, _ = self._start_server(Handler)
        with self.assertRaises(OllamaHTTPError) as ctx:
            local_transport(self._prompt_value(), "qwen2.5:3b", SCHEMA, endpoint=endpoint)
        self.assertEqual(ctx.exception.error_code, "ollama_http_error")
        self.assertIs(ctx.exception.retryable, False)

    def test_malformed_envelopes_raise_invalid_envelope(self):
        payloads = [b"not json", b"{}", b'{"message":{}}', b'{"message":{"content":123}}']
        for body in payloads:
            with self.subTest(body=body):
                class Handler(BaseHTTPRequestHandler):
                    def do_POST(self):
                        _ = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)

                    def log_message(self, *args):
                        pass

                endpoint, _ = self._start_server(Handler)
                with self.assertRaises(OllamaInvalidEnvelopeError) as ctx:
                    local_transport(self._prompt_value(), "qwen2.5:3b", SCHEMA, endpoint=endpoint)
                self.assertEqual(ctx.exception.error_code, "ollama_invalid_envelope")
                self.assertIs(ctx.exception.retryable, False)

    def test_connection_refused_raises_unreachable(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        closed_port = sock.getsockname()[1]
        sock.close()
        endpoint = f"http://127.0.0.1:{closed_port}/api/chat"
        with self.assertRaises(OllamaUnreachableError) as ctx:
            local_transport(self._prompt_value(), "qwen2.5:3b", SCHEMA, endpoint=endpoint)
        self.assertEqual(ctx.exception.error_code, "ollama_unreachable")
        self.assertIs(ctx.exception.retryable, False)

    def test_timeout_raises_retryable_timeout_error(self):
        release = threading.Event()

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                _ = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                release.wait(2.0)

            def log_message(self, *args):
                pass

        endpoint, _ = self._start_server(Handler)
        self.addCleanup(release.set)
        with self.assertRaises(OllamaTimeoutError) as ctx:
            local_transport(self._prompt_value(), "qwen2.5:3b", SCHEMA, endpoint=endpoint, timeout=0.1)
        self.assertEqual(ctx.exception.error_code, "ollama_timeout")
        self.assertIs(ctx.exception.retryable, True)

    def test_rejects_non_loopback_endpoints(self):
        bad_endpoints = [
            "http://example.com:11434/api/chat",
            "http://192.168.1.5:11434/api/chat",
            "https://127.0.0.1:11434/api/chat",
            "http://user:pass@127.0.0.1:11434/api/chat",
            "file:///etc/passwd",
        ]
        for bad in bad_endpoints:
            with self.subTest(endpoint=bad):
                with self.assertRaises(ValueError):
                    local_transport(self._prompt_value(), "qwen2.5:3b", SCHEMA, endpoint=bad)
