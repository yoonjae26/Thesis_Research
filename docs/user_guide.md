# User guide and demo scenario

Open http://127.0.0.1:8100 after starting the backend. The interface is in English by default; switch to Korean or
Vietnamese in the sidebar (*Interface language*). The screen names below are the Vietnamese labels. Reports can be
written in English, Korean or Vietnamese.

## Screens

| Screen | What you do |
|---|---|
| **Dashboard** (`#/`) | See every research session with its status and last update, filter by text, open or delete a session (deleting asks for confirmation). The sidebar lists recent sessions and shows which LLM is connected. |
| **Nghiên cứu mới** (`#/new`) | Enter a title, a research question and an optional scope (e.g. "Bài báo từ 2023 trở đi"). Choose the report language (vi/en/ko), the maximum number of papers (3–15) and the search sources. Example questions fill the form in one click. Creating the session starts the planner. |
| **Workspace** (`#/p/<id>/<tab>`) | A stepper shows *Kế hoạch → Tìm kiếm → Lập chỉ mục → Phân tích → Báo cáo*, each marked done, running or failed. The **Hoạt động của Agent** panel shows the agent's task-level log live; it never shows chain-of-thought. A failed step shows its reason and a **Chạy lại bước này** button. |
| **Kế hoạch** tab | Review and edit the plan line by line: sub-questions, English search queries, keywords, inclusion/exclusion criteria, start year, report outline. Click **Lưu & xác nhận kế hoạch** to approve it. Nothing is searched before you approve. |
| **Nguồn** tab | Search funnel: API results → after dedup → screened by the LLM → selected → excluded. Each paper card shows its key (S1…), authors, year, venue, provider, DOI verification, missing fields, the screening reason and the abstract. Toggle **Dùng** to include or exclude a paper, **Mở nguồn** opens the DOI/URL, **Chi tiết** opens the source panel. Drag a PDF into the drop zone, either as a new source or attached to a found paper. **Lập chỉ mục → Phân tích → Báo cáo** runs the rest of the workflow. |
| **Phân tích** tab | Comparison table (objective, method, data, results, limitations; "không nêu" when the source does not state it). Similarities, differences, suggested gaps, and the answer to each sub-question with its evidence status and the retrieved passages (page and similarity score). Ends with per-source summaries. |
| **Báo cáo** tab | The report with a table of contents. Every `[S#]` is a button: clicking it opens the source panel with metadata, a DOI link, the agent's summary and every claim checked against that source. The citation-check panel shows sources cited, invalid IDs, paragraphs without citation, claims supported, and how many paragraphs were rewritten to match the evidence. **Chỉnh sửa** opens a Markdown editor with live preview; saving creates a new version and re-validates every citation. Download as Markdown or PDF. |

## Demo scenario (about 6 minutes, live data)

1. **Nghiên cứu mới**: click the example "Ứng dụng AI Agent trong nghiên cứu khoa học" (scope "Bài báo từ 2023 trở đi"), choose Tiếng Việt and 8 papers, then create.
2. **Kế hoạch**: show the sub-questions and English queries, edit one query, then approve the plan.
3. **Tìm kiếm**: watch the activity panel (queries per provider, dedup, screening). In **Nguồn**, show the funnel, point at a paper screened as "Ít liên quan" and its reason, then open a DOI to show the source is real.
4. Drop one open-access PDF (e.g. an arXiv paper on the topic) and attach it to its source.
5. **Lập chỉ mục → Phân tích → Báo cáo**. While it runs, explain RAG: chunks with page numbers, E5 embeddings, Chroma.
6. **Phân tích**: the comparison table, then one sub-question with its evidence passages.
7. **Báo cáo**: the citation-check metrics; click a `[S#]` to open its source panel; open **Xem chi tiết từng nhận định** to show a rewritten claim and its original. Edit a sentence to cite a fake `[S42]`, save, and show that it is struck through and flagged. Download Markdown and PDF.
8. Close with the model comparison (base vs fine-tuned) in the README.

Only demonstrate with sources that are reachable and whose metadata you have checked.
