# Sahitya Setu (સાહિત્ય સેતુ)

A web platform for reading and researching Gujarati literature. You upload a
Gujarati book as a PDF and ask questions about it in Gujarati or English. Every
answer comes **only from that book**, cites the exact page it comes from, and
says plainly when the book does not contain the answer. The platform also
writes summaries of the whole book and of each chapter, in Gujarati or English.

The book is the only source of truth. Unlike a general chatbot, the system may
not answer from its own knowledge, and every answer can be checked against the
page it cites.

BTech Mini Project, Dhirubhai Ambani Institute of Information and
Communication Technology (DA-IICT), Gandhinagar, by Kathan Parikh and
Urvesh Dabhi.

---

## Contents

- [What it does](#what-it-does)
- [How it works](#how-it-works)
- [Design decisions](#design-decisions)
- [Tech stack](#tech-stack)
- [Repository layout](#repository-layout)
- [Setup](#setup)
- [Configuration](#configuration)
- [API](#api)
- [Data model](#data-model)
- [Tests](#tests)
- [Measurements](#measurements)
- [Future upgrades](#future-upgrades)
- [Limitations](#limitations)
- [Books and copyright](#books-and-copyright)
- [Team and licence](#team-and-licence)

---

## What it does

- **Upload a Gujarati PDF**, digital or scanned. Digital pages are read
  directly; scanned pages, and pages set in old non-Unicode Gujarati fonts,
  are read with OCR.
- **Ask in Gujarati or English.** A Gujarati question gets a Gujarati answer.
  An English question gets an English answer in which every point is backed
  by the book's own Gujarati sentence, so a reader who does not know Gujarati
  can still verify it.
- **Cited answers.** Every statement carries the page it comes from; clicking
  a citation shows the passage.
- **Explicit "not found".** If the book does not answer the question, the
  system says so instead of guessing.
- **Summaries** of the whole book and of every chapter, in Gujarati or
  English. Each language is built once and saved.
- **Accounts.** Each user signs in and sees only their own books.

## How it works

### Ingesting a book

```
PDF ──► text per page ──► running headers removed ──► chapters detected
          │                                                  │
          ├─ digital page: Poppler pdftotext                  ▼
          └─ scanned / legacy font: Tesseract OCR (guj+eng)  chunks (~400 tokens,
                                                              50 overlap, never
                                                              across a chapter)
                                                                 │
                         ┌───────────────────────────────────────┤
                         ▼                                       ▼
          embeddings (multilingual-e5-base,          BM25 index (rebuilt in
          768-d) stored in Postgres/pgvector         memory from chunk text)
```

1. **Text extraction** (`backend/processing/pdf_extractor.py`). Digital pages
   are read with Poppler's `pdftotext -raw`. A page whose text layer is too
   thin, or is in a legacy (pre-Unicode) Gujarati font, is rendered at 300 DPI
   and read with Tesseract (`guj+eng`). Page numbers and book titles repeated
   at the top or bottom of pages are removed.
2. **Chapter detection** (`backend/processing/chunker.py`). Recognises
   headings such as `પ્રકરણ ૩`, `ખંડ-૨`, `પ્રથમ ખંડ` (with the title on the
   next line), `૩. વિદાય`, a bare number with the title below it, and, for
   anthologies and textbooks, a title followed by an author line
   (`- કરસનદાસ માણેક`), checked against the book's table of contents when
   it has one.
3. **Chunking.** Sentences are split on the Gujarati danda (`।`) as well as
   Latin punctuation and packed into chunks of about 400 tokens with 50
   tokens of overlap. A chunk never crosses a chapter boundary and records
   its page range and chapter, which is what makes page citations possible.
   The text of every page is also stored, so a citation can be checked
   against the exact page.
4. **Indexing.** Chunks are embedded with `intfloat/multilingual-e5-base`
   (with the `passage:` / `query:` prefixes the model expects) and stored in
   Postgres with pgvector. The BM25 index is rebuilt from chunk text the first
   time a book is searched.

Ingestion runs in the background and uses no LLM calls; the client polls the
book's status (`pending` → `processing` → `ready` or `failed`).

### Answering a question

The question goes through a LangGraph state machine
(`backend/qa/graph.py`):

```
 (English question only)
  translate ──┐
              ▼
       retrieve ──► grade ──┬─(a passage answers it)──► generate ──┬─► answer
           ▲         ▲      ├─(none, first time)──► widen          │
           │         └──────┼───────────────────────┘              │
           │                ├─(none, rewrites left)──► rewrite      │
           └────────────────┘                                      │
                            └─(none, out of rewrites)──► fallback ◄┘ (NOT_FOUND
                                                          "not in    or failed
                                                          the book"  checks)
```

- **translate** (English questions only): the question is translated to
  Gujarati for searching. Grading and the answer still use the user's own
  question.
- **retrieve**: hybrid search. BM25 (top 10) and vector search (top 10) are
  fused with Reciprocal Rank Fusion (k = 60) and the top 5 passages are kept.
  For an English question the original English is searched as a third,
  vector-only list, in case the translation is wrong. BM25 is skipped for a
  query with no Gujarati script, because it cannot match the book's words.
- **grade**: the LLM judges each passage separately: could the question be
  answered from this passage alone? Only passages that pass go on.
- **widen** (once per question): if no passage passes, the top 3 are joined
  with the chunk before and after them and graded again. This finds answers
  that a chunk boundary cut in half.
- **rewrite** (up to 2 times): the query is rephrased in Gujarati and the
  search runs again.
- **generate**: the answer is written from the passages that passed, with a
  page citation on every line. The model may reply `NOT_FOUND`.
- **fallback**: the only place a "not in the book" answer is produced.

Every generated answer is then checked before it is shown
(`backend/qa/grounding.py`):

1. Every line must cite a page, and every cited page must be one the model
   was shown.
2. Every quotation must match the passage character for character (a slip
   of up to 2 characters is replaced with the book's exact text).
3. Every number, and every English word in a Gujarati answer, must appear in
   the passages.
4. Where a passage spans two pages, the citation must name the exact page
   that holds the statement.
5. An LLM check judges every claim, together with the question, against the
   passages it cites: a claim that adds information, changes the meaning,
   names the wrong person or does not actually answer the question is
   rejected.

An answer that fails is regenerated once with the problems listed; if it fails
again, the user gets "not found". If the language model cannot be reached,
the user gets a service error rather than a false "not found".

### Summaries

Summaries are built map-reduce style (`backend/summarization/summarizer.py`):
each chapter's chunks are summarised in batches of about 6,000 tokens, the
partial summaries are combined into a chapter summary, and the book summary is
written from the chapter summaries. A book without detectable chapters is
summarised in fixed-size sections. Summaries are saved per book, chapter and
language, so each language is built only once.

## Design decisions

| Decision | Why | Alternative considered |
|---|---|---|
| Hybrid search (BM25 + vectors, RRF) | Gujarati books are full of proper nouns (people, villages, coined terms) that an embedding model may not represent well; BM25 matches them exactly. | Vector search only. |
| Reciprocal Rank Fusion | BM25 scores are unbounded and cosine similarities lie in [-1, 1]; RRF uses only rank positions, so neither list dominates by scale. | Averaging normalised scores. |
| `multilingual-e5-base` | Covers Gujarati, is trained for question → passage retrieval, and runs on a laptop CPU. | Larger multilingual models (e5-large, bge-m3): better cross-lingual matching, but slower on CPU and 1024-d vectors. |
| A grading step and a fixed set of checks | A plain retrieve-then-answer pipeline answers even when retrieval found nothing useful. Refusal is decided in one place (fallback), and answers are verified by code where possible. | Relying on the prompt alone. |
| LangGraph | Conditional routing (grade → widen/rewrite/generate/fallback) and a per-step trace returned with every answer. | A plain Python loop, which would also work. |
| Postgres + pgvector, exact search per book | A book has a few hundred chunks, so exact search is fast and always returns `top_k` results from that book only. | ChromaDB (used in an earlier version); an HNSW index over all books, which filters by book after the search. |
| Poppler `pdftotext -raw` for digital pages | PyMuPDF misreads some Gujarati letter clusters: on one 282-page book it dropped about 5,200 halants and doubled 1,131 vowel signs. | PyMuPDF (still the fallback); pdftotext `-layout`, which split words apart. |
| Translating English questions for search | BM25 cannot match English words to Gujarati text, and e5 matches English to Gujarati less closely than Gujarati to Gujarati. | Searching with the English question only. |
| Free LLM tiers (Groq, Gemini) | No paid services; the provider is one setting and the other is used automatically if the first fails. | Paid APIs. |

## Tech stack

| Part | Technology |
|---|---|
| Backend | Python 3.14, FastAPI, Uvicorn |
| PDF text | Poppler `pdftotext`, PyMuPDF |
| OCR | Tesseract 5 with the Gujarati language pack, `pdf2image` |
| Embeddings | `intfloat/multilingual-e5-base` via sentence-transformers (CPU) |
| Keyword search | `rank-bm25` (BM25Okapi) |
| Vector store and database | Supabase Postgres with pgvector |
| File storage | Supabase Storage (private bucket) |
| Login | Supabase Auth (email) |
| QA pipeline | LangGraph |
| Language models | Groq (`openai/gpt-oss-120b`) and Google Gemini (`gemini-3.8-flash`), free tiers |
| Evaluation | RAGAS |
| Frontend | React 19, TypeScript, Vite, TanStack Query, React Router |
| Tests | `unittest` (backend), Vitest (frontend) |

## Repository layout

```
backend/
  api/            FastAPI app (main.py) and sign-in / rate limits (auth.py)
  processing/     PDF text extraction, OCR, chapter detection, chunking
  indexing/       embeddings, BM25, pgvector store, hybrid search
  qa/             LangGraph pipeline, prompts, grounding checks, LLM client
  summarization/  chapter and book summaries
  evaluation/     RAGAS evaluation and the hand-written test set
  db/             Postgres access, schema.sql, Supabase Storage
  tests/          backend tests
  config.py       every setting, read from backend/.env
frontend/
  src/pages/      library, book, sign-in, help
  src/features/   ask (questions and answers), summary, library, contents
  src/api/        typed client for the backend
  README.md       frontend details
```

## Setup

You need macOS or Linux, Python 3.14, Node 20 or newer, a free
[Supabase](https://supabase.com) project, and a free API key from
[Groq](https://console.groq.com/keys) and/or
[Google AI Studio](https://aistudio.google.com/apikey).

### 1. OCR and PDF tools

```bash
brew install poppler tesseract
curl -L -o /opt/homebrew/share/tessdata/guj.traineddata \
  https://github.com/tesseract-ocr/tessdata_best/raw/main/guj.traineddata
```

On Linux, install `poppler-utils` and `tesseract-ocr` with your package
manager and put `guj.traineddata` in Tesseract's `tessdata` folder.

### 2. Supabase

1. Create a project.
2. In the SQL Editor, run `backend/db/schema.sql`. It is safe to run again
   later; it also upgrades databases created by earlier versions.
3. In Storage, create a **private** bucket called `books`.
4. In Authentication, enable email sign-in.

### 3. Backend

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.lock.txt
cp .env.example .env    # then fill it in (see Configuration)
.venv/bin/uvicorn api.main:app --port 8000
```

The first start downloads the embedding model from Hugging Face; every start
loads it, which takes about 30 seconds. Wait for
`Uvicorn running on http://127.0.0.1:8000`. API
documentation is then at http://localhost:8000/docs.

### 4. Frontend

```bash
cd frontend
npm install
cp .env.example .env.local    # then fill it in
npm run dev                   # http://localhost:5173
```

`.env.local` needs `VITE_API_URL` (default `http://localhost:8000`),
`VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY` (the anon / publishable key,
never the secret key). See [frontend/README.md](frontend/README.md).

## Configuration

All settings live in `backend/.env` (template: `backend/.env.example`).

| Setting | Default | Meaning |
|---|---|---|
| `SS_DATABASE_URL` | — | Supabase Postgres connection (Session pooler) |
| `SS_SUPABASE_SECRET` | — | Supabase secret key, server only |
| `GROQ_API_KEY`, `GEMINI_API_KEY` | — | LLM keys |
| `SS_LLM_PROVIDER` | `gemini` | `groq` or `gemini` |
| `SS_GROQ_MODEL` | `openai/gpt-oss-120b` | Groq model |
| `SS_GEMINI_MODEL` | `gemini-3.8-flash` | Gemini model |
| `SS_LLM_AUTO_FALLBACK` | `true` | Use the other provider if the first fails |
| `SS_CHUNK_SIZE`, `SS_CHUNK_OVERLAP` | `400`, `50` | Chunk size and overlap, in tokens |
| `SS_BM25_TOP_K`, `SS_VECTOR_TOP_K` | `10`, `10` | Candidates from each search |
| `SS_FINAL_TOP_K` | `5` | Passages kept after fusion |
| `SS_RRF_K` | `60` | Reciprocal Rank Fusion constant |
| `SS_MAX_QUERY_REWRITES` | `2` | Query rewrites before "not found" |
| `SS_WIDEN_TOP_N` | `3` | Passages widened with their neighbours |
| `SS_OCR_LANG`, `SS_OCR_DPI` | `guj+eng`, `300` | Tesseract languages and resolution |
| `SS_TESSERACT_CMD`, `SS_POPPLER_PATH` | — | Tool locations, if not on `PATH` |
| `SS_SUMMARY_LANGUAGE` | `gujarati` | Summary language when none is asked for |
| `SS_ASKS_PER_HOUR`, `SS_SUMMARIES_PER_HOUR`, `SS_UPLOADS_PER_HOUR` | `20`, `5`, `5` | Per-user hourly limits, to protect the shared LLM quota |
| `SS_MAX_UPLOAD_MB` | `50` | Largest PDF accepted |
| `SS_CORS_ORIGINS` | `http://localhost:3000,http://localhost:5173` | Allowed frontend origins |
| `SS_ALLOW_LIVE_EVALUATION` | `false` | Allow `/api/evaluate` to run (it uses a day's LLM quota) |

## API

Every route except `/api/health` needs a Supabase sign-in token
(`Authorization: Bearer …`), and users only see their own books.

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/health` | Status and the configured models |
| POST | `/api/upload` | Upload a PDF; ingestion runs in the background (`?wait=true` runs it inline) |
| GET | `/api/documents` | The user's books |
| GET | `/api/documents/{doc_id}` | One book: status, progress, page and chunk counts, chapters |
| DELETE | `/api/documents/{doc_id}` | Delete a book and everything stored for it |
| POST | `/api/ask` | `{doc_id, question}` → answer, citations, passages, and the graph's trace |
| GET | `/api/summary/{doc_id}` | Book summary (`?language=gujarati\|english`, `?force=true` to rebuild) |
| GET | `/api/summary/{doc_id}/chapters` | Chapter summaries (same options) |
| GET | `/api/evaluate/{doc_id}` | Run the RAGAS evaluation (`?cached=true` returns the last report) |

## Data model

Defined in `backend/db/schema.sql` (Postgres, row-level security on; the
backend does its own per-user checks).

| Table | Holds |
|---|---|
| `documents` | One row per book: owner, file, status, page/chunk counts, extraction statistics |
| `chapters` | Detected chapters with their page ranges |
| `chunks` | Chunk text, page range, chapter and its 768-d embedding (pgvector) |
| `pages` | The text of every page, for exact page citations |
| `summaries` | Book and chapter summaries, per language |
| `evaluations` | Saved evaluation reports |

## Tests

```bash
cd backend && .venv/bin/python -m unittest discover -s tests   # 203 tests
cd frontend && npm test                                         # 65 tests
```

The backend tests drive the QA graph with a scripted language model, so they
check the pipeline's logic (routing, grounding checks, citations, extraction,
chapter detection, storage) and never call a real provider. The database tests
run against the database in `SS_DATABASE_URL` using a throwaway book that is
deleted afterwards. **The tests check that the system behaves as designed; they
do not measure answer quality.**

## Measurements

PDF text extraction, measured by the team when choosing how to read digital
pages. Each page's extracted text was compared with a reference: for
*Divasvapna*, the proofread Wikisource transcription; for *natya-sarjan*, a
count of halants (`્`) and doubled vowel signs, since a doubled sign never
occurs in correct Gujarati.

| Book | PyMuPDF | Poppler `pdftotext -raw` |
|---|---|---|
| *Divasvapna* (122 pages), against the proofread text | 352 differences | 0 differences |
| *natya-sarjan* (282 pages) | about 5,200 halants lost, 1,131 doubled vowel signs | every halant kept, 14 doubled vowel signs |

Answer accuracy has not been measured yet; see [Future upgrades](#future-upgrades).

## Future upgrades

- **Run the evaluation.** A RAGAS evaluation (faithfulness, answer relevancy,
  context recall) plus refusal accuracy and citation-page accuracy is
  implemented in `backend/evaluation/` with a hand-written test set, but has
  not been run in full: on free tiers it needs several days of quota.
- **Evaluation dashboard** in the frontend to show those results.
- **Measure retrieval accuracy** on the demo book: how often the right page
  is among the passages sent to the model, for BM25 alone, vector search
  alone and the hybrid.
- **Measure OCR accuracy** by comparing Tesseract's output on a scanned book
  with a proofread transcription of the same book.
- **Gujarati-aware keyword search:** strip case endings (`માણેકનો` →
  `માણેક`) and unify spelling variants and Gujarati/Latin digits in BM25.
- **Whole-book questions** ("who are the main characters?") answered from the
  stored chapter summaries instead of five passages.
- **A different model as judge**, so answers are not graded and checked by
  the same model that wrote them.
- **Build summaries in the background** instead of during the web request.
- **Keep question history on the server**, so it is available on any device.
- **Two-column PDFs**, which `pdftotext -raw` may read out of order.

## Limitations

- **Free-tier quota.** One question costs roughly 5,000–16,000 tokens over
  3–9 LLM calls; a free Groq key allows about 200,000 tokens a day, shared by
  all users. An answer can take up to a minute.
- **What retrieval cannot do.** The system reads the 5 best passages, not the
  whole book, so questions about the whole book ("who are the main
  characters?"), counting or listing across chapters, and comparisons between
  chapters are not answered well. On an anthology such questions are
  answered "not found".
- **The model can misread Gujarati**, especially dialogue (who is speaking to
  whom). The checks usually catch the wrong answer, and the user then gets
  "not found" instead.
- **English answers are translations** by the language model and can be
  wrong; the Gujarati quotation beside each point is the safeguard.
- **Answers can differ between runs** of the same question.
- **OCR errors** in scanned books go into the index and into quotations.
  OCR accuracy has not been measured.
- **Chapter detection is rule-based** and can miss or misname chapters in
  unusual layouts.
- **BM25 does not strip Gujarati suffixes**, so `માણેક` does not match
  `માણેકનો`; spelling variants and Gujarati vs Latin digits are not unified.
- **`pdftotext -raw`** reads text in stored order, which is right for
  single-column books but may jumble a two-column layout.
- **Single server process.** Rate limits and the BM25 cache live in memory,
  summaries are built during the web request, and an upload interrupted by a
  restart is marked failed.
- **Question history** is kept in the browser only.

## Books and copyright

The platform stores the full text of uploaded books in Supabase and sends
passages to the language model providers (Groq, Google) to answer questions.
Upload only books you may use this way, such as works in the public domain.
In India, copyright lasts until 60 years after the author's death.

Books used during development:

- **દિવાસ્વપ્ન** (*Divasvapna*), Gijubhai Badheka, 2nd edition 1943. Public
  domain in India (the author died in 1939). Text from the proofread
  transcription on [Gujarati Wikisource](https://gu.wikisource.org/wiki/%E0%AA%A6%E0%AA%BF%E0%AA%B5%E0%AA%BE%E0%AA%B8%E0%AB%8D%E0%AA%B5%E0%AA%AA%E0%AB%8D%E0%AA%A8),
  licensed CC BY-SA 4.0. Printed page 91, marked "without text" on
  Wikisource, was transcribed by the team from the scan on
  [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Divasvapna.pdf).
- A Gujarati state-board textbook, used for testing only. It is copyrighted,
  so it is not in this repository.

Book PDFs are kept out of git (`backend/*.pdf` in `.gitignore`).

## Team and licence

- Kathan Parikh (202301133)
- Urvesh Dabhi (202301064)

BTech Mini Project, DA-IICT, Gandhinagar, 2026.

Code licensed under the [MIT License](LICENSE).
