# מערכת מחקר מניות (Buy-side)

מאגר מזכרי מחקר מוסדי, מעקב אחרי **Investment Edge**, תרחישים, זרזים וקריטריוני הריגה, ודשבורד סטטי. הכל רץ על GitHub: SQLite בתוך הריפו, Actions, ו-GitHub Pages. **אין מפתחות API, אין repo secrets** — מותר רק `GITHUB_TOKEN` המובנה של Actions.

דשבורד: <https://davidorpeli.github.io/stock-research-system/>

## מה המערכת עושה

1. **מסד גרסאות** — SQLite (`data/research.db`) עם חברות, מזכרים (גרסה לכל טיקר/תאריך), Investment Edge, תרחישים, זרזים, טריגרים, אינדיקטורים מובילים, צילומי מחיר, מדדים יומיים ויומן אירועים.
2. **קליטת מזכר** — CLI בפייתון שמוודא JSON מול הסכמה ושומר גרסה חדשה בלי למחוק ישנות.
3. **שימוש במחקר** — workflow יומי מושך מחירים בחינם (Yahoo, ואם צריך Stooq), מחשב upside ל-EV, CAGR ל-2029, מרחק ל-Bear/Base/Bull, ימים לזרז הבא, רעננות המחקר, ומתריע כשהמחיר חוצה תרחיש דובי או EV. התראות עולות כ-GitHub Issues.
4. **דשבורד** — אתר סטטי RTL בעברית, מותאם לנייד, מפורסם ל-GitHub Pages.

## ארכיטקטורה

```
data/memos/*.json      ← מקור האמת של מזכר חדש
schema/memo.schema.json
schema/migrations/     ← DDL
data/research.db       ← SQLite גרסאות (committed)
src/research/          ← CLI + חישובים + בניית האתר
.github/workflows/     ← CI, daily, Pages, gitleaks
```

נתוני שוק: `query1.finance.yahoo.com` (בלי מפתח). אין yfinance חובה, אין מפתחות ברוקר.

## הוספת מזכר חדש

1. העתיקו `schema/memo.schema.json` / מזכר קיים ב-`data/memos/`.
2. מלאו טיקר, תאריך מחקר, Investment Edge, 3–5 תרחישים (הסתברות, EPS 2029, מכפיל, מחיר, CAGR), זרזים, טריגרים, אינדיקטורים. **אל תמציאו מספרים.**
3. ולידציה וקליטה:

```bash
python -m pip install -e ".[dev]"
python -m research validate data/memos/TICKER-YYYY-MM-DD.json
python -m research ingest data/memos/TICKER-YYYY-MM-DD.json --page-url "https://..."
python -m research build-dashboard
```

קליטה חוזרת לאותו טיקר+תאריך יוצרת `version+1` ומשאירה את הישן (`is_current=0`).

עדכון ידני של סטטוס זרז/טריגר:

```bash
python -m research list catalysts
python -m research status catalyst 3 occurred --note "Q4 printed"
python -m research list triggers
python -m research status trigger 12 triggered --note "DC&N 700M"
```

## פריסה (GitHub)

| Workflow | תפקיד |
|---|---|
| `ci.yml` | pytest + סריקת סודות (gitleaks + סקריפט מקומי) |
| `daily.yml` | cron כל יום 21:30 UTC + הרצה ידנית: מחירים, מדדים, Issues, commit של ה-DB, ניסיון פריסת Pages |
| `pages.yml` | בניית הדשבורד מה-DB ופריסה ל-Pages (push ל-`main` / ידני) |

הגדרה חד-פעמית אצל בעל הריפו אם Pages עוד לא דולק:

1. Settings → Pages → Build and deployment → **Source = GitHub Actions**
2. (רשות) Actions → Daily market update → **Run workflow** כדי למשוך מחירים חיים ולפתוח Issues

אין צורך ב-Secrets. ה-`GITHUB_TOKEN` מספיק ל-commit, Issues, ו-Pages.

## זרעי המחקר

במסד כבר נקלטו שני המזכרים:

- **TTMI** (15.12.2026) — Hold, No identifiable edge, Alpha 25, EV ~$77
- **CLS** (15.12.2026) — Hold, No identifiable edge (הבא: Mispriced cyclicality), Alpha 35, EV $268

מספרי תרחישים, reverse DCF, זרזים וטריגרים מגיעים מהמזכרים עצמם / קבצי המודל — בלי המצאות.

---

## English

A versioned SQLite research database plus a static RTL dashboard, fully hosted on GitHub with **zero secret keys**. Only Actions' built-in `GITHUB_TOKEN` is used.

**Add a memo:** write JSON that matches `schema/memo.schema.json`, then `python -m research ingest path.json`. Re-ingesting the same ticker+date keeps the old row and bumps `version`.

**Daily job:** pulls Yahoo/Stooq prices (no API key), stores snapshots, computes price vs scenarios/EV, implied CAGR to year-end 2029, catalyst countdown, staleness (>90 days or post-earnings → needs refresh), and opens GitHub Issues for alerts.

**Pages URL:** https://davidorpeli.github.io/stock-research-system/

If the dashboard 404s, the owner must set Pages source to **GitHub Actions** once (Settings → Pages).
