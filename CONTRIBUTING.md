# How to contribute to Headwind

Thank you for your help. You do not have to write code: a clear bug report or a small request also helps.

- **A bug or an idea:** [open an issue](https://github.com/AtomBrake/headwind/issues/new/choose). The forms ask for the data that we need.
- **A vulnerability:** do not open an issue. Follow the [security policy](SECURITY.md).
- **A change to the code or the documents:** make a pull request, as below.

## Before you start

- For a large change, open an issue first. Then we can agree on the solution before you do the work.
- Look at [TODO.md](TODO.md). It has the planned work, and **Not doing** at its end lists ideas that we decided against, with the reasons.
- Put one subject in each pull request. A small pull request is easier to examine.

## Make a pull request

1. Fork the repository, and make a branch from **`dev`**. Do not use `main`, which has only released code.
2. Prepare your computer as in [Development](docs/DEVELOPMENT.md), which also has the rules for the code and the structure of the project.
3. Make your change. If you change the behaviour, include a test.
4. If a user can see the change, describe it in the README or the applicable page in `docs/`, in the same commit.
5. Add a line to `## [Unreleased]` in [CHANGELOG.md](CHANGELOG.md). Do not change the entries of released versions.
6. Run the full test suite:
   ```bash
   PYTHONWARNDEFAULTENCODING=1 python -m pytest tests -q -n auto
   ```
7. Open the pull request to **`dev`**. Tell us what it changes, why, and how you tested it. For a change to a page, include a screenshot.

For a change to the iPhone, Watch or Android app, also read [ios/README.md](ios/README.md) or [android/README.md](android/README.md).

## Rules that are easy to miss

- **Never include private data.** The repository is public, and its history stays. Do not commit tracks, databases, names, places or server addresses of real people, in tests and screenshots also. Use generated data.
- **Never edit an existing database step.** Add a new one at the end of `database.STEPS`.
- **Do not put scripts in the HTML of a page.** The security policy of the pages prevents them. Scripts go in `static/js` ([docs/UI.md](docs/UI.md) has the rules).
- **Write in Simplified Technical English**, in the app and in the documents. [How to write for Headwind](docs/WRITING.md) has the rules. If this is difficult, write as clearly as you can, and we will help.
- **A new library or a new external service** needs a reason. If Headwind sends data to a new service, add the service to the table in [Privacy and security](docs/PRIVACY-AND-SECURITY.md#privacy).

## Licence

Headwind has the [MIT licence](LICENSE). When you contribute, you agree that your work has the same licence.
