# ragidx-cli

Keyword index over a local notes directory. Builds a SQLite term index, then answers top-k lookups with a tf-idf score. Stdlib only, no server, no embeddings.

## Quick start

```sh
python -m src.ragidx build notes/ --db idx.db
python -m src.ragidx search "webhook retry" --db idx.db --top 3
```

Sample run against a tree of markdown and text notes:

```text
$ python -m src.ragidx build notes/ --db idx.db
indexed 12 documents into idx.db (418 terms)

$ python -m src.ragidx search "webhook signature" --db idx.db
1. notes/webhooks.md  3.2174  Webhook retries
2. notes/signing.txt  1.4409  Payload signing notes
```

## Commands

| Command | Arguments | What it does |
| --- | --- | --- |
| `build` | `ROOT [--db PATH]` | Walk `ROOT`, tokenize each note, replace the stored index |
| `search` | `QUERY [--db PATH] [--top N] [--json]` | Score documents for the query terms, print the top N |
| `stats` | `[--db PATH]` | Print document and distinct-term counts as JSON |

## Options

| Flag | Default | Notes |
| --- | --- | --- |
| `--db` | `idx.db` | SQLite file; missing parent directories are created |
| `--top` | `5` | Result count, must be 1 or greater |
| `--json` | off | Emit results as a JSON array instead of text lines |

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Command succeeded |
| `1` | Search returned no matches |
| `2` | Bad arguments |

## Scoring notes

Tokens are lowercased, stopwords and single characters are dropped. Each hit scores `(1 + log(tf)) * idf` summed over the query terms, so a repeated term in a short note beats one mention in a long note. Ties break on path.

Only `.md`, `.markdown`, `.txt`, `.rst` and `.json` files are indexed; everything else is skipped. `build` clears the old rows first, so re-running is safe and cheap.

## Tests

```sh
python -m unittest discover -s tests -t .
```
