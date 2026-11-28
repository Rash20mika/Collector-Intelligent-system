# Tamil Nadu District Intelligence

The project includes a conventional website for public residents, Collectors, and PAs alongside the original Streamlit application.

## Run the website

1. Copy `.env.example` to `.env` if you do not already have a `.env` file.
2. Configure `DATABASE_URL` for PostgreSQL. The website creates its account, public issue, task, and meeting-minutes tables automatically. All sign-ins use registered accounts; shared `WEB_USERNAME`/`WEB_PASSWORD` and `PA_USERNAME`/`PA_PASSWORD` logins are not used. Set `WEB_SESSION_SECRET` to a long random value.
3. Set `GROQ_API_KEY` to enable assistant answers and voice transcription. `TAVILY_API_KEY` is optional and enables assistant web search and public-link extraction.
4. Start the website from the project directory:

   ```powershell
   .\.venv\Scripts\python.exe web_app.py
   ```

5. Open <http://127.0.0.1:8001>.

The website reads the incident database, source registry, district boundaries, and local index. The map uses `GET /api/incidents` for a 38-district, seven-day snapshot; `POST /api/incidents/refresh` searches Google News RSS in English and Tamil for 11 incident categories and geocodes recognized localities with OpenStreetMap Nominatim. Nominatim requests are rate-limited and cached in SQLite. The Refresh Incident Data button uses that same endpoint. A server-side scheduler runs the same refresh daily at 6:30 AM Asia/Kolkata while the web process is running. The legacy `POST /api/refresh` endpoint remains available for the configured RSS/Tavily refresh. All news reports are unverified and are not a complete or official incident register. The map uses the configured community GeoJSON boundary source; its 38 normalized district names are checked against the incident API keys, and its vintage should be verified before official use. The intelligence assistant sends questions to Groq and searches enabled official pages, government data APIs, and configured news domains through Tavily. Its local index combines BM25 keyword search with FastEmbed semantic search, searches full and focused query variants, and fuses rankings with reciprocal-rank fusion. Incident records are added only for incident-related questions and are filtered by matching terms or categories; duplicate evidence is removed before answering. Rebuild the local index from the Assistant page after source content changes. Supplied links are extracted directly through Tavily, and responses display only a few relevant, allowlisted sources. TNGIS metrics, AI answers, voice transcription, and public-link extraction require their configured sources or API keys.

District-specific assistant sources are scoped to the selected district, while statewide sources remain available. Chennai queries can use the NIC Chennai District portal and Greater Chennai Corporation; rebuild the local index from the Assistant page to add their content to indexed retrieval.

Assistant replies use a consistent format: direct answer, explanation, key points, and numbered citations linked to retrieved sources. The assistant is instructed to stay within retrieved evidence and say when a claim cannot be verified; correctness still depends on the coverage and freshness of available sources.

The public issue form supports microphone recording and audio uploads for English or Tamil descriptions. Groq Whisper detects the language and puts the transcript into the editable description; residents review it and submit the report themselves.

On submission, the configured Groq model translates the report to English (preserving English reports), then selects exactly one of the ten supported departments. The original and English text and the department suggestion are saved with the report; the suggestion is for Collector review, not an automatic dispatch or final decision. Existing issue grouping now keeps otherwise similar reports separate when their AI-assigned departments differ.

The Intelligent Assistant page automatically evaluates each answer in the background against the retrieved evidence. Its evaluation panel shows accuracy, relevance, hallucination rate, claim precision, and claim recall over the past 30 days. These are AI-judge estimates rather than human-verified ground truth, and use of the same model for generation and evaluation can introduce evaluator bias. Recall is available only for evaluations that recorded omitted evidence-backed facts; older evaluations cannot be backfilled because question and answer text are not stored. Evaluation totals are stored per Collector in the SQLite incident database.

The Collector evaluation panel also displays separate arithmetic averages from a fixed standard-query benchmark. Its 25 questions are listed in `assistant_benchmark_queries.txt`; run `python run_assistant_benchmark.py` to query the assistant and generate per-question metrics in `assistant_benchmark_results.csv`. If the AI provider rate-limits a run, `python run_assistant_benchmark.py --retry-failed` keeps successful rows and retries only the unscored questions. These benchmark averages are kept separate from the live 30-day evaluation totals.

The Collector site shows today's assigned tasks above the dashboard metrics and the upcoming tasks for the next seven days. A PA requests an account with their name, email, phone, district, and password; sign-in is blocked until a Collector registered for that district accepts the request. Collectors see and review pending requests for their own district. Tasks are stored in PostgreSQL and linked to both the approved PA and the Collector who approved them. Only that PA can manage the task, and only the corresponding Collector can see it and mark it complete.

PA requests use the in-app inbox only. The Collector dashboard refreshes pending requests while open, and each request has Accept and Reject actions. No external messaging service or WhatsApp credentials are used.

The PA site lets an approved Personal Assistant upload previous meeting dates, department names, and meeting information. Minutes and their semantic embeddings are stored in PostgreSQL and associated with the PA's approved Collector. A Collector can search only minutes assigned to their own account, so districts do not share meeting records. The FastEmbed model is loaded on first upload or search and may need to download its model files.

Public residents can register with their name, age, email, phone, district, living area, and password. Their profile is stored in PostgreSQL in `public_users`. Residents can submit an issue with its area and description, see their own reports, and view when a Collector resolves a report. The issue's district is taken from the resident's registered profile, not from the issue form.

Issue categorization is automatic and rule-based: description keywords route reports to education, roads, water, drainage, health, electricity, or other departments. Similar open reports are grouped by district, normalized area name, and category; one resident is counted once per grouped issue. A Collector sees only their registered district's open issues, category counts and chart, and can mark issues resolved. Resolved issues leave the open list and KPI totals. Grouping by area and department can combine distinct problems in the same locality, so Collectors should review the report details before resolving them. These submissions are community reports, not verified or emergency records.

On first PostgreSQL initialization, legacy SQLite tasks are copied only when their existing PA and Collector IDs form a valid approved district relationship; unassigned legacy tasks remain in the SQLite file and are not shown to users. Older `meeting_minutes_rag.json` records have no district ownership, so they are left untouched rather than being exposed to every Collector. Re-upload those minutes from the PA account for the correct district.

New Collectors can register with their name, email, phone number, city/district, and password. Collector and PA account profiles and password hashes, tasks, and meeting records are stored in the PostgreSQL database configured by `DATABASE_URL`. Registered Collectors see their name and district in a personalized greeting and only their own PA requests, tasks, and meeting records. Registration and sign-in are unavailable when PostgreSQL is not configured.

Collector approval is currently based on the district selected during public Collector registration, as configured for this workflow. That does not verify official identity: any person able to create a Collector account can claim a district and review its PA requests. Restrict public access or add an administrator-controlled Collector verification process before using this as an official approval system.

For a network-facing deployment, use HTTPS behind a production web server, set a persistent `WEB_SESSION_SECRET`, and use strong account credentials. The included WSGI server is intended for local development.

The original Streamlit entry point remains available as `app.py`; run `streamlit run app.py` only when you specifically want the Streamlit interface.
