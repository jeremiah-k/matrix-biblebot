# Configuration Guide

This guide covers all configuration options for Matrix BibleBot.

## Quick Setup

1. **Authenticate with Matrix**

   ```bash
   biblebot auth login
   ```

2. **Generate configuration**

   ```bash
   biblebot config generate
   ```

3. **Edit configuration file** at `~/.config/matrix-biblebot/config.yaml`

4. **Validate configuration**
   ```bash
   biblebot config check
   ```

## Configuration File Structure

The configuration file uses YAML. `biblebot config generate` and `make setup`
use the same template, `src/biblebot/tools/sample_config.yaml`; this packaged
file is the sample configuration authority. A minimal configuration looks like:

```yaml
version: 1

matrix:
  room_ids:
    - "!room1:example.com"
    - "#room-alias:example.com"
  e2ee:
    enabled: false

bot:
  default_translation: kjv
  cache_enabled: true
  max_message_length: 2000
  preserve_poetry_formatting: false
  split_message_length: 0

api_keys:
  esv: null
```

## Matrix Configuration

### Room IDs

Configure which Matrix rooms the bot should respond in:

```yaml
matrix:
  room_ids:
    - "!AbCdEfGhIjKlMnOpQr:matrix.example.com" # Room ID
    - "#bible-study:matrix.example.com" # Room alias
```

**Room IDs vs Aliases:**

- **Room IDs** (starting with `!`) are permanent identifiers. Matrix room version 12 uses IDs without a server-name suffix.
- **Room aliases** (starting with `#`) are human-readable names that resolve to room IDs
- The bot resolves aliases to room IDs at startup and uses those IDs for joining and accepting messages
- Use either format in your configuration

**Finding Room IDs:**

- In Element: Room Settings → Advanced → Internal room ID
- In other clients: Check room details or developer tools

BibleBot allows up to three rate-limit retries within a 30-second delivery
deadline shared by all parts of a passage. It keeps the same Matrix transaction
ID when retrying a part and stops delivery if the homeserver's requested wait
would exceed the deadline.

### End-to-End Encryption (E2EE)

BibleBot supports optional Matrix End-to-End Encryption for encrypted rooms. E2EE is disabled by default.

**Important**: E2EE requires proper authentication using `biblebot auth login` to bootstrap device keys. Manual access tokens are not supported for E2EE sessions.

#### Installation with E2EE Support

```bash
# Recommended (pipx)
pipx install 'matrix-biblebot[e2e]'

# Or pip
pip install 'matrix-biblebot[e2e]'
```

This installs the cryptographic dependencies needed for E2EE. Prebuilt wheels cover common Linux/macOS setups.

#### Configuration

Enable E2EE in your config file:

```yaml
matrix:
  room_ids:
    - "!roomid:your-matrix-server.org"
  e2ee:
    enabled: true
```

The encryption store is kept at `BIBLEBOT_HOME/e2ee-store` when
`BIBLEBOT_HOME` is set. Without it, the store lives under the XDG state
home at `~/.local/state/matrix-biblebot/e2ee-store` — see
[Runtime State Location](#runtime-state-location-e2ee-store-and-logs).
Keeping configuration, credentials, and encryption keys under one runtime
home prevents a saved device from accidentally being started against a
different crypto store.

#### Authentication

Use the built-in authentication flow:

```bash
biblebot auth login
```

This saves credentials and prepares the encryption store. To remove credentials and store:

```bash
biblebot auth logout
```

#### Behavior

- When enabled, BibleBot initializes the store, restores session, and uploads keys if needed
- Decryption failures automatically trigger key requests
- Unencrypted rooms continue to work normally alongside encrypted rooms
- BibleBot sends encrypted replies to unverified recipient devices so it does
  not wedge on nio's sender-side trust check. Some Matrix clients may still
  withhold room keys from an unverified bot device; verify/cross-sign the bot
  device in those clients when required.

#### Platform Support

- **Linux/macOS**: Full E2EE support
- **Windows**: Supported by the `vodozemac` wheels used by `mindroom-nio`

Windows, Linux, and macOS use the same `biblebot auth login` and E2EE flow.

#### Security Notes

- Protect `~/.config/matrix-biblebot/credentials.json` and the E2EE store directory
- Default location: `~/.local/state/matrix-biblebot/e2ee-store` (XDG state home)
- Contains cryptographic keys - keep secure
- If lost, bot can't decrypt old messages

#### Runtime State Location (E2EE Store and Logs)

The E2EE crypto store and logs are runtime state, not user-edited
configuration. They live under the XDG state home:

- **E2EE Store:** `~/.local/state/matrix-biblebot/e2ee-store/`
- **Logs:** `~/.local/state/matrix-biblebot/logs/`

Installations upgrading from an older release are migrated automatically:
on first access, a store or log directory found at the old config-home
location is moved into the state home. Set `BIBLEBOT_HOME` to place all
state under one portable directory instead (this is what the Docker image
does with `/data`).

If migration cannot publish the moved state, BibleBot restores the legacy
directory and uses it for that run. If restoration also fails, startup stops
and reports the staging path that contains the preserved state. Restore that
directory before restarting; do not delete it. An interrupted move also stops
startup and preserves both source and staging for recovery, since either may
contain keys absent from the other. A second process must wait for an in-progress
migration to finish before starting. Relative XDG home values are ignored, as required by the XDG specification.

## Bot Behavior Configuration

### Default Translation

Set the default Bible translation:

```yaml
bot:
  default_translation: kjv # Options: kjv, esv
```

### Message Length and Splitting

Control how long messages are handled:

```yaml
bot:
  max_message_length: 2000 # Maximum single message length; minimum 9 characters
  split_message_length: 1000 # Split messages longer than this (0 = disabled)
```

**Message Splitting Features:**

- Splits at word boundaries, not mid-word
- Reference and suffix only appear on final message
- Automatic fallback if splitting isn't practical
- Built-in rate limiting for multiple messages

**Example:** Psalm 119 would be split into multiple messages, with only the last showing "Psalm 119:1-176 🕊️✝️"

### Poetry Formatting

Preserve line breaks in poetic texts:

```yaml
bot:
  preserve_poetry_formatting: true
```

When enabled:

- Preserves line breaks within each message, including when passages are split
- Cleans up excess whitespace
- Converts to HTML `<br />` tags in formatted messages

### Reference Detection

The bot responds only when the entire message is a scripture reference. No commands, mentions, or embedded detection.

**Should trigger:**

- `John 3:16` — single verse
- `1 Cor 15:1-4` — verse range
- `Psalm 23` — whole chapter
- `Romans 8:28 ESV` — with translation

**Should NOT trigger:**

- `!bible John 3:16` — prefix command
- `@bot Psalm 23` — mention
- `I like John 3:16` — embedded in text

### Caching

Enable verse caching for better performance:

```yaml
bot:
  cache_enabled: true # Default: true
```

## API Keys

### ESV API Key

To use the English Standard Version translation:

1. **Get a free API key** from [api.esv.org](https://api.esv.org/)
2. **Add to configuration:**
   ```yaml
   api_keys:
     esv: "your-api-key-here"
   ```

**Alternative:** Set as environment variable:

```bash
export ESV_API_KEY="your-api-key-here"
```

Environment variables take precedence over config file values.

## File Locations

### Default Paths

- **Configuration:** `~/.config/matrix-biblebot/config.yaml`
- **Credentials:** `~/.config/matrix-biblebot/credentials.json`
- **E2EE Store:** `~/.local/state/matrix-biblebot/e2ee-store/`
- **Logs:** `~/.local/state/matrix-biblebot/logs/`

Setting `BIBLEBOT_HOME` places all four under that one directory instead.

### Custom Configuration Path

Specify a different config location:

```bash
biblebot --config /path/to/your/config.yaml
```

### systemd runtime paths

Run `biblebot service install` with the same `BIBLEBOT_HOME`,
`XDG_CONFIG_HOME`, and `XDG_STATE_HOME` settings used for login and manual
startup. The generated service records absolute configuration paths and
carries those environment settings so the device uses the same crypto store.
Run installation again after moving runtime directories or changing the
Python environment. The install command returns a failure status if setup
cannot complete.

The systemd service waits for a successful Matrix sync and any required
encryption key upload before reporting startup complete. Run
`biblebot service install` to refresh an installed unit. Check
`systemctl --user status biblebot` for the current Matrix status and
`journalctl --user -u biblebot` for sync or key-upload failures. If Matrix
rejects the session, reauthenticate with `biblebot auth login` or replace
the legacy access token. Outside systemd, the bot logs `Matrix connection ready`
when the same conditions are met.

### Directory Permissions

The bot automatically sets secure permissions:

- Config directory: `0700` (owner read/write/execute only)
- Credentials file: `0600` (owner read/write only)

## Logging

```yaml
logging:
  level: info
  color_enabled: true
  log_to_file: true
  max_log_size: 10 # Numeric values are MB; strings such as "10 MiB" also work.
  backup_count: 3
  debug:
    matrix_nio: false
```

`biblebot --log-level debug` overrides `logging.level` for that invocation.
Otherwise the config level applies, falling back to info. File logging uses
`logs/biblebot.log` under the resolved state directory unless `logging.filename`
selects another path. A directory or file setup failure keeps console logging
available. External text is rendered literally rather than as Rich markup.

## Book Abbreviations

The bot recognizes many book abbreviations:

### Old Testament

- **Genesis:** `gen`, `ge`, `gn`
- **Exodus:** `exo`, `ex`
- **Leviticus:** `lev`, `le`, `lv`
- **Numbers:** `num`, `nu`, `nm`
- **Deuteronomy:** `deut`, `de`, `dt`
- **Joshua:** `josh`, `jos`
- **Judges:** `judg`, `jdg`, `jg`
- **Ruth:** `ruth`, `ru`
- **1 Samuel:** `1 sam`, `1sa`, `1s`
- **2 Samuel:** `2 sam`, `2sa`, `2s`
- **1 Kings:** `1 kings`, `1ki`, `1k`
- **2 Kings:** `2 kings`, `2ki`, `2k`
- **1 Chronicles:** `1 chron`, `1ch`
- **2 Chronicles:** `2 chron`, `2ch`
- **Ezra:** `ezra`, `ezr`
- **Nehemiah:** `neh`, `ne`
- **Esther:** `est`, `es`
- **Job:** `job`, `jb`
- **Psalms:** `psalm`, `psalms`, `psa`, `ps`
- **Proverbs:** `prov`, `pro`, `pr`
- **Ecclesiastes:** `eccles`, `ecc`, `ec`
- **Song of Solomon:** `song`, `sos`, `so`, `song of songs`, `cant`, `canticles`
- **Isaiah:** `isa`, `is`
- **Jeremiah:** `jer`, `je`
- **Lamentations:** `lam`, `la`
- **Ezekiel:** `ezek`, `eze`, `ez`
- **Daniel:** `dan`, `da`, `dn`
- **Hosea:** `hos`, `ho`
- **Joel:** `joel`, `joe`, `jl`
- **Amos:** `amos`, `am`
- **Obadiah:** `obad`, `ob`
- **Jonah:** `jonah`, `jon`
- **Micah:** `mic`, `mi`
- **Nahum:** `nah`, `na`
- **Habakkuk:** `hab`, `ha`
- **Zephaniah:** `zeph`, `zep`, `zp`
- **Haggai:** `hag`, `hg`
- **Zechariah:** `zech`, `zec`, `zc`
- **Malachi:** `mal`, `ml`

### New Testament

- **Matthew:** `matt`, `mt`
- **Mark:** `mark`, `mar`, `mk`
- **Luke:** `luke`, `lk`
- **John:** `john`, `jn`
- **Acts:** `acts`, `ac`
- **Romans:** `rom`, `ro`
- **1 Corinthians:** `1 cor`, `1co`
- **2 Corinthians:** `2 cor`, `2co`
- **Galatians:** `gal`, `ga`
- **Ephesians:** `eph`, `ep`
- **Philippians:** `phil`, `phi`, `php`
- **Colossians:** `col`, `co`
- **1 Thessalonians:** `1 thess`, `1th`
- **2 Thessalonians:** `2 thess`, `2th`
- **1 Timothy:** `1 tim`, `1ti`
- **2 Timothy:** `2 tim`, `2ti`
- **Titus:** `titus`, `ti`
- **Philemon:** `philem`, `phm`, `pm`
- **Hebrews:** `heb`, `he`
- **James:** `james`, `jm`
- **1 Peter:** `1 pet`, `1pe`, `1pt`
- **2 Peter:** `2 pet`, `2pe`, `2pt`
- **1 John:** `1 john`, `1jn`
- **2 John:** `2 john`, `2jn`
- **3 John:** `3 john`, `3jn`
- **Jude:** `jude`, `jd`
- **Revelation:** `rev`, `re`

## Environment Variables

Environment variables override config file values:

- `ESV_API_KEY` - ESV API key
- `MATRIX_ACCESS_TOKEN` - Legacy access token (deprecated)
- `MATRIX_HOMESERVER` - Legacy homeserver URL (deprecated)
- `MATRIX_USER_ID` - Legacy user ID (deprecated)

**Note:** Legacy environment variables are deprecated. Use `biblebot auth login` instead.

## Validation

Check your configuration:

```bash
biblebot config check
```

This checks YAML syntax, mapping sections, a non-empty list of Matrix room IDs
or aliases, supported default translations, boolean flags, integer message
lengths, API-key types, and logging settings. Optional null sections use defaults.
Nested room settings take precedence over legacy keys, including when the list
is empty; duplicate rooms are removed while preserving order. The legacy
`matrix.encryption` spelling is accepted when `matrix.e2ee` is absent.

Quoted strings such as `enabled: "false"` are rejected: use `enabled: false`.
Invalid settings produce a diagnostic code and exit status 1 before startup.
The check reports how many API keys are configured and whether encryption
dependencies are installed. It does not contact Matrix or validate an API key
against the upstream provider.

## Migration from Legacy Setup

If you have existing environment variables:

1. **Remove legacy variables:**

   ```bash
   unset MATRIX_ACCESS_TOKEN MATRIX_HOMESERVER MATRIX_USER_ID
   ```

2. **Use modern authentication:**

   ```bash
   biblebot auth login
   ```

3. **Update configuration file** to remove any hardcoded homeserver/user settings

The new authentication method provides better security and E2EE support.
