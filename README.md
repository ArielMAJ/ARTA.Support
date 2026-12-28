# ARTA.Support

Support tickets for any ARTA project, kept in sync with Jira. People open and follow them inside of the app that they use, and the team answers in Jira.

Only the server of a project (its BFF) calls it, each project with its own key, and never a browser. Who can open a ticket, the texts and the screens stay in the project.

How the parts fit together: [docs/architecture.md](docs/architecture.md).

## In Jira

Each ticket is an item of the board of the project (`board`), with the id of the project as its label.

| There | In the app |
| --- | --- |
| A column of the kind "to do" | `open` |
| A column of the kind "in progress" | `working` |
| A column of the kind "done" | `solved` |
| A comment that begins with `/cliente` | An answer that the person reads, without that word |
| Any other comment | Nothing. It never leaves Jira |

An answer that is corrected or deleted in Jira changes in the app too. The names of the columns don't matter, only their kind.

## Requests

All but the last need the header `API-KEY`. `owner` and `person` are ids of the project, such as a company and an account, and nobody sees the tickets of another pair.

| Request | What it does |
| --- | --- |
| `POST /files` | Photos and audios, before the ticket that uses them: a form with `owner`, `person` and `files`. At most 4 files and 4 MB. Unused ones are deleted after two days |
| `PUT /tickets/{id}` | Opens one. The project chooses the id, so repeating it is safe |
| `GET /tickets?owner=&person=` | The ones of a person, with `has_news` and `is_closed` |
| `GET /tickets/{id}?owner=&person=` | One, with its messages. After it there are no news |
| `PUT /tickets/{id}/messages/{id}` | Another message of the person: `{"owner", "person", "text", "files"}` |
| `POST /tickets/{id}/reopen` | It wasn't solved. Moves it back in Jira. Not after it is closed |
| `POST /tickets/{id}/close` | The person says that it works. It is also closed 7 days after it was solved. Then it takes no more messages (`409 TICKET_CLOSED`), unless the team moves it back in Jira |
| `GET /health`, `GET /ready` | It is running, and what it needs works |

```json
{
  "owner": "5f0c",
  "person": "7",
  "title": "The photos aren't saved",
  "text": "It keeps loading.",
  "name": "Ana Souza",
  "email": "ana@example.com",
  "files": ["the id of a file"],
  "rows": [["Browser", "Chrome on iPhone"], ["Version", "1.4.0"]],
  "logs": [{ "title": "Requests", "text": "POST /services 500 812ms" }]
}
```

`rows` and `logs` are what helps to find the problem. The project has to tell people that it sends them.

## When something doesn't answer

A ticket is saved here first. What couldn't go to Jira or to the email goes the next time that someone looks at it, and what already went isn't repeated. Without Jira the app shows the last thing that was known.

## What it keeps

The title, the messages and the state. The name, the email, `rows`, `logs` and the files are deleted when Jira has them. Nothing of it goes to the log.

## Run

```sh
make up       # with Docker, in http://localhost:3011
make install run
make test-database check
make key      # a key for a project, and the hash that goes in PROJECTS
```

The settings are in [.env.example](.env.example). On a server, `JIRA_API_TOKEN` and the `NOTIFICATIONS_*` keys are secrets. A Jira token lasts at most one year.

## Release

Branches go to `dev`. A `release/x.y.z` from it goes to `main`, which is production, and its tag is published by a workflow. The version is in `pyproject.toml` and `src/config/env.py`.
