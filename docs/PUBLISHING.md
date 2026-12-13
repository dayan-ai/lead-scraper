# Publishing to PyPI (maintainers)

Nothing has been published to PyPI yet; the name `lead-scraper` was unclaimed on 2026-12-13. Publishing uses PyPI
Trusted Publishing from the manual workflow [`.github/workflows/publish.yml`](../.github/workflows/publish.yml),
so no API token is ever created or stored.

## What gets published

The workflow checks out a release tag, builds the wheel and source distribution, runs `twine check --strict`, and
uploads both. Publish the tag that matches the GitHub Release: **`v0.3.0`** (Pakistan snapshot search; it does not
contain the live search on `main`). A version on PyPI is permanent: files cannot be replaced once uploaded, so
publish only a tag you have checked.

## One-time setup

1. Create an account at <https://pypi.org/account/register/> and turn on two-factor authentication (PyPI requires
   it for uploads).
2. On PyPI, open **Your account → Publishing → Add a new pending publisher → GitHub** and enter exactly:

   | Field | Value |
   |---|---|
   | PyPI project name | `lead-scraper` |
   | Owner | `dayan-ai` |
   | Repository name | `lead-scraper` |
   | Workflow name | `publish.yml` |
   | Environment name | `pypi` |

3. On GitHub, open **Settings → Environments → New environment**, name it `pypi`. Recommended: under
   *Deployment protection rules* add yourself as a required reviewer, and under *Deployment branches and tags*
   allow only `main` (the workflow is started from `main` and checks out the tag you enter).

## Publish

1. GitHub → **Actions → Publish to PyPI → Run workflow**, keep *Use workflow from* `main`, enter tag `v0.3.0`,
   and run it. Approve the `pypi` deployment if you added yourself as a reviewer.
2. Check <https://pypi.org/project/lead-scraper/>, then test in a clean environment:

   ```bash
   python -m venv pypi-check && . pypi-check/bin/activate     # Windows: pypi-check\Scripts\activate
   pip install lead-scraper==0.3.0
   lead-scraper run --city Lahore --category amenity=restaurant --out lahore.csv
   ```

## Notes

- CI builds the files from the tag, so their SHA-256 checksums can differ from the files attached to the GitHub
  Release; both are built from the same commit.
- The v0.3.0 README uses relative image and document links, which PyPI cannot resolve: the project page will
  show the text without screenshots. A later release can switch those links to absolute URLs.
- Branch protection on `main` does not affect this workflow; it runs only when started by hand.
