# jobhunt

Collects remote developer jobs (PHP, full-stack TypeScript, Go) from more than twenty open sources, has Claude judge each posting against your CV and your filters, and puts the suitable ones on one HTML page. Applying is up to you.

## Setup

You need Linux, Python 3.11 or newer and a signed-in [Claude Code](https://claude.com/claude-code) (the `claude` command): it judges the postings. There are no other packages to install. The commands below assume that the project is in `~/jobhunt`.

```
git clone https://github.com/ekoz2636/jobhunt ~/jobhunt
cd ~/jobhunt
cp config.example.toml config.toml
cp filters.example.toml filters.toml
```

- `config.toml`: put the path to your CV (a .docx file) into `cv_path`. The rest is technical: job boards, model, batch sizes.
- `filters.toml`: what counts as a suitable job. No code needs to change.

Git ignores both files, the database (`var/`) and the results (`out/`), so your data stays on your computer. The model gets the text of the postings, your criteria and your CV without its first paragraph (the name) and without lines that hold an email or a LinkedIn address. Check the CV for other personal details, such as a phone number.

## Filters

Everything below is in `filters.toml`; `filters.example.toml` explains each setting in a comment.

| Setting | What it does |
|---|---|
| `[stacks]` | Which roles to look for: `php`, `typescript_fullstack`, `go`. A stack that is off is neither searched for nor accepted |
| `go_experience` in `[stacks]` | What a Go role may ask for: `learn`, `basic`, `unclear`, `required`. Add `required` if you have commercial Go experience |
| `languages` in `[postings]` | Languages of the postings: `english`, `russian` or both |
| `remote_only` in `[postings]` | `false` lets hybrid and office jobs pass, with a note. Most boards are still asked for remote jobs only |
| `[reject]` | Switches for junior roles, CMS and shop platforms, Russian employers, and anything tied to Ukraine |
| `salary_min_usd_month`, `employment` | The lowest salary and the kinds of employment |
| `allowed_countries` | Countries you can be hired in as a resident; an empty list means any |
| `min_fit`, `europe_penalty` | The lowest score of a suitable job, and the points a job open to Europe only loses |
| `max_age_days` | Older postings are not read |
| `candidate_notes` | Facts about you that the CV does not tell |
| `summary_language` | The language of the summaries on the page |
| `drop_rules` | Extra rules that work before the model, see [Rules on trial](#rules-on-trial) |

A misspelled name or value stops the run with a message that names it. New filters apply to postings that have not been judged yet; earlier verdicts stay.

Other stacks (Python, Java and so on) are not supported by the settings: the search words and the prompt are tuned for these three.

## Running

```
cd ~/jobhunt
python3 -m jobhunt run
```

This prints a summary by source and the totals. Options: `--no-notify` for no desktop notification, `--max-batches N` to limit the requests to the model in this run, `--config PATH` and `--filters PATH` for other settings files.

Rebuild the page from the database without downloading anything:

```
python3 -m jobhunt export
```

## The page

The result is `out/vacancies.html`. It shows the latest batch: accepted postings that were never shown before, best score first, and below them a folded list of what was rejected since the previous batch, with reasons. Each posting is shown once. A batch stays on the page until a newer one replaces it, and every batch is also kept in `out/archive/`.

## How a posting is judged

1. **Local filter** (`jobhunt/prefilter.py`). Drops postings that name none of your stacks (tags do not count), are too old, are in another language, or hit a `[reject]` switch by the title or the location. Most postings end here, at no cost.
2. **Model** (`jobhunt/assess.py`). Reads the rest and returns facts: stack, salary, employment, remote or not, where one may be hired from, and a score against the CV.
3. **Rules** (`jobhunt/rules.py`). Code, not the model, makes the decision from those facts and your filters.

Details worth knowing:

- If a posting names PHP and another stack, it counts as PHP.
- TypeScript full-stack means both the frontend and a Node.js backend. Frontend-only and backend-only roles do not count, nor does a backend in another language.
- A country in a board's location label is only a hint, because it is often the country of the office. The text of the posting decides. If the text says nothing about location, the posting passes with the note "location unclear".
- A restriction to a time zone is not a restriction on where you live.
- A posting without a salary passes with a note.

## Sources

`himalayas`, `hn`, `larajobs`, `jobicy`, `workingnomads`, `wwr`, `jobspresso`, `remoteok`, `remotive`, `workable`, `remotefirstjobs`, `getonbrd`, `jobgether`, `telegram`, `djinni`, `habr`, `getmatch`, `landingjobs`, `arbeitnow`, `wpjobs`, `hnjobs`, `ats`. Remove a name from `sources` in `config.toml` to skip it.

- `telegram` reads the public channels listed in `telegram_channels` through `t.me/s/<channel>`.
- `ats` takes companies from the postings found so far and looks for their own hiring pages on Breezy, Greenhouse, Lever, Ashby and Recruitee. It uses companies of the first stack that is on, in the order PHP, TypeScript, Go. It tries up to 40 new companies per run; a company that was not found is tried again after 30 days.
- `larajobs` skips postings labelled On-site or Hybrid.

## Good to know

- PHP postings are judged first, then the newest. What does not fit into `max_batches_per_run` waits for the next run. The first days have a long queue, since the boards return a whole month at once.
- Up to eight sources are downloaded at the same time, with at most one request per second to each site.
- A source that does not answer does not stop the run; it is marked in the summary and at the top of the page.
- If the model stops answering, the postings stay in the queue. A batch that fails while the model works is tried in up to three runs.
- Two runs never overlap: the second one says so and exits.

## Rules on trial

Three rules could drop postings before the model and save tokens: `other_backend` (full-stack with another backend language and no sign of Node.js), `go_required` (Go with firm experience required) and `office_label` (hybrid or on-site in the title or the location label). They are off by default. This report compares them with the model's verdicts:

```
python3 -m jobhunt rules
```

Once it says "may be enabled", add the name to `drop_rules` in `filters.toml`.

## Daily timer

A systemd user timer runs the search every day at 10:00. A missed run is not made up for. The timer skips a run on battery power or on a connection that NetworkManager marks as metered; a manual run checks neither.

If the project is not in `~/jobhunt`, correct the paths here and `WorkingDirectory` in `jobhunt.service`.

```
cp ~/jobhunt/systemd/jobhunt.service.example ~/jobhunt/systemd/jobhunt.service
mkdir -p ~/.config/systemd/user
ln -s ~/jobhunt/systemd/jobhunt.service ~/.config/systemd/user/
ln -s ~/jobhunt/systemd/jobhunt.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now jobhunt.timer
```

Log: `journalctl --user -u jobhunt.service`. Switch off: `systemctl --user disable --now jobhunt.timer`.

## Tests

```
python3 -m unittest discover -s tests
```

## License

[MIT](LICENSE)
