# Contribute

Open an issue before a large change. For a defect, include the affected version,
steps to reproduce it, and the expected result. Use synthetic data. Remove
credentials and private data from logs and examples.

Keep pull requests focused. Explain the behavior change and list the completed
checks, failures, and checks that could not run. Add tests for required behavior,
a known defect, or a material risk. Sign commits.

Use the [development instructions](README.md#development). Edit Composition
sources, then regenerate the backend manifests. Include source and generated
files in the same change. Run the full unit suite for runtime changes and the
applicable integration profiles. Cloud tests need operator bootstrap.

Contributions use the [Apache-2.0 license](LICENSE). Keep copyright and upstream
notices. No contributor license agreement is required.

Send private vulnerability reports through the [security policy](SECURITY.md#report-a-vulnerability).
