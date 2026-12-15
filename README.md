# מערכת מחקר מניות (Buy-side)

מנוע מחקר מוסדי שמריץ בעצמו מחקר כמותי **ואיכותי** לפי [המתודולוגיה](docs/research-methodology.md): SEC EDGAR + Yahoo בלי מפתח, חישובי שווי/תרחישים/reverse DCF בפייתון, ו-LLM שהמשתמש מספק (ברירת מחדל: מזהה מודל `gpt-6-luna`, API תואם OpenAI). **אפס סודות בריפו** — אין מפתח בקוד, בקונפיג, בקומיטים או בארטיפקטים.

דשבורד: <https://davidorpeli.github.io/stock-research-system/>

## מה המערכת עושה

1. **צינור מחקר** — טיקר → עובדות → עסק → דוחות → תעשייה/מתחרים → מנועי צמיחה → סיכונים → מה שהשוק מגלם (reverse DCF) → תרחישים → ראיות מפריכות → שכבת Alpha → Investment Edge → מזכר עברי → research log. כל טענה מהותית: מקור + Fact/Inference/Hypothesis + ביטחון.
2. **מספרים בפייתון** — דוחות, מכפילים, reverse DCF, מחיר תרחיש = EPS×מכפיל, EV, CAGR, P(הפסד)/P>15/P>25. ה-LLM לא ממציא מספרים.
3. **שכבה איכותית ב-SQLite** — טקסט המזכר, יומן ראיות, היסטוריית תזה, השערות, סתירות, שאלות פתוחות.
4. **ניטור מתמשך** — שבועי (+ אחרי דוחות): 8-K / 10-Q / 10-K / Form 4 וחדשות; ה-LLM מעריך אם התזה מתחזקת/נחלשת ואם נורת kill נדלקה; אחרי earnings רענון מלא.
5. **דשבורד RTL** — מזכר עברי, ציר ראיות, השערות, היסטוריית תזה, לצד התרחישים והמחיר.
6. **מעקב מחיר יומי** — בלי מפתח LLM (Yahoo / Stooq).

## מפתח LLM — שלושה מצבים (הבעלים יוצר את המפתח)

המזהה `gpt-6-luna` הוא ברירת המחדל ב-`config/research.json`. **הוא חייב להתאים למזהה אצל הספק.** משנים בלי לגעת בקוד:

| מקור | משתנה |
|---|---|
| קובץ (בלי סוד) | `config/research.json` → `llm.base_url`, `llm.model` |
| סביבה | `LLM_BASE_URL`, `LLM_MODEL` (או `LLM_MODEL_ID`) |
| GitHub Actions | Repository **variables** `LLM_BASE_URL`, `LLM_MODEL` |

### (א) GitHub Actions

1. Settings → Secrets and variables → Actions → **New repository secret**
2. Name: **`LLM_API_KEY`** (בדיוק). Value: המפתח מהספק. אף פעם לא בקומיט.
3. (רשות) Settings → Secrets and variables → Actions → **Variables**: `LLM_BASE_URL` (למשל `https://api.openai.com/v1`), `LLM_MODEL` (אם שונה מ-`gpt-6-luna`), `EDGAR_USER_AGENT` (`שם + אימייל` — SEC דורשת User-Agent).
4. Actions → **Run research** → ticker → Run workflow.

אם ה-secret חסר, ה-workflow רץ ב-`--dry-run`: נתוני EDGAR/Yahoo ומספרי Python נשמרים; שלבי ה-LLM מדולגים עם Hypothesis בביטחון נמוך. **Daily market update ממשיך לעבוד בלי מפתח.**

### (ב) דשבורד (דפדפן)

עמוד [הגדרות](settings.html): מדביקים מפתח. נשמר **רק** ב-`localStorage`, עם כפתור מחיקה ואזהרה.

**מגבלת CORS:** GitHub Pages לא יכול לקרוא ל-`data.sec.gov` או ל-API של הספק מהדפדפן. המפתח **לא** נשלח לשרת ביניים. «מחקר חדש» מפעיל את ה-workflow ב-GitHub אם שמרתם PAT מקומי (`actions:write`) — נשלח רק הטיקר. בלי PAT: Actions ידני או CLI.

### (ג) CLI מקומי

```bash
cp .env.example .env   # .env ב-.gitignore
export LLM_API_KEY=…          # לא בקומיט
export LLM_BASE_URL=https://api.openai.com/v1
export LLM_MODEL=gpt-6-luna   # חייב להתאים לספק
python -m pip install -e ".[dev]"
python -m research run TTMI
python -m research run TTMI --dry-run   # בלי LLM
python -m research refresh
```

## מה עובד בלי מפתח מול מה שצריך מפתח

| יכולת | בלי `LLM_API_KEY` | עם מפתח |
|---|---|---|
| מחירים יומיים, מדדים, התראות, Pages | כן | כן |
| EDGAR companyfacts / submissions / filings | כן | כן |
| Yahoo quoteSummary, אומדנים, גרף | כן | כן |
| reverse DCF, תרחישים מכניים, מכפילים (Python) | כן | כן |
| שיפוט איכותי, מזכר עברי, שכבת Alpha, ניטור תזה | placeholders / דילוג | הצינור המלא |
| חיפוש ווב | DuckDuckGo HTML (keyless, Tier 4) | המודל מקבל כלי `web_search`; המימוש הוא DuckDuckGo בלי מפתח (Tier 4). אין מפתח חיפוש נפרד |

## CLI

```bash
python -m research init-db
python -m research ingest data/memos/TICKER-YYYY-MM-DD.json
python -m research run TICKER [--dry-run] [--commit]
python -m research refresh [--ticker TICKER] [--dry-run]
python -m research daily --issues --build-dashboard
python -m research build-dashboard
```

תקרת עלות: `LLM_MAX_STEPS` (ברירת מחדל 20), `LLM_MAX_TOTAL_TOKENS` (60000), `LLM_MAX_TOKENS_PER_CALL`, `LLM_RETRIES`. מוגדרים גם ב-`config/research.json`.

## פריסה

| Workflow | תפקיד |
|---|---|
| `ci.yml` | pytest עם LLM מדומה + gitleaks (אין מפתח אמיתי ב-CI) |
| `daily.yml` | מחירים ומדדים — **לא** צריך LLM |
| `research.yml` | `workflow_dispatch` טיקר; קורא `secrets.LLM_API_KEY` או dry-run |
| `refresh.yml` | cron שבועי + ידני; אחרי earnings מריץ מחקר מלא אם יש מפתח |
| `pages.yml` | בניית הדשבורד |

Settings → Pages → Source = **GitHub Actions** (חד-פעמי אצל הבעלים).

User-Agent ל-EDGAR: ברירת מחדל כוללת קישור לריפו. מומלץ להגדיר `EDGAR_USER_AGENT` עם שם ואימייל אמיתיים.

---

## English

Phase 2 runs **deep research** (quant + qual) in-repo. Numbers come from keyless SEC EDGAR + Yahoo and are computed in Python. The LLM is **your** OpenAI-compatible key; default model id `gpt-6-luna` is configurable and **must match the provider**. Zero secrets in git.

**Add the key**

1. **Actions:** repo secret named exactly `LLM_API_KEY`. Optional vars `LLM_BASE_URL`, `LLM_MODEL`, `EDGAR_USER_AGENT`. If the secret is missing, research/refresh skip the LLM; daily prices still run.
2. **Dashboard:** paste the key on Settings — `localStorage` only, with a clear button. CORS blocks EDGAR/provider calls from GitHub Pages; “run research” dispatches the GitHub workflow (ticker only, never the LLM key) if a GitHub PAT is stored, otherwise use Actions/CLI.
3. **CLI:** `export LLM_API_KEY=…` (and optional `LLM_BASE_URL` / `LLM_MODEL`).

**Dry-run:** `python -m research run TICKER --dry-run` — fetches data, computes valuation, writes Hypothesis/low-confidence placeholders.

Full spec: [`docs/research-methodology.md`](docs/research-methodology.md).
