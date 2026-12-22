# Automated tests

The [Tests workflow](../.github/workflows/tests.yml) runs on pushes to `main`, pull requests and manual runs from **Actions → Tests**. A newer run on the same ref and event cancels an older one. The workflow has read-only repository access and contains no deployment steps. Deployment Manager remains a separate manual operation.

## What the two jobs cover

- **Django and JavaScript** runs the Node rendering tests, validates dependencies, checks Django configuration and migration history, migrates an empty SQLite database and runs the Django suite. The WSGI startup test launches a separate process that needs the database schema. Django creates its own test database for the other tests.
- **Chromium** runs mobile reading and sharing, keyboard accessibility, search navigation and editorial review against local fixtures. Playwright and its browser are installed only for this job.

The runner uses Python 3.12, matching the Docker image. Storage settings get placeholder values. The tests need no saved wiki database, private analytics exports, cloud credentials or running search service. The workflow does not run a public site check or connect to the production server.

## When a check fails

Open the failed job and expand its first failing step. Run the corresponding command in the workflow from the repository root. For a clean database test, use a disposable checkout with the workflow's placeholder environment. The migration command in CI targets the runner's temporary database. Avoid running that step against a working archive to reproduce a test.

If a migration check fails, inspect the model differences with `python manage.py makemigrations --dry-run --verbosity 3`. If a browser check fails, use the workflow's Playwright version and run the single failing script. An existing local Chromium can be selected with `CHROMIUM_EXECUTABLE`.
