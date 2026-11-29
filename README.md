# gh-license-check

A [GitHub CLI](https://cli.github.com) extension that checks packages against a
repository's license policy, using the Dependency Graph
[package-checks API](docs/api-contract.md).

It's built for AI coding agents and developers who want a quick pre-flight check
("before I add this dependency, is its license allowed here?") without opening a
pull request.

## Install

```sh
gh extension install ahpook/gh-license-check
```

Requires `python3` on your `PATH`. PURL-only checks use the standard library.
SBOM input additionally requires Python 3.9+ and lib4sbom (see below).

## Usage

Run it inside a clone of the repository whose policy you want to check against,
or name the repository with `--repo`:

```sh
gh license-check --repo OWNER/REPO \
  pkg:npm/postgres@3.4.9-kumiko.1 \
  pkg:npm/@cosmicdrift/kumiko-types@0.351.0
```

```
✓ ALLOWED pkg:npm/postgres@3.4.9-kumiko.1
            license: Unlicense   reason: allowed_package
✗ DENIED  pkg:npm/@cosmicdrift/kumiko-types@0.351.0
            license: BUSL-1.1   reason: denied_license
```

Add `--json` for the raw API response, which is what an agent or script should
parse.

Each PURL needs an exact version. A PURL without a version (or a string that
isn't a PURL) comes back `unknown`.

The API accepts at most 40 PURLs per request, so larger inputs are split into
batches of 40. JSON output combines all batches into a single `{"purls": {...}}`
map, and a failed batch exits with code `2` without printing partial results.

### SBOM input

Install the optional parser into the Python environment used by the extension.
For example, with Python 3.9+ available as `python3`:

```sh
python3 -m venv ~/.local/share/gh-license-check-venv
source ~/.local/share/gh-license-check-venv/bin/activate
python3 -m pip install -r ~/.local/share/gh/extensions/gh-license-check/requirements-sbom.txt
gh license-check --repo OWNER/REPO --sbom sbom.spdx.json --json
```

Keep this environment activated when checking SBOMs (the extension uses
`python3` from your `PATH`). Adjust the extension path if you set `XDG_DATA_HOME`.
For a source checkout, install with `python3 -m pip install -r requirements-sbom.txt`.

`--sbom FILE` uses lib4sbom to detect SPDX or CycloneDX from the file contents.
SPDX JSON, YAML and tag-value, and CycloneDX JSON and XML are supported.
PURLs come from SPDX package external references or CycloneDX components,
including nested components. No coordinates are inferred from names or versions,
and licenses declared in the SBOM are not used to override the policy service.

You can combine `--sbom` with positional PURLs. Duplicate PURLs are checked once,
in first-seen order.

Packages without a PURL are skipped with a warning on stderr, so a passing check
only covers the extracted PURLs, not the whole SBOM. Empty documents, documents
with no package PURLs, unreadable files and parsing failures exit with code `2`.

### Options

| Flag | Description |
| ---- | ----------- |
| `-R`, `--repo OWNER/REPO` | Repository whose policy applies. Defaults to the repository in the current directory. |
| `--json` | Emit the raw API response body. |
| `--fail-on LIST` | Statuses that cause a non-zero exit. Default `denied,unknown`. Use `denied` to ignore unknowns. |
| `--hostname HOST` | GitHub host to call (for example a GHES or ghe.com host). |
| `--mock` | Evaluate against local fixtures instead of calling the API (offline use and testing). |
| `--fixtures DIR` | Fixtures directory for `--mock`. |
| `--sbom FILE` | Extract and check PURLs from an SPDX or CycloneDX file (requires lib4sbom). |

### Exit codes

- `0`: no package hit the `--fail-on` set.
- `1`: at least one package did (denied, or unknown by default).
- `2`: usage or API error, such as a 404 when license compliance isn't
  enabled for the repository or you can't read its policy.

`unknown` is treated as a failure by default, since a package that couldn't be
evaluated hasn't been shown to satisfy policy.

## How it works

The API resolves each PURL in two stages: package to license (Dependency Graph
data), then license to a policy decision. A package with no license data is
denied with a `null` license. See [docs/api-contract.md](docs/api-contract.md)
for the observed contract, including where it differs from the original spec.

```
gh license-check  ->  license_check.cli  ->  Transport
                                              ├─ GhApiTransport (`gh api`, default)
                                              └─ MockTransport  (fixtures, --mock)
```

The mock mirrors the same two stages with two fixture files. See
[fixtures/README.md](fixtures/README.md).

## Agent skill

[`skills/gh-license-check/SKILL.md`](skills/gh-license-check/SKILL.md) teaches a coding agent (Copilot CLI and other tools that read `SKILL.md`) to run this check before it adds, installs, or recommends a dependency, and how to act on each result.

Install the extension first, then make the skill visible to your agent. For all your projects, link it into your personal skills directory:

```sh
gh extension install ahpook/gh-license-check
mkdir -p ~/.copilot/skills
ln -s ~/.local/share/gh/extensions/gh-license-check/skills/gh-license-check ~/.copilot/skills/gh-license-check
```

(`gh` installs extensions under `${XDG_DATA_HOME:-~/.local/share}/gh/extensions/`. Linking means `gh extension upgrade` also updates the skill.)

For a single repository, copy the folder into that repo as `.github/skills/gh-license-check/`. In Copilot CLI, run `/skills reload` and confirm it appears in `/skills list`.

## Development

```sh
python3 -m unittest discover -s tests                 # offline tests
python3 -m license_check --mock pkg:npm/lodash@4.17.21  # run without gh or network
```

Install `requirements-sbom.txt` in a Python 3.9+ virtual environment to run the
real SBOM parsing tests; otherwise those tests are skipped.

The offline suite covers PURL parsing, the mock, the `gh api` transport (with a
fake `gh`), and the CLI against a response recorded from the live API.

Tests against the live API are opt-in, because results depend on a
repository's policy and on your access to it. Point them at a repository whose
policy you can read:

```sh
GH_LICENSE_CHECK_LIVE_REPO=OWNER/REPO python3 -m unittest tests.test_live -v
```

By default these only assert behavior that holds under any policy. To also pin
verdicts for your repository, set `GH_LICENSE_CHECK_LIVE_EXPECT` to a JSON map
of PURL to status, for example
`'{"pkg:npm/lodash@4.17.21": "allowed"}'`. See `tests/test_live.py`.

## Roadmap

1. Single/few PURLs against policy (done).
2. Agent skill for in-loop license gating (done, see above).
3. SBOM input (done): extract SPDX/CycloneDX PURLs with optional lib4sbom and
   check them in batches.

See [docs/project-brief.md](docs/project-brief.md) for the full brief.
