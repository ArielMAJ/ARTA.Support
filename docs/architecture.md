# Architecture

## Context

```mermaid
flowchart LR
    person((Person)) --> app["App of a project"]
    app --> bff["API of the project<br/><i>its BFF</i>"]
    bff -->|"its own key"| support["ARTA.Support"]
    support -->|"items and comments"| jira["Jira"]
    support -->|"a new ticket or message"| notifications["ARTA.Notifications"]
    team((Team)) --> jira
    notifications -->|email| team
```

No browser and no other service calls it. Jira doesn't either: the news are asked for when a person looks.

## Parts

```mermaid
flowchart TB
    entry["entrypoints/tickets<br/><i>the key, and whose it is</i>"] --> tickets["services/tickets<br/><i>what happens, and what is still missing in Jira</i>"]
    entry --> files["services/files<br/><i>photos and audios</i>"]
    tickets --> files
    tickets --> jira["services/jira<br/><i>what is said to Jira</i>"]
    tickets --> mail["services/mail"]
    tickets --> db[("Postgres")]
    files --> db
```

## Opening one

```mermaid
sequenceDiagram
    participant B as BFF
    participant S as ARTA.Support
    participant D as Postgres
    participant J as Jira
    participant N as ARTA.Notifications
    B->>S: PUT /tickets/{id}
    S->>D: the ticket and its first message
    S->>J: creates the item, and then its files
    S->>D: the key of the item, and deletes the files
    S->>N: tells the team
    S->>D: deletes the name, the email and the logs
    S-->>B: the ticket
    Note over S,N: What fails is only written in the log, and goes the next time
```

## News

```mermaid
sequenceDiagram
    participant B as BFF
    participant S as ARTA.Support
    participant J as Jira
    B->>S: GET /tickets
    opt more than 20 seconds after the last time
        S->>J: the state of all of them, in one request
        S->>J: the comments of the ones that changed
    end
    S-->>B: has_news, solved, and the last answer
```

Only a comment that begins with `/cliente`, and that everyone can see in Jira, becomes a message.

## Data

```mermaid
erDiagram
    TICKET ||--o{ MESSAGE : has
    MESSAGE ||--o{ FILE : "until Jira has it"
    TICKET {
        uuid id
        string project
        string owner
        string person
        string status
        json details "until Jira has it"
        string jira_key
    }
    MESSAGE {
        uuid id
        string author
        bool in_jira
        bool emailed
        string comment_id
    }
```

## To production

Pull requests run the tests, CodeQL and the security checks. `main` is deployed on Vercel in São Paulo, with a Neon database there too. Each new instance updates the database before its first request.
