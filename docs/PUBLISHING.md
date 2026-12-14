# Publishing to PyPI (maintainers)

**Status:** v0.3.0 is on PyPI at <https://pypi.org/project/lead-scraper/> (`pip install lead-scraper`). It was
published on 2026-12-14 by the manual workflow [`.github/workflows/publish.yml`](../.github/workflows/publish.yml)
through PyPI Trusted Publishing, so no API token was created or stored.

## What gets published

The workflow checks out the release tag you enter, builds the wheel and source distribution, runs
`twine check --strict`, and uploads both. A version on PyPI is permanent: its files cannot be replaced, so a fix
needs a new version number. Publish only a tag you have checked.

## One-time setup (done for v0.3.0)

Kept for reference; nothing here needs repeating for later releases.

1. A PyPI account with two-factor authentication (PyPI requires it for uploads).
2. A trusted publisher on PyPI (**Your account → Publishing**) for GitHub, with exactly:

   | Field | Value |
   |---|---|
   | PyPI project name | `lead-scraper` |
   | Owner | `dayan-ai` |
   | Repository name | `lead-scraper` |
   | Workflow name | `publish.yml` |
   | Environment name | `pypi` |

3. A GitHub environment named `pypi` (**Settings → Environments**). Recommended: a required reviewer under
   *Deployment protection rules*, and only `main` under *Deployment branches and tags* (the workflow is started
   from `main` and checks out the tag you enter).

## Publishing a later release

1. On a branch, set the new version in `pyproject.toml` and `lead_scraper/__init__.py`, and move the CHANGELOG's
   *Unreleased* entries under it.
2. In the same pull request, update the README's release-specific text (search it for the previous version, e.g.
   `grep -n "0\.3\.0" README.md`):
   the version in the **Install** line; the release column of *What is available where* (heading, link, and which
   features the release now includes); the PyPI version and release link at the end of *Run from a clone*; and
   any `not in vX.Y.Z` comments in *CLI examples*. Dated verification notes, such as the live acceptance results,
   stay as they are. Merge the pull request (`main` is protected).
3. Tag the merge commit (`git tag -a vX.Y.Z -m "Lead Scraper X.Y.Z"`), push the tag, and create the GitHub Release.
4. GitHub → **Actions → Publish to PyPI → Run workflow**, keep *Use workflow from* `main`, enter the tag, and run it.
   Approve the `pypi` deployment if it requires a reviewer.
5. Check <https://pypi.org/project/lead-scraper/>, then test in a clean environment:

   ```bash
   python -m venv pypi-check && . pypi-check/bin/activate     # Windows: pypi-check\Scripts\activate
   pip install lead-scraper==X.Y.Z
   lead-scraper run --city Lahore --category amenity=restaurant --out lahore.csv
   ```

## Notes

- PyPI's 0.3.0 files were built by CI from tag `v0.3.0`, so their SHA-256 checksums differ from the files attached
  to the GitHub Release, which were built separately from the same source tree. PyPI lists its own checksums under
  *Download files*.
- The 0.3.0 README on PyPI uses relative image links, so its project page shows the text without the screenshots.
  A later release can switch those links to absolute URLs.
- Branch protection on `main` does not affect this workflow; it runs only when started by hand.
