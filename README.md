# FirstRead

FirstRead prepares every submission. Your underwriters make every decision.

Built for Tarnfield Commercial Insurance, a fictional client.

## Status

Working: sign-in by role, the submission queue, quote/refer/decline with authority limits,
the audit record, and a stand-in policy system reached over HTTP.

Not built yet: the agents (intake, checking, appetite), document upload and the appetite guide.
Until the appetite check exists, the app does not allow a quote.

## Run it (Windows PowerShell)

    python -m venv .venv
    .venv\Scripts\python -m pip install -r requirements-dev.txt
    Copy-Item .env.example .env
    .venv\Scripts\python -m uvicorn app.main:app --port 8100

Open http://127.0.0.1:8100. The local password is `DEMO_PASSWORD` in `.env`.

Tests: `.venv\Scripts\python -m pytest`. They use SQLite;
set `TEST_DATABASE_URL` to a throwaway Postgres database to run them there (its tables are dropped).

## From the client

- Underwriters quote up to $10M total insured value, senior underwriters up to $50M, the CUO above that.
- Any exception to the appetite guide is referred, whatever its size.
- The policy system has an API that can create and read records.
- Audit asks what information we had and why we decided.

## Assumptions

- Declining needs no value limit: any underwriter can decline, unless the file was referred above them.
- An appetite exception goes to at least a senior underwriter.
- A referral goes one level up, or higher if the insured value needs it.
- A policy record is created when a file is quoted or declined.
- Of the three working days to a first response: 8 hours inbox, 1 hour keying and checks,
  7 hours waiting on the broker, 8 hours underwriter queue. To be tested in a pilot.
- Average premium is $50,000, tested at $25,000 and $75,000.
- Sample submissions are made up. Delmar Print Works follows the client brief.
