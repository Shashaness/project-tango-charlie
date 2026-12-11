# BOB2.2 cross-platform credential management

The OpenAI provider's startup contract is `OPENAI_API_KEY` or an explicitly supplied external file. The `--env-file PATH` option passes only a path to `consume_openai_credential`. An inherited variable always wins, including an empty value, which fails validation instead of falling back. The loader never searches for environment files.

The external file must be a regular UTF-8 file outside the checkout. Use a single `OPENAI_API_KEY=value` assignment, with optional blank lines, full-line comments, or matching single or double quotes around the value. CRLF and a UTF-8 BOM are supported. Python expands a leading tilde in the file path, so the launch commands quote `~/.ptc/ptc.env` and work without shell expansion. The parser performs no expansion in file contents and loads no unrelated variables. Copy [the placeholder example](../examples/bob.env.example) outside the checkout and edit it privately.

## Provider integration

In the OpenAI-selected runtime process, consume the credential once before starting workers or spawning children. Construct the provider client with the credential value passed explicitly. Consumption removes the inherited key from the process environment, and file loading adds nothing to that environment. Only the provider adapter receives the value. Keep it out of profile objects, prompts, network frames, telemetry, exception bodies, crash reports, and child environments. Redacted representations and configuration errors protect routine diagnostics. Disable HTTP header/body tracing, exception-local capture and credential-bearing crash dumps for the provider process.

The coordinator and graphical client must be started from an environment without the key. Provision it into the individual provider process, avoiding login-wide profiles, global environment settings and shared launcher environments. Removing the variable within Bob cannot remove copies inherited earlier by sibling processes or make process memory secret. Keep the existing TLS and AAA configuration separate.

Use `--provider openai --model MODEL --env-file "~/.ptc/ptc.env"` to select the provider and an external credential file, or omit `--env-file` when injecting the process environment. The deterministic provider requires no credential and rejects the OpenAI-specific flags. For world and terminal launch commands, see the [BOB2.2 implementation guide](BOB2_2_PERSONA_AND_LLM_COGNITION.md).

Run the credential tests from the checkout with the project's Python interpreter:

```sh
python -m unittest discover -s tests -p test_cognition_credentials.py
```

## Platform configuration

- **macOS and Linux** — Store an external file in an owner-only directory. Use directory mode `0700` and file mode `0600` when the launcher and runtime run as that owner. For environment injection, scope the variable to the one runtime service instead of exporting it from a shared login profile.
- **Windows** — Use a private directory and an NTFS ACL that grants the intended runtime account access and excludes other ordinary users. Check both directory inheritance and effective file access using the Security tab or `icacls`. Configure the variable for the runtime process only, avoiding a persistent user-wide or machine-wide environment setting. [Microsoft file ACL guidance](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/icacls)
- **Containers and cloud** — Have the deployment launcher inject a process-specific variable or mount the explicitly selected read-only file outside the application checkout. AWS Secrets Manager, Docker secrets, systemd credentials or another external provisioner can supply it. The loader uses the same environment and file interface regardless of provisioner.

Verification ran on macOS. Windows, Linux and container execution were outside this test run.
