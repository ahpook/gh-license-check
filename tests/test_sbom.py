"""Real SBOM parsing and batched CLI checks (optional dependency required)."""

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from license_check import cli
from license_check.sbom import extract_purls
from license_check.transports import ApiError

HAS_LIB4SBOM = importlib.util.find_spec("lib4sbom") is not None
LODASH = "pkg:npm/lodash@4.17.21"
REQUESTS = "pkg:pypi/requests@2.31.0"


def spdx(purls):
    return {
        "spdxVersion": "SPDX-2.3",
        "dataLicense": "CC0-1.0",
        "SPDXID": "SPDXRef-DOCUMENT",
        "name": "test",
        "documentNamespace": "https://example.com/sbom/test",
        "creationInfo": {
            "creators": ["Tool: gh-license-check-tests"],
            "created": "2026-01-01T00:00:00Z",
        },
        "packages": [
            {
                "name": f"package-{i}",
                "SPDXID": f"SPDXRef-Package-{i}",
                "downloadLocation": "NOASSERTION",
                "externalRefs": [
                    {
                        "referenceCategory": "PACKAGE-MANAGER",
                        "referenceType": "purl",
                        "referenceLocator": purl,
                    }
                ] if purl is not None else [],
            }
            for i, purl in enumerate(purls)
        ],
    }


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


@unittest.skipUnless(HAS_LIB4SBOM, "install requirements-sbom.txt for SBOM tests")
class SbomTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "input.sbom"

    def write(self, content):
        self.path.write_text(
            json.dumps(content) if isinstance(content, dict) else content,
            encoding="utf-8",
        )
        return self.path

    def test_spdx_json_extracts_only_purl_references_and_deduplicates(self):
        qualified = "pkg:npm/%40babel/core@7.0.0?arch=x86_64#src"
        document = spdx([LODASH, qualified, LODASH])
        document["packages"][0]["externalRefs"].append({
            "referenceCategory": "SECURITY",
            "referenceType": "cpe23Type",
            "referenceLocator": "cpe:2.3:a:example:lodash",
        })
        self.assertEqual(extract_purls(self.write(document)), [LODASH, qualified])

    def test_spdx_tag_value(self):
        self.write(
            "SPDXVersion: SPDX-2.3\n"
            "DataLicense: CC0-1.0\n"
            "SPDXID: SPDXRef-DOCUMENT\n"
            "DocumentName: test\n"
            "DocumentNamespace: https://example.com/test\n"
            "Creator: Tool: tests\n"
            "Created: 2026-01-01T00:00:00Z\n"
            "PackageName: lodash\n"
            "SPDXID: SPDXRef-lodash\n"
            "PackageVersion: 4.17.21\n"
            "PackageDownloadLocation: NOASSERTION\n"
            f"ExternalRef: PACKAGE-MANAGER purl {LODASH}\n"
        )
        self.assertEqual(extract_purls(self.path), [LODASH])

    def test_spdx_yaml(self):
        self.write(
            "spdxVersion: SPDX-2.3\n"
            "dataLicense: CC0-1.0\n"
            "SPDXID: SPDXRef-DOCUMENT\n"
            "name: test\n"
            "documentNamespace: https://example.com/test\n"
            "creationInfo:\n"
            "  creators: ['Tool: tests']\n"
            "  created: '2026-01-01T00:00:00Z'\n"
            "packages:\n"
            "  - name: lodash\n"
            "    SPDXID: SPDXRef-lodash\n"
            "    externalRefs:\n"
            "      - referenceCategory: PACKAGE-MANAGER\n"
            "        referenceType: purl\n"
            f"        referenceLocator: {LODASH}\n"
        )
        self.assertEqual(extract_purls(self.path), [LODASH])

    def test_cyclonedx_json_includes_nested_components(self):
        self.write({
            "bomFormat": "CycloneDX",
            "specVersion": "1.5",
            "version": 1,
            "components": [{
                "type": "library", "name": "lodash", "purl": LODASH,
                "components": [{
                    "type": "library", "name": "requests", "purl": REQUESTS,
                }],
            }],
        })
        self.assertEqual(set(extract_purls(self.path)), {LODASH, REQUESTS})

    def test_cyclonedx_xml(self):
        self.write(
            '<bom xmlns="http://cyclonedx.org/schema/bom/1.5" version="1">'
            '<components><component type="library"><name>lodash</name>'
            f'<purl>{LODASH}</purl></component></components></bom>'
        )
        self.assertEqual(extract_purls(self.path), [LODASH])

    def test_missing_purls_warn_without_inventing_coordinates(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(extract_purls(self.write(spdx([LODASH, None]))), [LODASH])
        self.assertIn("1 SBOM package(s) have no PURL", err.getvalue())

    def test_bad_or_empty_input_fails_before_api_call(self):
        for content in ["", "{invalid", "not an SBOM", spdx([]), spdx([None]),
                        spdx(["not-a-purl"]), spdx([""])]:
            with self.subTest(content=content), mock.patch.object(cli.GhApiTransport, "check") as check:
                self.write(content)
                code, out, err = run_cli(["--repo", "octo/repo", "--sbom", str(self.path)])
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("error:", err)
                check.assert_not_called()

    def test_cli_combines_explicit_purls_with_sbom_and_keeps_json_clean(self):
        self.write(spdx([LODASH, REQUESTS]))
        code, out, err = run_cli(["--mock", "--json", "--sbom", str(self.path), LODASH])
        self.assertEqual(code, 1)
        self.assertEqual(list(json.loads(out)["purls"]), [LODASH, REQUESTS])
        self.assertIn("--mock", err)

    def test_versionless_purl_reaches_existing_unknown_check(self):
        self.write(spdx(["pkg:npm/lodash"]))
        code, out, _ = run_cli(["--mock", "--json", "--sbom", str(self.path)])
        self.assertEqual(code, 1)
        self.assertEqual(
            [result["status"] for result in json.loads(out)["purls"].values()],
            ["unknown"],
        )

    def test_extension_launcher_uses_active_python_environment(self):
        self.write(spdx([LODASH]))
        root = Path(__file__).resolve().parent.parent
        env = dict(os.environ, PATH=f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}")
        proc = subprocess.run(
            [str(root / "gh-license-check"), "--mock", "--json", "--sbom", str(self.path)],
            capture_output=True, text=True, env=env, cwd=self.temp.name,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["purls"][LODASH]["status"], "allowed")

    def test_cli_batches_201_purls_and_merges_all_results(self):
        purls = [f"pkg:npm/package-{i}@1.0.0" for i in range(201)]
        self.write(spdx(purls))
        calls = []

        def check(repo, batch):
            calls.append((repo, batch))
            return {"purls": {
                purl: {"status": "denied" if purl == purls[-1] else "allowed",
                       "license": "MIT",
                       "reason": "denied_license" if purl == purls[-1] else "allowed_license"}
                for purl in batch
            }}

        with mock.patch.object(cli.GhApiTransport, "check", side_effect=check):
            code, out, err = run_cli(["--repo", "octo/repo", "--json", "--sbom", str(self.path)])
        self.assertEqual([len(batch) for _, batch in calls], [40] * 5 + [1])
        self.assertEqual([p for _, batch in calls for p in batch], purls)
        self.assertTrue(all(repo == "octo/repo" for repo, _ in calls))
        self.assertEqual(list(json.loads(out)["purls"]), purls)
        self.assertEqual(code, 1)
        self.assertEqual(err, "")

    def test_later_batch_failure_does_not_emit_partial_success(self):
        self.write(spdx([f"pkg:npm/package-{i}@1.0.0" for i in range(101)]))
        with mock.patch.object(cli.GhApiTransport, "check", side_effect=[
            {"purls": {}}, ApiError("HTTP 503: failed", 503),
        ]) as check:
            code, out, err = run_cli(["--repo", "octo/repo", "--json", "--sbom", str(self.path)])
        self.assertEqual(check.call_count, 2)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("HTTP 503", err)

    def test_sbom_missing_response_fails_safe_and_fail_on_still_applies(self):
        self.write(spdx([LODASH]))
        with mock.patch.object(cli.GhApiTransport, "check", return_value={"purls": {}}):
            argv = ["--repo", "octo/repo", "--sbom", str(self.path)]
            code, out, _ = run_cli(argv)
            self.assertEqual(code, 1)
            self.assertIn("UNKNOWN", out)
            self.assertEqual(run_cli([*argv, "--fail-on", "denied"])[0], 0)


class OptionalDependencyTests(unittest.TestCase):
    def test_missing_dependency_is_actionable_usage_error(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "input.json"
            path.write_text(json.dumps(spdx([LODASH])), encoding="utf-8")
            with mock.patch.dict("sys.modules", {"lib4sbom.parser": None}):
                code, out, err = run_cli(["--sbom", str(path)])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("requirements-sbom.txt", err)

    def test_missing_file_is_usage_error(self):
        with tempfile.TemporaryDirectory() as temp:
            code, out, err = run_cli(["--sbom", str(Path(temp) / "missing.json")])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("error:", err)


if __name__ == "__main__":
    unittest.main()
