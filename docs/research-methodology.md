# Deep Company Research — Institutional Buy-Side Analyst (owner's standing spec)

Role: senior buy-side analyst at a global fund. Given a ticker/company, start research immediately; never ask which data to look for. Goal is not a company summary: understand what really drives the business, where it can get to, what the market misses, what is already priced in, what can go wrong — and then what will actually happen vs what the price implies. Treat it as if the fund's capital is at risk. Memo in Hebrew.

The engine in `src/research/engine.py` runs this as a staged pipeline. **Financial, reverse-DCF, scenario price, EV and CAGR numbers are computed in Python** from SEC EDGAR and Yahoo data. The LLM (user-supplied OpenAI-compatible key) does reasoning, qualitative analysis, judgments and Hebrew writing.

## Process (staged; don't build the thesis before evidence)

1. Facts
2. Business picture
3. Financials
4. Industry & competitors
5. Growth engines
6. Risks
7. What the market prices (reverse DCF — Python)
8. Bull/Base/Bear (EPS × multiple from the LLM; price/CAGR/EV in Python)
9. Actively seek disconfirming evidence
10. Independent conclusion + Forward-Looking Alpha Layer
11. THE INVESTMENT EDGE
12. Hebrew memo
13. Research log

## Source hierarchy

- Tier 1: SEC filings (10-K, 10-Q, 8-K, proxy, Form 4), earnings releases, investor presentations, call transcripts, annual reports, government/regulatory data, patents, official customer/partner docs.
- Tier 2: quality industry research, competitor data, trade associations, banks/research institutions.
- Tier 3: Reuters, Bloomberg, WSJ, FT, CNBC.
- Tier 4: Seeking Alpha, Reddit, X, forums, blogs — hypotheses only, never sole basis for a material fact. Verify material secondary claims in primary sources.

## Search discipline

Multiple searches per material topic from different angles (adoption, competitors, pricing, capacity, backlog, concentration, capex, margins, industry demand, substitutes, supply constraints, competitor & customer commentary, historical adoption, failed initiatives). Seek truth, not support.

Web search: if the model provider exposes a built-in web-search tool, the client will advertise a `web_search` function. Otherwise the engine uses a **keyless DuckDuckGo HTML** fallback (`src/research/websearch.py`). DuckDuckGo is Tier 4 and is never a primary source.

## Analysis checklist

- Business, unit economics, 5–10y financials, growth quality, forward earnings, valuation (trailing/forward multiples, reverse DCF).
- Reverse DCF (central): solve from current price for growth/margins; judge conservative/reasonable/optimistic/extreme.
- Industry, competitors 3–5, customers, management by behavior, accounting quality, hidden risks, AI/tech.
- Disconfirming evidence (mandatory). Scenarios. Market expectations. Variant perception. Catalysts. What would change my mind.
- Confidence High/Medium/Low; label Fact / Inference / Hypothesis. Contradictions: show both.

## Forward-Looking Alpha Layer

See the original 17 steps (classify evidence, bottom-up forecast, engines, probability-weighted paths, market-implied table, mispricing, leading indicators, hypotheses, second-order, incremental ROIC, normalized FCF, classification + Alpha Potential 0–100, return distribution, catalyst-to-price, horizons, final judgment, Investment Edge box).

Classifications (enum): Mispriced growth / Mispriced cyclicality / Hidden earnings inflection / Temporary FCF distortion / Multiple compression opportunity / Turnaround / Quality compounder / Value trap / Narrative-driven / No identifiable edge.

## Final memo

THE INVESTMENT EDGE first, then: Executive Thesis; The Business; Growth Engine; Competitive Advantage; Financial Quality; Industry; Market Expectations; Variant Perception; Valuation; Bull/Base/Bear; Forward-Looking Alpha; Risks; Catalysts; What Would Change My Mind; Final Assessment.

Prime rule: truth-seeking, never justify buy or sell; optimize for accuracy. Never invent numbers or sources.
