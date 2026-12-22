# README demo images

The first group of `demo-*.png` files was rendered from the Sandbox-PTS admin UI
with a fully synthetic API fixture (`rep_demo_*`, `pg-demo-*`, `sha256:demo…`,
`vision-demo`). No production database row, live VNC frame, customer task, target,
credential or model credential was used for display data.

- `demo-overview.png` — populated dashboard with 14 fabricated runs
- `demo-chat-models.png` — synthetic conversation and per-session model picker
- `demo-templates.png` — template/image page with synthetic images
- `demo-tools.png` — tool library with synthetic files and directories

## Desktop-control value proof (temporary Kali demo)

These three images show the value chain in a real, temporary Kali sandbox. The
session executed only a harmless read-only terminal print, and the session,
sandbox, evidence and test audit rows were deleted afterwards. The conversation
screenshot's session list/capacity were presentation-filtered to show only the
demo session with synthetic capacity figures; no unrelated user session appears.

- `demo-kali-control-chat.png` — real conversation in which Sandbox助手 opens
  Terminal on a temporary Kali desktop, runs `printf 'SANDBOX-PTS DEMO READY\n'`,
  and reports what it observed.
- `demo-kali-desktop.png` — actual step-9 desktop screenshot returned by CUA for
  that same temporary Kali session; Terminal shows the command and echoed marker.
- `demo-alkaid-repro.png` — ALKAID finding page rendered in an isolated mock
  environment with a synthetic finding (`demo.internal`). The replay video is a
  documentation-only compilation of that same real temporary CUA step sequence;
  production uses the sandbox's real ffmpeg recording.
