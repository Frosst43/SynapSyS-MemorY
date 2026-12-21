# SynapSyS-MemorY

**English** · [Español](README.es.md) · [Try RC10](https://frosst43.github.io/SynapSyS-MemorY/#start) · [Interactive demo](https://frosst43.github.io/SynapSyS-MemorY/#demo) · [Discussions](https://github.com/Frosst43/SynapSyS-MemorY/discussions)

[![Switch models. Keep your memory.](https://raw.githubusercontent.com/Frosst43/SynapSyS-MemorY/gh-pages/assets/cover-en.png)](https://frosst43.github.io/SynapSyS-MemorY/)

SynapSyS-MemorY is the local project memory component of the **SynapSyS ecosystem**. Save a decision once and retrieve it in a later conversation, even if you switch models. The core stores notes in SQLite and searches titles, text and tags on your computer. It works without a model, GPU or cloud service.

> **RC10 is a public pre-release.** Use sample data in a separate environment. Back up existing data before upgrading. The code on `main` is RC7. For RC10 use the [release files](https://github.com/Frosst43/SynapSyS-MemorY/releases/tag/v1.0.0rc10) or the [RC10 source tag](https://github.com/Frosst43/SynapSyS-MemorY/tree/v1.0.0rc10).

## Try two projects in five minutes

Follow the [Linux or Windows quickstart](https://frosst43.github.io/SynapSyS-MemorY/#start) with Python 3.11+ and SQLite FTS5. The commands create an isolated test database.

| Project | Action | Expected result |
| --- | --- | --- |
| Atlas | Save “The launch name is Vega.” | One new note with an ID |
| Boreal | Search for `Vega` | Empty list |
| Atlas | Repeat the search | The same note and ID |

[![The panel shows the matching note in Atlas](https://raw.githubusercontent.com/Frosst43/SynapSyS-MemorY/gh-pages/assets/panel-3.png)](https://frosst43.github.io/SynapSyS-MemorY/#demo)

_Real results with sample data. The Linux panel opens in dark mode by default. This screenshot comes from the RC10 Debian package._

[Python wheel](https://github.com/Frosst43/SynapSyS-MemorY/releases/download/v1.0.0rc10/synapsys_memory-1.0.0rc10-py3-none-any.whl) · [Linux desktop (.deb)](https://github.com/Frosst43/SynapSyS-MemorY/releases/download/v1.0.0rc10/synapsys-memory_1.0.0rc10_all.deb) · [SHA-256](https://github.com/Frosst43/SynapSyS-MemorY/releases/download/v1.0.0rc10/SHA256SUMS)

## Connect a local assistant

Linux integrations need separate setup. In a new managed chat with a saved summary and an authorized project, try the Spanish prompt **“continúa”**. First-turn recovery was tested with Swift RX55 and Muse Glimmer. Results depend on the client, server and permissions. The linked setup guides are in Spanish.

- [DeepSeek Harness](https://github.com/Frosst43/SynapSyS-MemorY/blob/v1.0.0rc10/docs/HARNESS.md) · 0.2.2-rc.5, headless, read-only trial.
- [Hermes CLI](https://github.com/Frosst43/SynapSyS-MemorY/blob/v1.0.0rc10/docs/HERMES_PROJECT_CHATS.md) · project chats in the CLI. The messaging gateway is outside this trial.
- [OpenCode](https://github.com/Frosst43/SynapSyS-MemorY/blob/v1.0.0rc10/docs/PERSISTENCE_PILOT.md) · 2.5.1, standalone run. Full interactive use still needs validation.

Project filters scope searches. Configure the broker for access control and use OS isolation for files and commands. The provider receives retrieved text. Start with read-only access and a trusted local provider. Independent review for daily use is pending.

## Tell us what happened

[Share a test result](https://github.com/Frosst43/SynapSyS-MemorY/issues/new?template=feedback-en.yml) · [Report a bug](https://github.com/Frosst43/SynapSyS-MemorY/issues/new?template=bug-en.yml) · [Ask a question](https://github.com/Frosst43/SynapSyS-MemorY/discussions)

Keep keys, personal paths, real memories and databases out of public reports. [Report a security issue privately](https://github.com/Frosst43/SynapSyS-MemorY/security/advisories/new).

[RC10 test notes (ES)](https://github.com/Frosst43/SynapSyS-MemorY/blob/v1.0.0rc10/docs/NOTAS_RC10.md) · [RC7 manual (ES)](README.rc7.es.md) · [Proprietary license](https://github.com/Frosst43/SynapSyS-MemorY/blob/v1.0.0rc10/pyproject.toml)
