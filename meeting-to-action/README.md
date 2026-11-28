# Meeting-to-Action | LangGraph MVP

A local-first, draft-only workflow for converting an authorized meeting transcript into evidence-linked decisions, action items, questions, minutes and a follow-up email. No microphone, email, calendar, cloud model, account privileges or action tools.

## Run (Python 3.11+)

```sh
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python agent.py --demo
python -m streamlit run app.py --server.address 127.0.0.1
```

The default demo is deterministic and uses a fixed fictional transcript, not AI inference. For arbitrary authorized transcripts, install Ollama separately and run `ollama pull qwen2.5:3b` (start `ollama serve` if needed). Turn demo off, select the installed model and paste your transcript. Or use `python agent.py --file transcript.txt --model qwen2.5:3b`. Model availability, speed and quality depend on your machine.

## Architecture

`START → extract → verify → draft → END` with a conditional edge from verify to extract for one bounded correction attempt. The extraction node uses structured JSON from local Ollama. Verification requires exact source quotes and checks that stated owners/deadlines appear in the quote; it rejects malformed/unsupported items. The drafting node uses only accepted items and performs no external actions. Missing dates/owners remain unspecified. Relative dates remain verbatim. No semantic entailment guarantee: review all claims and quotes before exporting.

## Security and limits

Local loopback Ollama requests only (proxies and redirects disabled); no external action APIs or credentials. Start the UI bound to localhost. No background capture, no automatic file writes, no transcript persistence by this app beyond session state, no sending. Downloads are user-initiated. Local runtime and Ollama settings remain the owner's responsibility. This is not a hardened sandbox or production security certification. Use only consented, authorized meeting records. Transcript limit: 24,000 characters. Live inference and extraction quality must be tested on the target machine.

## Tests

`python -m unittest discover -s tests -v`

## Interview demo

1. Run the sample in Streamlit. Show decisions, three actions, source quotes and an unresolved budget question.
2. Show the unspecified deadline for Arun's data-quality action.
3. Explain conditional retry and rejection of unsupported evidence, then show the draft email without a send capability.
4. Run with your local model and a fresh fictional transcript to demonstrate real inference.

Future work: optional read-only calendar/email integrations and explicit-consent transcription; keep draft-only capabilities and isolate the permission layer.
