# ohflow privacy policy

This policy covers ohflow, the open-source skill and command-line tool at
https://github.com/esinecan/ohflow, in every form it ships in: the repository, its releases, and
the plugins that the Anthropic and OpenAI directories list.

## What ohflow collects

ohflow has no server of its own, and its author receives no data from it. It sends no telemetry,
analytics or crash reports, and it keeps no account for you.

## What it does on your computer

ohflow runs on your computer, under your user account. It runs git and the harness command-line
tools that a workflow names (`claude`, `codex`, `pi`) in the repositories that the workflow names.
It writes each run's records, such as the plan, the run log, transcripts and reports, into the run
directory that you choose. They stay there until you delete them. Its dashboard serves a run on
`127.0.0.1` of your computer and accepts only a loopback host name.

## Where data goes

Data leaves your computer only through services that you choose and set up:

- Each harness sends its prompts and the files its agent reads to its own model provider, under
  that provider's terms and privacy policy. The base settings give pi steps a Z.AI model.
- The `durable` executor connects over ssh to the machines that you name, and it installs its host
  there with `npm ci`.
- The cloud executors (`claude-cloud`, `codex-cloud`, `pi-cloud`) send steps to the Cloudflare
  Worker that you deploy. The client reads the Worker's token from `PI_CLOUD_TOKEN` in your
  environment and sends it only to your Worker's URL. The Worker's containers pull images from
  ghcr.io and clone repositories from GitHub.
- Setting up the Worker stores your keys on it. On Windows, `worker/scripts/set-secrets.ps1` reads
  `ZAI_API_KEY`, `PI_CLOUD_GITHUB_TOKEN` and, when you have set them, `DEEPSEEK_API_KEY` and
  `BRAVE_API_KEY` from your User environment, and stores them as secrets of your Worker on your
  Cloudflare account. `worker/scripts/snapshot.mjs` sends the token that `gh auth token` prints to
  your Worker for the snapshot build, and its `verify` step checks that the box kept no trace of it.
  `worker/scripts/codex-login.mjs` signs in to ChatGPT for the Worker and sends that login to your
  Worker.
- The `cloud-spend` command reads `CLOUDFLARE_API_TOKEN` from your environment and asks
  api.cloudflare.com for your account's container usage.

ohflow sends a token that it reads either to the service that the token belongs to or to the
Worker on your own Cloudflare account. It sends none to its author or to anyone else, and it asks
for no password or payment data.

## Your control

You choose the harnesses, the machines and the Worker that a workflow uses. You can delete a run
directory at any time. Removing the plugin or the skill folder removes ohflow's program files, and
your run directories stay until you delete them.

## Contact

Send questions and requests through https://github.com/esinecan/ohflow/issues. The version of this
policy in the repository's `main` branch is the current one.
