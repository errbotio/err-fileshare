err-fileshare
=============

*This is a plugin for [errbot](https://errbot.io/)
to make a shared folder available to exchange files over chat.*


Installation
------------

### Using Errbot's `!repos install`

Execute `!repos install errbotio/err-fileshare`.

### Using `pip` (entry point package)

```bash
pip install git+https://github.com/errbotio/err-fileshare.git
```

Errbot will automatically discover the plugin via the `errbot.plugins` entry point.


Usage
-----

Execute `!help Fileshare` to get an overview of available commands.

Files sent to the bot over chat are saved in the `public` directory under `BOT_DATA_DIR`.

Note: `!download` and incoming file uploads require an Errbot backend that implements
file stream transfers (`send_stream_request`, such as IRC, Telegram, or SlackV3).

### Examples

```text
!ls
!download example.txt
!download docs/report.pdf
```


Testing & Development
---------------------

Requires Python 3.12 or newer.

1. Create a virtual environment and install the plugin with development dependencies:

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install ".[dev]"
   ```

2. Run the test suite:

   ```bash
   pytest -v
   ```

3. Run linting, import sorting, and formatting checks (or install the git pre-commit hook):

   ```bash
   ruff check .
   ruff format --check .
   ```

   To run checks automatically before every commit:

   ```bash
   pre-commit install
   pre-commit run --all-files
   ```
