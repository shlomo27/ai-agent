# The marketing assistant of ilmariai.com

The chat on the Create Post tab of the Smart Marketing Hub. It writes posts,
publishes them on the customer's own accounts after they approve, schedules
them, and shows how they did.

## How it works

- Only the site can use this service. Every request is signed, and the
  signature is checked with the public key at `https://ilmariai.com/api/agent-key`
  (`api/auth.py`). `/` and `/uploads/*` are the only open addresses.
- Nothing about customers is kept here. The site sends what is needed with each
  request - the connected accounts, the business, the conversation, the waiting
  posts - and stores what comes back in its own database (`workspace.py`).
- Scheduled posts are kept by the site, which calls `/api/publish` when the
  time of each one comes.

| Address | What it does |
| --- | --- |
| `POST /api/chat` | one message, one answer, and what changed |
| `POST /api/publish` | publish one scheduled post now |
| `GET /api/usage/{session_id}` | how many messages were used |

## Where things are

| File | |
| --- | --- |
| `agent.py` | the conversation with the model |
| `prompts.py` | what the assistant is told |
| `tools/` | what it can do: publish, schedule, pictures, numbers, profile |
| `platforms/` | Facebook, X, LinkedIn, YouTube, Reddit |
| `plans.py`, `limits.py` | what each plan includes, messages per hour and day |

`integration/` is an old copy of files that now live in the site's own
repository. It is not used.

## Running it

```bash
pip install -r requirements.txt
cp .env.example .env      # fill in ANTHROPIC_API_KEY
python main.py            # talk to it in the terminal
python main.py serve      # the service itself, on port 8000
python -m unittest        # the tests
```

A push to `main` deploys it on Railway.
