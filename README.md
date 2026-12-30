# FirstRead

FirstRead prepares every submission. Your underwriters make every decision.

Built for Tarnfield Commercial Insurance, a fictional client.

## Status

Working: sign-in by role, the submission queue, the intake, appetite and email agents, new
submissions, broker replies and file uploads, a recommendation with reasons, quote/refer/decline with
authority limits, the audit record, the appetite guide page, and a stand-in policy system reached
over HTTP.

Not built yet: corrections by an assistant.

## Try it in 5 minutes

The sign-in page and the Demo guide page list the steps:

1. As Priya Nolan (assistant), open New submission and choose Delmar Print Works. You get your own copy.
2. Read the recommendation and open a source link.
3. On the Broker tab, approve the draft email, then add this reply:
   "The Akron warehouse at 1200 Summit Road was built in 1988."
4. As Marcus Reed (underwriter), try to quote it, then refer it. As Elena Voss (senior underwriter), decide.
5. As Tom Adeyemi (compliance), open the Record tab.

The password for the live site is shared separately, not in this repository.

## How the intake agent works

1. A model on OpenRouter reads the broker's PDFs, spreadsheet and email, and returns facts in a fixed structure.
   Every fact, location and claim carries a quote from its source.
2. Plain code looks for each quote in the named document and checks that totals, building values,
   years built and claim amounts appear in it.
3. Anything that fails goes back to the model once. What still fails is marked "Check this" on screen.
4. Plain code, not the model, lists missing details, compares totals and picks the authority level.

The check proves that a quote is real and holds the recorded number. It does not prove that the model
understood the words around it, so a person still reviews the file.

The model is set by `OPENROUTER_MODEL`. `python -m scripts.compare_models` runs the samples through
several models and shows accuracy, cost and time. It spends real credit.

The audit record keeps the facts, sources, model, token count, cost and a SHA-256 fingerprint of each document.

## How the appetite agent works

1. The model judges every rule in the guide as met, exception or can't tell, and lists the facts it used.
2. Plain code repeats the rules that are only arithmetic or lookups: states, year built, sprinklers in
   large joisted masonry buildings, and claim counts and sizes. If they disagree, the agent gets one
   more try, then the code's answer is used and marked on screen.
3. A skipped rule, an unknown rule or an invented fact never counts as met.
4. Plain code turns the results into a recommendation: decline if the business or state is not
   accepted, refer for any other exception, hold if something is missing or unclear, otherwise quote.

A person makes every decision. If it differs from the recommendation, the audit record says so.
No quote is possible until the appetite check has run.

## How the email agent works

1. Plain code lists what must be asked: every missing detail and every conflict.
2. The model words the questions, and may add one where a guide rule could not be judged.
3. Plain code checks that every point is asked exactly once with its dollar amounts, and that no
   internal wording such as the guide or a likely decision appears. A draft that fails twice is dropped.
4. An assistant or underwriter edits and approves it. The audit record keeps the text, who approved
   it and whether it was edited.

FirstRead never sends email. Once approved, the text can be copied into the assistant's own email.

## Broker replies and new submissions

An assistant or underwriter can paste the broker's reply, add files, or start a new submission. The
agents then read everything again. A detail from a reply links to the reply, and must be quoted from it.

PDF, .xlsx and .txt files are accepted, up to 5 MB each and 12 documents per submission. Files that
can't be opened are refused before anything is saved. Uploads are kept in the database, and the audit
record notes who added each one and its SHA-256 fingerprint.

Uploaded files are sent to the model, so use made-up information only in the demo.

## How the page stays up to date

The server renders every page. While the agents work, `app/static/app.js` asks for a small status every
1.5 seconds and replaces only the parts that changed, keeping unsent text. Without JavaScript, the
page reloads every 4 seconds instead.

## Run it (Windows PowerShell)

    python -m venv .venv
    .venv\Scripts\python -m pip install -r requirements-dev.txt
    Copy-Item .env.example .env
    .venv\Scripts\python -m uvicorn app.main:app --port 8100

Set `OPENROUTER_API_KEY` in `.env` to use the intake agent. Then open http://127.0.0.1:8100. The local password is `DEMO_PASSWORD` in `.env`.

Tests: `.venv\Scripts\python -m pytest`. They use SQLite;
set `TEST_DATABASE_URL` to a throwaway Postgres database to run them there (its tables are dropped).

## From the client

- Underwriters quote up to $10M total insured value, senior underwriters up to $50M, the CUO above that.
- Any exception to the appetite guide is referred, whatever its size.
- The policy system has an API that can create and read records.
- Audit asks what information we had and why we decided.

## Assumptions

- Declining needs no value limit: any underwriter can decline, unless the file was referred above them.
- An appetite exception, or a file that can't be shown to fit the guide, needs at least a senior underwriter to quote.
- Business in an industry or state the guide does not accept is recommended for decline. An underwriter can still refer it.
- A referral goes one level up, or higher if the insured value needs it.
- A policy record is created when a file is quoted or declined.
- Of the three working days to a first response: 8 hours inbox, 1 hour keying and checks,
  7 hours waiting on the broker, 8 hours underwriter queue. To be tested in a pilot.
- If the application and the schedule disagree on insured value, the higher figure sets the authority level.
- The appetite guide in `app/guide.json` is a short demo version of the client's 22-page PDF.
- Average premium is $50,000, tested at $25,000 and $75,000.
- Sample submissions are made up. Delmar Print Works follows the client brief.
